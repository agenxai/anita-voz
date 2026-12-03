"""Loopback-only private API behind authenticated Next same-origin routes."""
import hmac
import re
from aiohttp import web
from livekit import api
from anita.recordings.store import identifier


def public(row):
    result={key:str(row[key]) if row.get(key) is not None else None for key in
        ('call_id','state','cause','conversation_id','recording_id','trace_id','capture','delivery','recording_cause')}
    if row.get('trace_id'):
        from anita.config import get_settings
        from urllib.parse import urlsplit,quote
        settings=get_settings();base=urlsplit(settings.langfuse_base_url)
        if base.scheme=='http' and base.hostname in ('127.0.0.1','localhost') and base.port==3000 and settings.langfuse_project_id:
            result['trace_url']=settings.langfuse_base_url.rstrip('/')+'/project/'+quote(settings.langfuse_project_id,safe='')+'/traces/'+row['trace_id']
    return result


def application(control,transport,service,settings):
    receiver=api.WebhookReceiver(api.TokenVerifier(settings.key,settings.secret))
    @web.middleware
    async def auth(request,handler):
        try:
            if request.path!='/api/livekit/events':
                if not hmac.compare_digest(request.headers.get('X-Anita-Control',''),settings.control_secret):raise web.HTTPUnauthorized()
                if not re.fullmatch('[a-zA-Z0-9_-]{32,128}',request.headers.get('X-Anita-Owner','')):raise web.HTTPUnauthorized()
            response=await handler(request);response.headers['Cache-Control']='no-store';return response
        except (ValueError,TypeError): return web.json_response({'error':'invalid_request'},status=400)
        except web.HTTPException:raise
        except Exception:return web.json_response({'error':'service_unavailable'},status=503)
    app=web.Application(middlewares=[auth],client_max_size=65536)
    async def owned(request):
        row=await control.get(identifier(request.match_info['cid']),request.headers['X-Anita-Owner'])
        if not row or row.get('origin','web')!='web':raise web.HTTPNotFound()
        return row
    async def create(request):
        from anita.rooms.maintenance import admission
        try:
            with admission():
                return await create_admitted(request)
        except ValueError as error:
            if str(error)=='sip_draining':raise web.HTTPServiceUnavailable() from None
            raise
    async def create_admitted(request):
        row=await control.create(request.headers['X-Anita-Owner'],identifier(request.headers.get('Idempotency-Key','')))
        if row['state']=='preparing' and not row['room_intent']:
            try:
                from anita.rooms.admission import admit
                await admit(control,str(row['call_id']),settings)
            except ValueError:
                await control.patch(str(row['call_id']),state='failed',cause='spool_capacity')
                return web.json_response(public(await control.get(str(row['call_id']))))
        # Control persists first; reconcile is bounded and resumes independently on failure.
        try:await service.reconcile(str(row['call_id']))
        except Exception:pass
        return web.json_response(public(await control.get(str(row['call_id']))))
    async def state(request): return web.json_response(public(await owned(request)))
    async def token(request):
        row=await owned(request)
        if row['state'] not in ('preparing','active') or not row['room_sid'] or row['tombstone']:raise web.HTTPConflict()
        return web.json_response({'serverUrl':settings.url,'participantToken':transport.token(row)})
    async def end(request):
        row=await owned(request);await control.end(str(row['call_id']),request.headers['X-Anita-Owner'])
        return web.json_response({'state':'closing'},status=202)
    async def events(request):
        # Signature checked on exact body before extracting a strict technical allowlist.
        body=await request.text()
        try:event=receiver.receive(body,request.headers.get('Authorization',''))
        except Exception:raise web.HTTPUnauthorized() from None
        room=event.room.name or event.egress_info.room_name
        async with control.pool.connection() as conn:
            row=await (await conn.execute('SELECT call_id FROM anita_rooms.web_calls WHERE room_name=%s',(room,))).fetchone()
        if not row:raise web.HTTPNotFound()
        if event.event not in ('room_finished','participant_joined','participant_left','egress_started','egress_updated','egress_ended'):return web.Response(status=204)
        info=event.egress_info
        own=await control.get(str(row['call_id']))
        if info.egress_id and info.egress_id!=own['egress_id']:
            if not own['egress_id'] and own['start_intent'] and transport.matches(info,own):
                await control.recording(str(row['call_id']),egress_id=info.egress_id)
                own=await control.get(str(row['call_id']))
            else:raise web.HTTPConflict()
        from anita.rooms.service import TERMINAL
        if info.egress_id and info.status in TERMINAL:
            files=[f for f in info.file_results if f.filename==own['object_key'] or f.filename.endswith('/'+own['object_key'])]
            await control.terminal_event(event.id,str(row['call_id']),event.event,info.egress_id,info.status,
                files[0].size if len(files)==1 else None,info.ended_at)
        else:
            await control.event(event.id,str(row['call_id']),event.event,info.egress_id or None,
                info.status if info.egress_id else None,None)
        if event.event=='participant_left' and event.participant.identity==own['participant_identity']:
            from livekit.protocol import models
            reason=event.participant.disconnect_reason
            cause='sip_bye' if own.get('origin')=='sip' and reason==models.CLIENT_INITIATED else 'participant_disconnected'
            await control.end(str(row['call_id']));await control.patch(str(row['call_id']),cause=cause)
        # Do not persist EgressInfo, payload, errors, locations or any credentials.
        return web.Response(status=204)
    app.router.add_post('/calls',create)
    app.router.add_get('/calls/{cid}',state)
    app.router.add_post('/calls/{cid}/token',token)
    app.router.add_post('/calls/{cid}/end',end)
    app.router.add_post('/api/livekit/events',events)
    return app
