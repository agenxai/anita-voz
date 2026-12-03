"""Private bounded SIP-only join admission, never a general HTTP proxy.

Unmodified SIP1.22 tokens omit roomCreate. This gate verifies signed native SIP
claims, explicitly creates the native room once, then forwards fixed RTC paths.
The actual call still authenticates participant/dispatch and claims capacity
before starting any history/model/CRM. Server auto_create remains false.
"""
import asyncio
from datetime import timedelta
import hashlib
import json
import re
import aiohttp
from aiohttp import web,WSMsgType
from livekit import api
from anita.rooms.sip import SIPSettings,SIPRejected
from anita.rooms.service import RoomService

PATHS=frozenset(['/rtc','/rtc/validate','/rtc/v1','/rtc/v1/validate'])


def verify(token,settings,sip_settings):
    if not isinstance(token,str) or len(token)>16384:raise SIPRejected('sip_join_token_invalid')
    try:claims=api.TokenVerifier(settings.key,settings.secret,leeway=timedelta()).verify(token)
    except Exception:raise SIPRejected('sip_join_token_invalid') from None
    grant=claims.video;attrs=claims.attributes
    if claims.kind!='sip' or not grant or not grant.room_join or not grant.room or not claims.identity:
        raise SIPRejected('sip_join_kind_invalid')
    if not isinstance(attrs,dict):raise SIPRejected('sip_join_attributes_invalid')
    trunk=attrs.get('sip.trunkID');rule=attrs.get('sip.ruleID');call=attrs.get('sip.callID')
    if trunk not in sip_settings.trunks or rule not in sip_settings.rules or not isinstance(call,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',call):
        raise SIPRejected('sip_join_transport_invalid')
    config=claims.room_config
    # Preserve exactly the native room dispatch configuration. Reject unexpected
    # presets, egress or extra agents rather than broadening a signed capability.
    supported={'name','agents','empty_timeout','departure_timeout','max_participants'}
    if (claims.room_preset or not config or any(f.name not in supported for f,_ in config.ListFields()) or len(config.agents)!=1 or
        config.agents[0].agent_name!='anita-voz' or config.agents[0].metadata or
        config.HasField('egress') or config.name not in ('',grant.room)):
        raise SIPRejected('sip_join_configuration_invalid')
    key=hashlib.sha256(('sip\0'+trunk+'\0'+rule+'\0'+call).encode()).hexdigest()
    return claims,key


async def ensure_room(control,transport,claims,key):
    name=claims.video.room;marker=json.dumps({'sip_join_key':key},sort_keys=True)
    async with RoomService(control,transport).effect_lock('sip-join-'+key) as acquired:
        if not acquired:raise SIPRejected('sip_join_busy')
        async with control.pool.connection() as conn:
            await conn.execute('INSERT INTO anita_rooms.sip_join_intents(transport_key,room_name) VALUES(%s,%s) ON CONFLICT(transport_key) DO NOTHING',(key,name))
            row=await (await conn.execute('SELECT * FROM anita_rooms.sip_join_intents WHERE transport_key=%s',(key,))).fetchone()
            call=await (await conn.execute('SELECT state,tombstone FROM anita_rooms.web_calls WHERE transport_key=%s',(key,))).fetchone()
        if row['room_name']!=name or (call and (call['state'] not in ('preparing','active') or call['tombstone'])):
            raise SIPRejected('sip_join_terminal')
        rooms=await transport.rooms(name)
        if rooms:
            if len(rooms)!=1 or rooms[0].metadata!=marker or (row['room_sid'] and rooms[0].sid!=row['room_sid']):
                raise SIPRejected('sip_join_room_mismatch')
            room=rooms[0]
        else:
            if row['create_attempted']:raise SIPRejected('sip_join_creation_uncertain')
            # Intent commits before the external effect. After an uncertain start,
            # reconcile exact metadata; never recreate an absent terminal room.
            async with control.pool.connection() as conn:
                await conn.execute('UPDATE anita_rooms.sip_join_intents SET create_attempted=true WHERE transport_key=%s',(key,))
            config=claims.room_config
            request=api.CreateRoomRequest(name=name,metadata=marker,empty_timeout=config.empty_timeout or 60,
                departure_timeout=config.departure_timeout or 30,max_participants=config.max_participants or 4,
                agents=config.agents)
            room=await transport.client.room.create_room(request)
        async with control.pool.connection() as conn:
            await conn.execute('UPDATE anita_rooms.sip_join_intents SET room_sid=%s WHERE transport_key=%s',(room.sid,key))


def application(control,transport,settings):
    from urllib.parse import urlsplit
    upstream=urlsplit(settings.url)
    if (upstream.scheme not in ('ws','wss') or upstream.hostname not in ('localhost','127.0.0.1') or
        upstream.username or upstream.password or upstream.path not in ('','/') or upstream.query or upstream.fragment):
        raise ValueError('sip_proxy_upstream_invalid')
    app=web.Application(client_max_size=16384);slots=asyncio.Semaphore(8)
    async def handle(request):
        if request.method!='GET' or request.path not in PATHS:return web.Response(status=404)
        if len(request.query_string)>16384:return web.Response(status=413)
        tokens=request.query.getall('access_token',[])
        header=request.headers.get('Authorization','')
        if header:
            if not header.startswith('Bearer '):return web.Response(status=401)
            tokens.append(header[7:])
        if not tokens or len(set(tokens))!=1:return web.Response(status=401)
        token=tokens[0]
        try:
            claims,key=verify(token,settings,SIPSettings.load())
            if request.query.get('room',claims.video.room)!=claims.video.room:raise SIPRejected('sip_join_room_mismatch')
        except SIPRejected as error:return web.Response(status=401,headers={'X-Anita-SIP-Error':str(error)})
        except Exception:return web.Response(status=401)
        try:
            await asyncio.wait_for(slots.acquire(),.1)
        except TimeoutError:return web.Response(status=503)
        downstream=None
        lease=None
        try:
            from anita.rooms.maintenance import admission
            lease=admission();lease.__enter__()
            async with asyncio.timeout(15):await ensure_room(control,transport,claims,key)
            base=settings.url.replace('ws://','http://',1).replace('wss://','https://',1).rstrip('/')
            url=base+request.path
            # Only known RTC paths and the configured loopback upstream exist.
            # Never forward Host, proxy headers, arbitrary URLs or account APIs.
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None,connect=5),
                    trust_env=False) as client:
                if request.headers.get('Upgrade','').lower()!='websocket':
                    async with client.get(url,params=request.query,headers={'Authorization':'Bearer '+token},
                            allow_redirects=False,timeout=aiohttp.ClientTimeout(total=5)) as upstream:
                        body=await upstream.content.read(16385)
                        if len(body)>16384:return web.Response(status=502)
                        return web.Response(status=upstream.status,body=body,
                            content_type='text/plain',headers={'Cache-Control':'no-store'})
                async with client.ws_connect(url,params=request.query,headers={'Authorization':'Bearer '+token},
                        heartbeat=10,max_msg_size=1024*1024,compress=0) as upstream:
                    downstream=web.WebSocketResponse(heartbeat=10,max_msg_size=1024*1024,compress=False)
                    await downstream.prepare(request)
                    async def pump(source,target):
                        async for message in source:
                            if message.type==WSMsgType.BINARY:await target.send_bytes(message.data)
                            elif message.type==WSMsgType.TEXT:await target.send_str(message.data)
                            else:break
                    tasks=[asyncio.create_task(pump(upstream,downstream)),asyncio.create_task(pump(downstream,upstream))]
                    try:
                        async with asyncio.timeout(1900):await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
                    finally:
                        for task in tasks:task.cancel()
                        await asyncio.gather(*tasks,return_exceptions=True)
                        await downstream.close()
                    return downstream
        except Exception:
            if downstream is not None and downstream.prepared:
                await downstream.close();return downstream
            return web.Response(status=503,headers={'X-Anita-SIP-Error':'sip_join_unavailable'})
        finally:
            if lease is not None:lease.__exit__(None,None,None)
            slots.release()
    app.router.add_route('*','/{tail:.*}',handle)
    return app
