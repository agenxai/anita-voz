"""Direct synthetic TLS/SRTP probe through an ALREADY running LiveKit SIP node.

No Twilio, DNS or PSTN APIs. No outbound trunk is persisted: the fixed public
endpoint is explicit in a private reviewed fixture manifest. The remote side
must have a dedicated fictitious DID, Digest+/32 fixture trunk, SRTP REQUIRE and
memory CRM agent, BEFORE the real number is associated. Never run against the
production DID. This script starts/stops only its own temporary probe rooms.

A plain-media negative is evaluated only after the encrypted positive, using
the same destination, configuration and credentials.415/488/606 are negotiation
evidence in that controlled comparison; other concurrent changes prevent
attributing the rejection to encryption.403/canceled/timeouts are inconclusive.
"""
import argparse
import asyncio
import hashlib
import json
import math
import os
from pathlib import Path
import re
import socket
import ssl
import struct
import time
from uuid import uuid4
from dotenv import dotenv_values
from livekit import api,rtc
from livekit.protocol import sip
from google.protobuf.duration_pb2 import Duration
from anita.recordings.store import private_directory,atomic_json
from anita.rooms.config import RoomSettings
from scripts.sip_local import DID,read_private


def manifest(path):
    value=read_private(path)
    if (not re.fullmatch(r'(?:[a-z0-9-]+\.)+[a-z]{2,63}',value.get('host','')) or value.get('port')!=5061 or
        value.get('did')!=DID or not value.get('username') or not value.get('password') or
        value.get('remote_fixture_crm')!='memory' or value.get('no_pstn_route') is not True or
        not value.get('source_acl_reviewed') or not value.get('fixture_namespace')):
        raise ValueError('secure_probe_reviewed_synthetic_manifest_required')
    return value


def validate_positive_baseline(config,baseline,ip):
    if (baseline.get('passed') is not True or baseline.get('host')!=config['host'] or
        not 0<=time.time()-baseline.get('verified_at',0)<=120 or
        baseline.get('tls',{}).get('peer_ip')!=ip or
        baseline.get('tls',{}).get('tls_verified') is not True or
        baseline.get('secure_call',{}).get('answered') is not True):
        raise ValueError('secure_probe_fresh_positive_baseline_required')


def tls_probe(config,*,expect_rejected=False,baseline=None):
    context=ssl.create_default_context();context.minimum_version=ssl.TLSVersion.TLSv1_2
    try:ip=socket.gethostbyname(config['host'])
    except OSError:raise ValueError('secure_probe_dns_failed_not_acl_evidence') from None
    if expect_rejected:validate_positive_baseline(config,baseline or {},ip)
    try:
        connection=socket.create_connection((ip,5061),timeout=5)
    except (ConnectionRefusedError,TimeoutError):
        if expect_rejected:return {'source_rejected':True,'tls_verified':False,'positive_baseline_verified':True,'peer_ip':ip}
        raise ValueError('secure_probe_connection_failed') from None
    try:
        with connection:
            with context.wrap_socket(connection,server_hostname=config['host']) as secured:
                result={'tls_verified':True,'peer_ip':ip,'version':secured.version(),
                    'certificate_sha256':hashlib.sha256(secured.getpeercert(binary_form=True)).hexdigest()}
    except (OSError,ssl.SSLError):
        raise ValueError('secure_probe_tls_verification_failed') from None
    if expect_rejected:raise ValueError('secure_probe_unauthorized_source_reached_tls')
    # A successful TLS handshake distinguishes a plain-protocol rejection from
    # a dead endpoint. OPTIONS creates no call/model/CRM session.
    with socket.create_connection((config['host'],5061),timeout=5) as connection:
        connection.settimeout(3)
        connection.sendall(b'OPTIONS sip:fixture.invalid SIP/2.0\r\nVia: SIP/2.0/TCP fixture.invalid;branch=z9hG4bKfixture\r\nFrom: <sip:fixture@fixture.invalid>;tag=fixture\r\nTo: <sip:fixture@fixture.invalid>\r\nCall-ID: synthetic-tls-negative@fixture.invalid\r\nCSeq: 1 OPTIONS\r\nContent-Length: 0\r\n\r\n')
        try:response=connection.recv(256)
        except (OSError,socket.timeout):response=b''
    if response.startswith(b'SIP/2.0'):raise ValueError('secure_probe_plain_sip_accepted_on_tls_port')
    return dict(result,plain_sip_on_tls_rejected=True)


def explicit_media_rejection(error,*,positive_verified):
    # Authorization/ACL403, cancellation, timeout and absent metadata are never
    # evidence of media negotiation. Caller must first prove the same encrypted
    # destination/config/credentials; other changes invalidate attribution.
    metadata=getattr(error,'metadata',{}) or {}
    return (positive_verified and not isinstance(error,TimeoutError) and getattr(error,'code',None) not in ('canceled','deadline_exceeded') and
        str(metadata.get('sip_status_code')) in ('415','488','606'))


async def call(client,settings,config,*,encryption,expected_answer,positive_verified=False):
    name='secure-probe-'+uuid4().hex;identity='probe-sip-'+uuid4().hex;browser='probe-audio-'+uuid4().hex
    marker=json.dumps({'fixture_namespace':config['fixture_namespace'],'probe':uuid4().hex},sort_keys=True)
    room=rtc.Room();source=None;tasks=[];received=[0];audio_bytes=[0];participant=None;owned=None
    request=sip.CreateSIPParticipantRequest(
        trunk=sip.SIPOutboundConfig(hostname=config['host']+':5061',transport=sip.SIP_TRANSPORT_TLS,
            auth_username=config['username'],auth_password=config['password']),
        sip_call_to=DID,sip_number=DID,room_name=name,participant_identity=identity,
        hide_phone_number=True,play_ringtone=False,wait_until_answered=True,
        media_encryption=encryption,ringing_timeout=Duration(seconds=25),max_call_duration=Duration(seconds=60))
    try:
        if (await client.room.list_rooms(api.ListRoomsRequest(names=[name]))).rooms:raise ValueError('secure_probe_room_collision')
        owned=await client.room.create_room(api.CreateRoomRequest(name=name,metadata=marker,empty_timeout=30,max_participants=2))
        token=api.AccessToken(settings.key,settings.secret).with_identity(browser).with_grants(api.VideoGrants(room_join=True,room=name)).to_jwt()
        async def consume(track):
            async for event in rtc.AudioStream(track,sample_rate=16000,num_channels=1,capacity=100):
                received[0]+=event.frame.samples_per_channel
                if any(event.frame.data):audio_bytes[0]+=event.frame.data.nbytes
        @room.on('track_subscribed')
        def subscribed(track,*_):tasks.append(asyncio.create_task(consume(track)))
        await room.connect(settings.url,token);source=rtc.AudioSource(16000,1,queue_size_ms=200)
        await room.local_participant.publish_track(rtc.LocalAudioTrack.create_audio_track('microphone',source),rtc.TrackPublishOptions(source=rtc.TrackSource.SOURCE_MICROPHONE,dtx=False))
        try:participant=await client.sip.create_sip_participant(request,timeout=35)
        except Exception as error:
            # A timeout/network error does not prove SRTP enforcement. Require an
            # explicit SIP negotiation/auth rejection status from the SDK error.
            metadata=getattr(error,'metadata',{}) or {}
            status=metadata.get('sip_status_code') or metadata.get('sip_status')
            if not expected_answer and explicit_media_rejection(error,positive_verified=positive_verified):
                return {'media_encryption':'disabled','explicit_rejection':True,'sip_status':int(status)}
            raise ValueError('secure_probe_call_rejected_or_uncertain') from None
        if not expected_answer:raise ValueError('secure_probe_unencrypted_media_was_accepted')
        for index in range(200):
            data=struct.pack('<320h',*(int(7000*math.sin(2*math.pi*440*(index*320+i)/16000)) for i in range(320)))
            await source.capture_frame(rtc.AudioFrame(data,16000,1,320));await asyncio.sleep(.02)
        await source.wait_for_playout()
        async with asyncio.timeout(20):
            while received[0]<16000 or audio_bytes[0]<32000:await asyncio.sleep(.2)
        participants=(await client.room.list_participants(api.ListParticipantsRequest(room=name))).participants
        own=[p for p in participants if p.identity==identity and p.attributes.get('sip.callStatus')=='active']
        if len(own)!=1:raise ValueError('secure_probe_participant_not_active')
        return {'media_encryption':'require','tls_transport':True,'answered':True,
            'received_samples':received[0],'nonzero_audio_bytes':audio_bytes[0],
            'sip_call_id':participant.sip_call_id,'probe_room_sid':owned.sid}
    finally:
        # Delete only our random room with the exact marker/SID; no reusable
        # trunk, number association, service, volume or foreign room is touched.
        if owned:
            rooms=(await client.room.list_rooms(api.ListRoomsRequest(names=[name]))).rooms
            if rooms and len(rooms)==1 and rooms[0].sid==owned.sid and rooms[0].metadata==marker:
                await client.room.delete_room(api.DeleteRoomRequest(room=name))
        await room.disconnect()
        if source:await source.aclose()
        for task in tasks:task.cancel()
        await asyncio.gather(*tasks,return_exceptions=True)


async def run(args):
    if os.getenv('ANITA_ALLOW_SYNTHETIC_OPENAI')!='true':raise ValueError('secure_probe_explicit_authorization_required')
    config=manifest(args.manifest)
    directory=private_directory(args.output);result={'passed':False,'scope':'direct_fixture_no_pstn','host':config['host']}
    result['tls']=await asyncio.to_thread(tls_probe,config,expect_rejected=args.expect_source_rejected,baseline=read_private(args.positive_baseline) if args.positive_baseline else None)
    if args.expect_source_rejected:
        result['passed']=True;atomic_json(directory/'report.json',result);return result
    for path in args.env_file:
        if path.is_symlink() or path.stat().st_mode&0o077:raise ValueError('secure_probe_private_env_required')
        for key,value in dotenv_values(path).items():
            if value is not None:os.environ[key]=value
    if os.environ.get('HISTORY_DATABASE_URL')!=os.environ.get('HISTORY_TEST_DATABASE_URL') or not os.getenv('HISTORY_TEST_DATABASE_URL'):
        raise ValueError('secure_probe_isolated_history_required')
    settings=RoomSettings.load()
    try:
        async with api.LiveKitAPI(settings.url,settings.key,settings.secret) as client:
            result['secure_call']=await call(client,settings,config,encryption=sip.SIP_MEDIA_ENCRYPT_REQUIRE,expected_answer=True)
            result['plain_media_negative']=await call(client,settings,config,encryption=sip.SIP_MEDIA_ENCRYPT_DISABLE,expected_answer=False,positive_verified=result['secure_call'].get('answered') is True)
        result['passed']=True;result['verified_at']=time.time()
    finally:atomic_json(directory/'report.json',result)
    return result


def main():
    os.umask(0o077);parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--positive-baseline',type=Path);parser.add_argument('--env-file',type=Path,action='append',default=[]);parser.add_argument('--expect-source-rejected',action='store_true');args=parser.parse_args()
    try:result=asyncio.run(run(args));print(json.dumps({'passed':result['passed'],'scope':result['scope']}))
    except Exception as error:
        code=str(error) if re.fullmatch('[a-z_]{1,100}',str(error)) else 'secure_probe_failed_private_report'
        parser.exit(1,code+'\n')

if __name__=='__main__':main()
