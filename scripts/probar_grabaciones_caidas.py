"""SIGKILL synthetic capture and recover from a fresh process, without network/devices."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import signal
import sys
import time
from uuid import uuid4

import numpy as np
from livekit import rtc
from anita.recordings.capture import RecordingCapture
from anita.recordings.store import Store,atomic_json,private_directory
from anita.recordings.processor import Processor
from anita.integrations.langfuse_media import MediaError
from anita.config import VERIFICATIONS_DIR


async def capture_worker(directory):
    capture=RecordingCapture(directory,str(uuid4()),uuid4().hex,uuid4().hex[:16],source='synthetic',min_free=0)
    print(json.dumps(capture.manifest.identity),flush=True)
    while True:
        pcm=np.full(320,4000,dtype='<i2')
        capture.push(0,time.time()-.02,rtc.AudioFrame(pcm.tobytes(),16000,1,320))
        await asyncio.sleep(.02)


async def run(directory):
    private_directory(directory)
    worker=await asyncio.create_subprocess_exec(sys.executable,'-m','scripts.probar_grabaciones_caidas','--capture-worker',str(directory),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
    identity=json.loads(await asyncio.wait_for(worker.stdout.readline(),5))
    store=Store(directory);rid=identity['recording_id']
    path=store.path(rid,'audio.wav')
    deadline=time.monotonic()+5
    while not path.exists() or path.stat().st_size<=44:
        if time.monotonic()>deadline: raise TimeoutError('fixture_not_written')
        await asyncio.sleep(.05)
    await asyncio.sleep(.3)
    worker.kill();await worker.wait()
    await asyncio.sleep(.5)
    manifest=store.load(rid)
    class Repository:
        async def get(self,cid):
            return {'metadata':{'recording':identity,'observability':{'trace_id':identity['trace_id']}},'lifecycle':'abandoned'}
    class MissingTrace:
        async def trace(self,m): raise MediaError('missing_trace')
    result=await Processor(store,Repository(),MissingTrace()).process(rid,retry=True)
    checks={'parent_sigkill':worker.returncode==-signal.SIGKILL,'discovered_new_process':manifest.capture=='recording',
        'partial_not_finalized':result.capture=='partial','repair_decodable':result.duration>.1 and result.size>44 and bool(result.sha256),
        'missing_trace_no_recreation':result.delivery=='missing_trace','lease_released':result.lease_until==0}
    evidence={**identity,'checks':checks,'duration':result.duration,'capture':result.capture,'delivery':result.delivery,'cause':result.cause}
    atomic_json(VERIFICATIONS_DIR/'recordings-sigkill.json',evidence)
    print(json.dumps(evidence))
    if not all(checks.values()): raise SystemExit(1)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('directory',type=Path);parser.add_argument('--capture-worker',action='store_true')
    args=parser.parse_args();os.umask(0o077)
    asyncio.run(capture_worker(args.directory) if args.capture_worker else run(args.directory))
if __name__=='__main__': main()
