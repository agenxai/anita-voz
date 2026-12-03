"""Run the private SIP client without a microphone, host SIP ports or provider APIs."""
import argparse
import json
import os
from pathlib import Path
import subprocess
from scripts.sip_local import ROOT
from anita.recordings.store import private_directory,atomic_json

CLIENT_IMAGE='python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3'


def main():
    os.umask(0o077);parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=ROOT)
    parser.add_argument('--compose',type=Path);parser.add_argument('--audio',type=Path);parser.add_argument('--lead-in',type=int,default=12);parser.add_argument('--wait',type=int,default=5);args=parser.parse_args()
    if not 0<=args.wait<=90:raise ValueError('fixture_wait_invalid')
    root=args.root.resolve();compose=args.compose or root/'compose.livekit.yaml'
    result=subprocess.run(['docker','compose','-f',str(compose),'ps','-q','server'],check=True,capture_output=True,text=True,timeout=10)
    container=result.stdout.strip()
    if not container or len(container.splitlines())!=1:raise ValueError('fixture_server_missing')
    directory=private_directory(root/'sip-infra/evidence')
    command=['docker','run','--rm','--network','container:'+container,'--read-only','--cap-drop','ALL',
        '--security-opt','no-new-privileges','--memory','128m','--pids-limit','32',
        '--mount','type=bind,src='+str(ROOT/'scripts/sip_client.py')+',dst=/client.py,readonly',
        '--mount','type=bind,src='+str(root/'sip-infra/fixture.json')+',dst=/fixture.json,readonly',
        '--mount','type=bind,src='+str(directory)+',dst=/evidence']
    if args.audio:command+=['--mount','type=bind,src='+str(args.audio.resolve())+',dst=/input.wav,readonly']
    command += [CLIENT_IMAGE,'python','/client.py','--config','/fixture.json','--output','/evidence/received.pcmu','--wait',str(args.wait),'--lead-in',str(args.lead_in)]
    if args.audio:command+=['--audio','/input.wav']
    result=subprocess.run(command,capture_output=True,text=True,timeout=200)
    # Potential headers/SDP/credentials stay only in private ignored diagnostics.
    atomic_json(directory/'diagnostic.json',{'returncode':result.returncode,'stderr':result.stderr[-16384:]})
    try:report=json.loads(result.stdout)
    except ValueError:raise RuntimeError('sip_fixture_failed_private_diagnostics_required') from None
    atomic_json(directory/'report.json',report);print(json.dumps(report))
    raise SystemExit(result.returncode)

if __name__=='__main__':main()
