"""Isolated SP-1: synthetic PCM only, private S3/auth/migration/media evidence.

Uses recordings-infra/spike credentials and ports 3001/18333/19000 exclusively.
No microphone, loudspeaker, OpenAI or Twenty is opened by this script.
"""
import argparse
import asyncio
from dataclasses import replace
from datetime import datetime,timezone,timedelta
import hashlib
import json
import os
from pathlib import Path
import time
from uuid import uuid4

import aiohttp
from dotenv import dotenv_values
import numpy as np
from livekit import rtc

from anita.config import get_settings,VERIFICATIONS_DIR
from anita.history.capture import SessionCapture
from anita.integrations.history_postgres import HistoryPostgres
from anita.integrations.langfuse_media import LangfuseMedia
from anita.integrations.s3_archive import client,ensure_bucket,copy_verified,inventory
from anita.observability.runtime import ConversationObservation
from anita.recordings.capture import RecordingCapture
from anita.recordings.processor import Processor
from anita.recordings.store import atomic_json,private_directory
from anita.services.history import HistoryRecorder

ROOT=Path(__file__).resolve().parents[1]
INFRA=ROOT/'recordings-infra/spike'


def settings():
    env=dotenv_values(INFRA/'langfuse.env')
    return replace(get_settings(),observability_enabled=True,langfuse_base_url='http://localhost:3001',
        langfuse_public_key=env['LANGFUSE_PUBLIC_KEY'],langfuse_secret_key=env['LANGFUSE_SECRET_KEY'],langfuse_project_id='anita-dev')


def s3_clients():
    env=dotenv_values(INFRA/'seaweed.env');lf=dotenv_values(INFRA/'langfuse.env')
    destination=client('http://localhost:18333',env['LF_SEAWEED_ACCESS_KEY'],env['LF_SEAWEED_SECRET_KEY'])
    source=client('http://localhost:19000','langfuse',lf['LF_MINIO_PASSWORD'])
    return source,destination


async def storage():
    source,destination=s3_clients()
    ensure_bucket(source,'langfuse');ensure_bucket(destination,'langfuse','http://localhost:3001')
    prefix='migration-fixture/'+uuid4().hex+'/'
    # 130 items guarantee pagination with PageSize128; binary bytes and metadata/tags.
    for index in range(130):
        source.put_object(Bucket='langfuse',Key=prefix+str(index),Body=bytes(range(256))*3,
            ContentType='application/octet-stream',Metadata={'fixture':'synthetic'},CacheControl='private',Tagging='source=fixture')
    before,after=copy_verified(source,destination,'langfuse',temporary_directory=private_directory(INFRA/'temporary'))
    forward=all(after.get(k)==v for k,v in before.items())
    destination.put_object(Bucket='langfuse',Key=prefix+'new-after-cutover',Body=b'rollback-new-fixture',ContentType='text/plain')
    new,rolled=copy_verified(destination,source,'langfuse',temporary_directory=INFRA/'temporary')
    rollback=all(rolled.get(k)==v for k,v in new.items())
    # Keep all fixtures intact: verification evidence and restart rehearsal reuse them.
    async with aiohttp.ClientSession(trust_env=False) as http:
        url='http://localhost:18333/langfuse/'+prefix+'0'
        async with http.get(url) as response: anonymous=response.status
        signed=destination.generate_presigned_url('get_object',Params={'Bucket':'langfuse','Key':prefix+'0'},ExpiresIn=900)
        async with http.get(signed,headers={'Range':'bytes=10-19','Origin':'http://localhost:3001'}) as response:
            ranged=response.status;range_data=await response.read();cors=response.headers.get('Access-Control-Allow-Origin')
        invalid=signed.replace('X-Amz-Signature=','X-Amz-Signature=0')
        async with http.get(invalid) as response: invalid_status=response.status
        expired=destination.generate_presigned_url('get_object',Params={'Bucket':'langfuse','Key':prefix+'0'},ExpiresIn=1)
        await asyncio.sleep(2)
        async with http.get(expired) as response: expired_status=response.status
    result={'objects':len(before),'forward_hash_metadata':forward,'rollback_preserves_new':rollback,
        'anonymous_status':anonymous,'invalid_signature_status':invalid_status,'expired_status':expired_status,
        'range_status':ranged,'range_bytes_verified':range_data==bytes(range(10,20)),
        'cors':cors=='http://localhost:3001','fixture_prefix':prefix,
        'passed':forward and rollback and anonymous in (401,403) and invalid_status in (401,403) and expired_status in (401,403) and ranged==206 and range_data==bytes(range(10,20)) and cors=='http://localhost:3001'}
    atomic_json(VERIFICATIONS_DIR/'recordings-spike-storage.json',result)
    print(json.dumps(result))
    if not result['passed']: raise SystemExit(1)


async def media(tone=440):
    configuration=settings()
    dsn=os.environ.get('HISTORY_TEST_DATABASE_URL','')
    if not dsn: raise SystemExit('Falta HISTORY_TEST_DATABASE_URL aislada.')
    repository=HistoryPostgres(dsn);await repository.open();await repository.migrate()
    recorder=HistoryRecorder(repository,str(INFRA/'journal'))
    observation=ConversationObservation(recorder.conversation_id,configuration)
    identity=observation.root.get_span_context()
    recording=RecordingCapture(INFRA/'recordings',recorder.conversation_id,format(identity.trace_id,'032x'),format(identity.span_id,'016x'),source='synthetic',min_free=0)
    try:
        await recorder.start({'purpose':'recordings_sp1_synthetic','recording':recording.reference,'observability':dict(observation.diagnostic)})
        # Common timeline; low distinct tones per channel, no sound device.
        for index in range(50):
            for channel,hertz in ((0,tone),(1,tone+220)):
                t=np.arange(320)/16000+index*.02
                pcm=(np.sin(t*2*np.pi*hertz)*8000).astype('<i2')
                recording.push(channel,recording.t0+index*.02,rtc.AudioFrame(pcm.tobytes(),16000,1,len(pcm)))
            await asyncio.sleep(.001)
        manifest=await recording.close()
        await recorder.close(reason='synthetic_sp1',gaps=set(),report_available=False)
        observation.set_capture(recorder.finalized_capture);await observation.close(repository)
        async with LangfuseMedia(configuration.langfuse_base_url,configuration.langfuse_public_key,
                configuration.langfuse_secret_key,media_origin='http://localhost:18333') as transport:
            processor=Processor(recording.store,repository,transport)
            for _ in range(5):
                manifest=await processor.process(manifest.recording_id,retry=True)
                if manifest.delivery=='verified': break
                await asyncio.sleep(3)
        result={**manifest.identity,'capture':manifest.capture,'delivery':manifest.delivery,
            'delivery_error':manifest.delivery_error,'sha256':manifest.sha256,'duration':manifest.duration,
            'size':manifest.size,'media_id':manifest.media_id,'passed':manifest.delivery=='verified'}
        atomic_json(VERIFICATIONS_DIR/'recordings-spike-media.json',result)
        print(json.dumps(result))
        if not result['passed']: raise SystemExit(1)
    finally:
        if not recording.closed: await recording.close(normal=False)
        if not recorder.closed: await recorder.close(reason='test_failed',gaps={'test_failed'})
        if not observation.closed: await observation.close(repository)
        await repository.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('command',choices=['storage','media'])
    parser.add_argument('--tone',type=int,default=440)
    args=parser.parse_args();os.umask(0o077)
    asyncio.run(storage() if args.command=='storage' else media(args.tone))

if __name__=='__main__': main()
