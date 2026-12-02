"""SIGKILL decoder/CLI leaves a Docker orphan; startup cleanup removes only own RID."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time
from uuid import uuid4
from anita.recordings.store import Store,RoomManifest,private_directory
from anita.rooms.worker import cleanup_orphans


async def run(args):
    os.umask(0o077);store=Store(Path('livekit-infra/decoder-fault-test').absolute())
    rid=str(uuid4());call=str(uuid4());private_directory(store.directory(rid))
    manifest=RoomManifest(rid,str(uuid4()),'1'*32,'2'*16,'3'*16,call_id=call,
        room_name='decoder-fixture',user_identity='fixture-user',agent_identity='fixture-agent',
        object_key='rooms/'+call+'/'+rid+'/original.ogg')
    store.save(manifest);shutil.copyfile(args.original,store.path(rid,'original.ogg'));store.path(rid,'original.ogg').chmod(0o600)
    store.path(rid,'normalized.tmp.wav').touch(mode=0o600)
    code='''import sys
from anita.recordings.store import Store
from anita.rooms.media import run_decoder
s=Store(sys.argv[1]);rid=sys.argv[2]
with s.lock(rid):
 run_decoder(['ffmpeg','-re','-stream_loop','-1','-i',str(s.path(rid,'original.ogg')),'-f','null','-'],directory=s.directory(rid))
'''
    name='anita-decode-'+rid+'-ffmpeg';proc=None;report={'recording_id':rid,'passed':False}
    try:
        proc=subprocess.Popen([sys.executable,'-c',code,str(store.root),rid],start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        deadline=time.monotonic()+20;info=None
        while time.monotonic()<deadline:
            result=subprocess.run(['docker','inspect',name],capture_output=True)
            if result.returncode==0:
                candidate=json.loads(result.stdout)[0]
                if candidate['State']['Running']:info=candidate;break
            await asyncio.sleep(.1)
        if not info:raise ValueError('decoder_not_running')
        host=info['HostConfig']
        report['limits']={'memory':host['Memory'],'swap':host['MemorySwap'],'network':host['NetworkMode'],
            'readonly':host['ReadonlyRootfs'],'pids':host['PidsLimit'],'capdrop':host['CapDrop']}
        os.killpg(proc.pid,signal.SIGKILL);proc.wait(timeout=3)
        report['parent_sigkill']=proc.returncode==-9
        result=subprocess.run(['docker','inspect',name],capture_output=True)
        report['orphan_existed']=result.returncode==0
        await cleanup_orphans(store)
        report['orphan_removed']=subprocess.run(['docker','inspect',name],capture_output=True).returncode!=0
        report['passed']=all((report['parent_sigkill'],report['orphan_existed'],report['orphan_removed'],host['Memory']==512*1024**2,host['NetworkMode']=='none',host['ReadonlyRootfs']))
    finally:
        if proc and proc.poll() is None:os.killpg(proc.pid,signal.SIGKILL);proc.wait(timeout=3)
        subprocess.run(['docker','rm','-f',name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=5)
        path=Path('verificaciones/salas-decoder-sigkill.json');path.write_text(json.dumps(report,indent=2));path.chmod(0o600)
    print(json.dumps(report))
    if not report['passed']:raise ValueError('decoder_fault_failed')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('original',type=Path)
    asyncio.run(run(parser.parse_args()))
