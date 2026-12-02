"""Synthetic subprocess fixture. No devices, environment loading or network."""
import argparse
import asyncio
import json
import multiprocessing
import os
import signal
import time
from pathlib import Path

from anita.recordings.signals import child_signal_policy,start_child


def delayed_child(connection):
    # Deliberately expose the bootstrap interval: inherited mask must protect it.
    time.sleep(.5)
    child_signal_policy()
    connection.send('survived');connection.close()


async def run(mode,root):
    interrupted=asyncio.Event()
    # Wake the selector too: Event.set from a plain Python signal handler can
    # otherwise wait until the timer on macOS (PEP 475 syscall retry).
    asyncio.get_running_loop().add_signal_handler(signal.SIGINT,interrupted.set)
    if mode=='bootstrap':
        context=multiprocessing.get_context('spawn')
        read,write=context.Pipe(False)
        process=context.Process(target=delayed_child,args=(write,))
        try:
            start_child(process);write.close()
            print(json.dumps({'ready':True,'child':process.pid}),flush=True)
            await asyncio.wait_for(interrupted.wait(),5)
            deadline=time.monotonic()+5
            while not read.poll() and time.monotonic()<deadline: await asyncio.sleep(.01)
            survived=read.poll() and read.recv()=='survived'
            process.join(1)
            print(json.dumps({'survived':survived,'reaped':not process.is_alive(),'exit':process.exitcode}),flush=True)
        finally:
            if process.pid:
                if process.is_alive(): process.kill()
                process.join(1)
            process.close();read.close();write.close()
        return
    import numpy as np
    import wave
    from uuid import uuid4
    from livekit import rtc
    from anita.recordings.capture import RecordingCapture
    capture=RecordingCapture(root,str(uuid4()),uuid4().hex,uuid4().hex[:16],source='synthetic',min_free=0)
    try:
        for index in range(20):
            for channel,value in ((0,4000),(1,-6000)):
                pcm=np.full(320,value,dtype='<i2')
                capture.push(channel,capture.t0+index*.02,rtc.AudioFrame(pcm.tobytes(),16000,1,320))
        path=capture.store.path(capture.manifest.recording_id,'audio.wav')
        deadline=time.monotonic()+5
        while (not path.exists() or path.stat().st_size<44+6400*4) and time.monotonic()<deadline:
            await asyncio.sleep(.01)
        print(json.dumps({'ready':True,'child':capture.encoder.process.pid}),flush=True)
        await asyncio.wait_for(interrupted.wait(),5)
        await asyncio.sleep(.1)
        survived=capture.encoder.process.is_alive()
        result=await capture.close()
        with wave.open(str(path),'rb') as audio:
            pcm=np.frombuffer(audio.readframes(audio.getnframes()),dtype='<i2').reshape(-1,2)
        print(json.dumps({'survived':survived,'capture':result.capture,'cause':result.cause,
            'exact':len(pcm)==6400 and bool(np.all(pcm[:,0]==4000)) and bool(np.all(pcm[:,1]==-6000)),
            'reaped':not capture.encoder.process.is_alive()}),flush=True)
    finally:
        if not capture.closed: await capture.close(normal=False)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode',choices=('capture','bootstrap'))
    parser.add_argument('root',type=Path)
    args=parser.parse_args()
    asyncio.run(run(args.mode,args.root))
