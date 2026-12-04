"""Real two-SIP+web isolation against an ALREADY running synthetic fixture.

No service bootstrap, host microphone, provider APIs, manual publication or live
CRM. The selected history URL must equal HISTORY_TEST_DATABASE_URL. This creates
only its own calls/clients and a token-revocation sentinel room, then closes them.
Run explicitly after reviewing the fixture and using memory CRM agent processes.
"""
import argparse
import asyncio
from datetime import timedelta
import hashlib
import json
import math
import os
from pathlib import Path
import re
import struct
import time
from uuid import uuid4
import wave
from urllib.parse import urlsplit
import aiohttp
from dotenv import dotenv_values
import jwt
import numpy as np
from livekit import api,rtc
from livekit.protocol import models
from anita.recordings.store import Store,atomic_json,private_directory
from anita.rooms.config import RoomSettings
from anita.rooms.repository import Control
from anita.rooms.livekit import Transport
from anita.rooms.sip import SIPSettings
from scripts.probar_sip import CLIENT_IMAGE
from scripts.sip_local import ROOT,read_private

FREQUENCIES={'sip_a':440,'sip_b':770,'web':1100}


def check_environment(files,control_url):
    for path in files:
        if path.is_symlink() or path.stat().st_mode&0o077:raise ValueError('fixture_private_env_required')
        for key,value in dotenv_values(path).items():
            if value is not None:os.environ[key]=value
    if os.getenv('ANITA_ALLOW_SYNTHETIC_OPENAI')!='true':raise ValueError('fixture_synthetic_authorization_required')
    if not os.getenv('HISTORY_TEST_DATABASE_URL') or os.environ.get('HISTORY_DATABASE_URL')!=os.environ['HISTORY_TEST_DATABASE_URL']:
        raise ValueError('fixture_isolated_history_required')
    url=urlsplit(control_url)
    if url.scheme!='http' or url.hostname not in ('127.0.0.1','localhost') or url.path or url.query or url.fragment or url.username or url.password:
        raise ValueError('fixture_private_control_required')
    return RoomSettings.load(),SIPSettings.load()


async def until(function,predicate,seconds=40):
    async with asyncio.timeout(seconds):
        while True:
            value=await function()
            if predicate(value):return value
            await asyncio.sleep(.2)


async def docker_server(compose):
    process=await asyncio.create_subprocess_exec('docker','compose','-f',str(compose),'ps','-q','server',
        stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
    output,_=await asyncio.wait_for(process.communicate(),10)
    value=output.decode().strip()
    if process.returncode or not re.fullmatch('[a-f0-9]{12,64}',value):raise ValueError('fixture_server_missing')
    return value


async def start_sip(root,directory,container,label):
    location=private_directory(directory/label);config=read_private(root/'sip-infra/fixture.json')
    config['call_id']='isolation-'+uuid4().hex+'@fixture.invalid';atomic_json(location/'fixture.json',config)
    name='anita-isolation-'+uuid4().hex
    command=['docker','run','--rm','--name',name,'--network','container:'+container,'--read-only','--cap-drop','ALL',
        '--security-opt','no-new-privileges','--memory','128m','--pids-limit','32',
        '--mount','type=bind,src='+str(ROOT/'scripts/sip_client.py')+',dst=/client.py,readonly',
        '--mount','type=bind,src='+str(location)+',dst=/coord',CLIENT_IMAGE,'python','/client.py',
        '--config','/coord/fixture.json','--seconds','85','--wait','0','--lead-in','0','--tone-hz',str(FREQUENCIES[label]),
        '--ready-file','/coord/ready.json','--stop-file','/coord/stop','--progress-file','/coord/progress.json']
    process=await asyncio.create_subprocess_exec(*command,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
    return {'process':process,'directory':location,'name':name,'call_id_full':config['call_id'],'started':time.monotonic()}


async def finish_sip(client):
    (client['directory']/'stop').touch(mode=0o600,exist_ok=True)
    if 'communication' not in client:
        client['communication']=asyncio.create_task(client['process'].communicate())
    stdout,stderr=await asyncio.wait_for(asyncio.shield(client['communication']),12)
    atomic_json(client['directory']/'diagnostic.json',{'returncode':client['process'].returncode,'elapsed_seconds':round(time.monotonic()-client['started'],3),'stderr':stderr.decode(errors='replace')[-16384:]})
    try:result=json.loads(stdout)
    except ValueError:raise ValueError('fixture_client_failed_private_diagnostic') from None
    atomic_json(client['directory']/'result.json',result)
    if client['process'].returncode or not result.get('bye_confirmed'):raise ValueError('fixture_bye_unconfirmed')
    return result


async def sip_row(transport,control,client,allow):
    matches=[]
    for room in (await transport.client.room.list_rooms(api.ListRoomsRequest())).rooms:
        if not room.name.startswith('anita-sip-'):continue
        try:participants=await transport.participants({'room_name':room.name})
        except Exception:continue
        for p in participants:
            if (p.kind==models.ParticipantInfo.SIP and p.attributes.get('sip.callIDFull')==client['call_id_full'] and
                p.attributes.get('sip.trunkID') in allow.trunks and p.attributes.get('sip.ruleID') in allow.rules):
                async with control.pool.connection() as connection:
                    row=await (await connection.execute("SELECT call_id FROM anita_rooms.web_calls WHERE origin='sip' AND room_name=%s AND participant_identity=%s",(room.name,p.identity))).fetchone()
                if row:matches.append(await control.get(str(row['call_id'])))
    if len(matches)>1:raise ValueError('fixture_native_mapping_ambiguous')
    return matches[0] if matches else None


async def token_revocation_probe(transport,settings):
    """A fresh valid product browser JWT must fail solely because room was deleted."""
    name='jwt-sentinel-'+uuid4().hex;identity='browser-'+uuid4().hex;marker=json.dumps({'fixture':uuid4().hex})
    original=None;room=rtc.Room();replayed=rtc.Room();replay_connected=False
    if await transport.rooms(name):raise ValueError('fixture_sentinel_collision')
    try:
        original=await transport.client.room.create_room(api.CreateRoomRequest(name=name,metadata=marker,empty_timeout=30,max_participants=1))
        token=transport.token({'origin':'web','room_name':name,'participant_identity':identity})
        decoded=jwt.decode(token,settings.secret,algorithms=['HS256'],issuer=settings.key)
        if decoded['video'].get('roomCreate') or decoded['exp']-time.time()<45:raise ValueError('fixture_browser_token_contract')
        base=settings.url.replace('ws://','http://',1).replace('wss://','https://',1).rstrip('/')
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as session:
            async with session.get(base+'/rtc/validate',params={'access_token':token}) as response:before=response.status
        if before!=200:raise ValueError('fixture_browser_token_not_valid_before_delete')
        async with asyncio.timeout(10):await room.connect(settings.url,token)
        await transport.client.room.delete_room(api.DeleteRoomRequest(room=name))
        await until(lambda:transport.rooms(name),lambda rows:not rows,5)
        remaining=decoded['exp']-time.time()
        if remaining<30:raise ValueError('fixture_token_expiration_would_confuse_proof')
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as session:
            async with session.get(base+'/rtc/validate',params={'access_token':token}) as response:after=response.status
        try:
            async with asyncio.timeout(7):await replayed.connect(settings.url,token)
            replay_connected=True
        except TimeoutError:raise ValueError('fixture_browser_reconnect_timeout_uncertain') from None
        except Exception:pass
        absent=not await transport.rooms(name)
        passed=after>=400 and not replay_connected and absent and decoded['exp']>time.time()
        if not passed:raise ValueError('fixture_revoked_browser_token_recreated_room')
        return {'passed':True,'valid_before_delete':before,'rejected_after_delete':after,
            'token_unexpired_after_attempt':True,'rtc_reconnect_rejected':True,'room_remains_absent':True}
    finally:
        await room.disconnect();await replayed.disconnect()
        if original:
            rooms=await transport.rooms(name)
            if rooms and len(rooms)==1 and rooms[0].metadata==marker:
                # This exact random name/marker was created only by this probe.
                await transport.client.room.delete_room(api.DeleteRoomRequest(room=name))


def analyze_markers(path,own,frequencies=FREQUENCIES):
    with wave.open(str(path),'rb') as audio:
        if (audio.getframerate(),audio.getnchannels(),audio.getsampwidth())!=(16000,2,2):raise ValueError('fixture_normalized_audio_contract')
        pcm=np.frombuffer(audio.readframes(audio.getnframes()),dtype='<i2').reshape(-1,2)
    # Pure steady markers identify each inbound route independently of generated
    # speech on channel1. 40ms windows reduce spectral leakage between the tones.
    length=640;values=pcm[:len(pcm)//length*length,0].reshape(-1,length).astype(float)
    rms=np.sqrt(np.mean(values**2,axis=1));scores={}
    for label,hz in frequencies.items():
        carrier=np.exp(-2j*np.pi*hz*np.arange(length)/16000)
        amplitude=np.abs(values@carrier)*2/length
        pure=(amplitude>1500)&(amplitude/(np.sqrt(2)*np.maximum(rms,1))>.7)
        scores[label]=int(np.count_nonzero(pure))
    if scores[own]<25 or any(count>2 for key,count in scores.items() if key!=own):raise ValueError('fixture_audio_route_cross_contamination')
    return {'pure_marker_windows':scores,'window_seconds':.04,'channels':2,'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}


async def run(args):
    settings,allow=check_environment(args.env_file,args.control_url)
    directory=private_directory(args.output or args.root/'sip-infra'/('isolation-'+uuid4().hex))
    report={'passed':False,'checks':{},'calls':{},'audio':{}};clients={};rows={};source=None;web_room=rtc.Room();tasks=[]
    control=Control(settings.database_url);transport=Transport(settings)
    owner=uuid4().hex;headers={'X-Anita-Control':settings.control_secret,'X-Anita-Owner':owner,'Idempotency-Key':str(uuid4())}
    source_counter=[0];closing=False;started=time.monotonic();stage='opening_control'
    async def send_web():
        for index in range(4500):
            pcm=struct.pack('<320h',*(int(10000*math.sin(2*math.pi*FREQUENCIES['web']*(index*320+i)/16000)) for i in range(320)))
            await source.capture_frame(rtc.AudioFrame(pcm,16000,1,320));source_counter[0]+=1
            await asyncio.sleep(.02)
    async def row(cid):return await control.get(cid)
    await control.open();await control.initialize()
    try:
        stage='locating_server';container=await docker_server(args.compose)
        async with aiohttp.ClientSession(headers=headers,timeout=aiohttp.ClientTimeout(total=15)) as http:
            async def request(path,method='GET'):
                async with http.request(method,args.control_url+path) as response:
                    if response.status>=300:raise ValueError('fixture_control_request_failed')
                    return await response.json()
            for label in ('sip_a','sip_b'):clients[label]=await start_sip(args.root,directory,container,label)
            stage='creating_web';web=await request('/calls','POST');rows['web']=await control.get(web['call_id'])
            authorization=await request('/calls/'+web['call_id']+'/token','POST')
            await web_room.connect(authorization['serverUrl'],authorization['participantToken'])
            source=rtc.AudioSource(16000,1,queue_size_ms=200)
            await web_room.local_participant.publish_track(rtc.LocalAudioTrack.create_audio_track('microphone',source),rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE,dtx=False))
            for label,client in clients.items():
                stage='waiting_'+label+'_adoption'
                rows[label]=await until(lambda:sip_row(transport,control,client,allow),lambda value:value and value['state']=='active',45)
            rows['web']=await until(lambda:row(web['call_id']),lambda value:value['state']=='active',40)
            for field in ('call_id','conversation_id','recording_id','trace_id'):
                values=[str(value[field]) for value in rows.values()]
                if any(value in ('None','') for value in values) or len(set(values))!=3:raise ValueError('fixture_call_identity_collision')
            report['checks']['three_distinct_active_calls']=True
            tasks.append(asyncio.create_task(send_web()));await asyncio.sleep(3)
            b_before=read_private(clients['sip_b']['directory']/'progress.json')['rtp_sent'];web_before=source_counter[0]
            report['calls']['sip_a_client']=await finish_sip(clients['sip_a'])
            a=await until(lambda:row(str(rows['sip_a']['call_id'])),lambda value:value['state']=='closed',30)
            await asyncio.sleep(2)
            b=await row(str(rows['sip_b']['call_id']));w=await row(web['call_id'])
            b_after=read_private(clients['sip_b']['directory']/'progress.json')
            if (a['cause']!='sip_bye' or b['state']!='active' or w['state']!='active' or
                b_after['state']!='media' or b_after['rtp_sent']<=b_before+10 or source_counter[0]<=web_before+10):
                raise ValueError('fixture_closing_a_interrupted_other_calls')
            report['checks']['closing_a_keeps_sip_b_and_web_active']=True
            web_before=source_counter[0];report['calls']['sip_b_client']=await finish_sip(clients['sip_b'])
            await until(lambda:row(str(rows['sip_b']['call_id'])),lambda value:value['state']=='closed',30);await asyncio.sleep(2)
            w=await row(web['call_id']);participants=await transport.participants(rows['web'])
            if w['state']!='active' or source_counter[0]<=web_before+10 or not any(p.identity==rows['web']['participant_identity'] for p in participants):
                raise ValueError('fixture_closing_b_interrupted_web')
            report['checks']['closing_b_keeps_web_publishing']=True
            tasks[0].cancel();await asyncio.gather(*tasks,return_exceptions=True)
            await web_room.disconnect();await request('/calls/'+web['call_id']+'/end','POST');closing=True
            for label,value in rows.items():
                current=await until(lambda:row(str(value['call_id'])),lambda value:value['delivery'] in ('verified','failed','missing_trace'),125)
                if current['delivery']!='verified':raise ValueError('fixture_automatic_delivery_failed')
                report['calls'][label]={key:str(current[key]) for key in ('call_id','conversation_id','recording_id','trace_id','state','capture','delivery')}
                store=Store(args.recordings_directory);manifest=store.load(str(current['recording_id']))
                if manifest.call_id!=str(current['call_id']):raise ValueError('fixture_manifest_identity_mismatch')
                report['audio'][label]=analyze_markers(store.path(manifest.recording_id,'audio.wav'),label)
            report['checks']['isolated_inbound_audio_markers']=True
            report['checks']['automatic_delivery_all_three']=True
            report['browser_token_replay']=await token_revocation_probe(transport,settings)
            report['passed']=True
    except Exception as error:
        report['failure']={'stage':stage,'type':type(error).__name__,
            'code':str(error) if re.fullmatch(r'[a-z_0-9]{1,100}',str(error)) else 'fixture_stage_failed',
            'elapsed_seconds':round(time.monotonic()-started,3)}
        raise
    finally:
        for task in tasks:task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True);await web_room.disconnect()
        if source:await source.aclose()
        report['clients']={}
        for label,client in clients.items():
            try:
                await finish_sip(client)
                report['clients'][label]={'collected':True,'returncode':client['process'].returncode}
            except Exception as error:
                report['clients'][label]={'collected':False,'returncode':client['process'].returncode,'error_type':type(error).__name__}
                if client['process'].returncode is None:
                    # Stop only our randomly named synthetic client.
                    try:
                        stop=await asyncio.create_subprocess_exec('docker','stop','--time','2',client['name'],stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
                        await asyncio.wait_for(stop.wait(),8)
                        await finish_sip(client)
                    except Exception:pass
        for value in rows.values():
            # Only rows obtained from our unique SIP CallIDs or authenticated web
            # owner are ended. No global reset, truncation, purge or down -v.
            try:await control.end(str(value['call_id']))
            except Exception:pass
        atomic_json(directory/'report.json',report)
        await transport.close();await control.close()
    return report


def main():
    os.umask(0o077);parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True);parser.add_argument('--compose',type=Path,required=True)
    parser.add_argument('--env-file',type=Path,action='append',required=True)
    parser.add_argument('--control-url',required=True);parser.add_argument('--recordings-directory',type=Path,required=True)
    parser.add_argument('--output',type=Path);args=parser.parse_args()
    args.root=args.root.resolve();args.compose=args.compose.resolve();args.recordings_directory=args.recordings_directory.resolve()
    try:result=asyncio.run(run(args));print(json.dumps({'passed':result['passed'],'checks':result['checks']}))
    except Exception as error:
        code=str(error) if re.fullmatch('[a-z_]{1,100}',str(error)) else 'fixture_isolation_failed_private_report'
        parser.exit(1,code+'\n')

if __name__=='__main__':main()
