"""Selective voice configuration on the canonical VPS; only agent restarts."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import time

from dotenv import dotenv_values
from anita.config import Settings
from anita.recordings.store import private_directory, sync_directory
from anita.rooms.maintenance import maintenance
from anita.voice import VOICE_KEYS, APPLICATION_KEYS, select_voice
from scripts import telefonia_vps as vps
from scripts.langfuse_publico import wait_idle, private_ready


def validate_application(values):
    if set(values) - APPLICATION_KEYS or not values.get('OPENAI_API_KEY'):
        raise ValueError('voice_selective_application_required')
    settings = Settings('gpt-realtime-2.1', 'marin', values['OPENAI_API_KEY'],
        values.get('TWENTY_BASE_URL',''), values.get('TWENTY_API_KEY',''),
        voice_provider=values.get('ANITA_VOICE_PROVIDER','openai'),
        eleven_api_key=values.get('ELEVEN_API_KEY',''),
        eleven_voice_id=values.get('ELEVENLABS_VOICE_ID',''),
        eleven_voice_id_alternative=values.get('ELEVENLABS_VOICE_ID_ALTERNATIVA',''),
        eleven_model=values.get('ELEVENLABS_MODEL','eleven_flash_v2_5'))
    return select_voice(settings)


def replace_application(target, values):
    validate_application(values)
    stat=vps.private_file(target).stat()
    temporary=target.with_name('.voice-'+secrets.token_hex(8))
    try:
        vps.write_env(temporary,values)
        os.chown(temporary,stat.st_uid,stat.st_gid)
        os.replace(temporary,target);sync_directory(target.parent)
    finally:
        temporary.unlink(missing_ok=True)


def agent_ready(directory, timeout=45):
    """Require stable new process, successful worker registration and HTTP health."""
    from http.client import HTTPConnection
    deadline=time.monotonic()+timeout
    stable=None;previous=None
    while time.monotonic()<deadline:
        try:
            vps.command(['systemctl','is-active','--quiet','anita-agent.service'],timeout=3)
            pid=vps.command(['systemctl','show','anita-agent.service','--property=MainPID','--value'],capture=True)
            invocation=vps.command(['systemctl','show','anita-agent.service','--property=InvocationID','--value'],capture=True)
            if not re.fullmatch('[1-9][0-9]*',pid or '') or not re.fullmatch('[a-f0-9]{32}',invocation or ''):
                raise RuntimeError('voice_agent_identity_pending')
            logs=vps.command(['journalctl','--no-pager','-n','200','-o','json','_SYSTEMD_INVOCATION_ID='+invocation],capture=True)
            registered=any('registered worker' in json.loads(line).get('MESSAGE','') for line in logs.splitlines())
            if not registered:raise RuntimeError('voice_agent_registration_pending')
            connection=HTTPConnection('127.0.0.1',8081,timeout=1)
            try:
                connection.request('GET','/');response=connection.getresponse()
                healthy=response.status==200;response.close()
            finally:connection.close()
            if not healthy:raise RuntimeError('voice_agent_health_pending')
            private_ready(directory,timeout=3)
            identity=(pid,invocation)
            if previous!=identity:stable=time.monotonic();previous=identity
            if time.monotonic()-stable>=5:return
        except (OSError,RuntimeError,ValueError):stable=None;previous=None
        time.sleep(.25)
    raise RuntimeError('voice_agent_readiness_failed')


def restart(directory):
    vps.command(['systemctl','restart','anita-agent.service'],timeout=90)
    agent_ready(directory)


def change(directory, patch=None, *, snapshot=None):
    directory=Path(directory)
    vps.require_host(directory);vps.verify_resources(directory)
    vps.verify_units(directory,['anita-agent.service','anita-publisher.service'])
    if patch is not None and (set(patch)-VOICE_KEYS or any(value is None for value in patch.values())):
        raise ValueError('voice_selective_patch_required')
    failure=None;result=None
    with maintenance(vps.DATA/'sip-draining'):
        wait_idle(directory)
        target=directory/'application.env'
        # Validation/snapshot failures have not changed the running agent. Leave
        # the owned gate normally, then report the error to the operator.
        try:
            before=dotenv_values(vps.private_file(target))
            validate_application(before)
            folder=private_directory(directory/'voice')
            if snapshot is not None:
                snapshot=Path(snapshot)
                if snapshot.parent.resolve()!=folder.resolve():raise ValueError('voice_snapshot_scope_invalid')
                old=dotenv_values(vps.private_file(snapshot))
                if set(old)-VOICE_KEYS:raise ValueError('voice_snapshot_keys_invalid')
                after={key:value for key,value in before.items() if key not in VOICE_KEYS}
                after.update(old)
            else:
                after={**before, **patch}
            selected=validate_application(after)
            saved=folder/('before-'+secrets.token_hex(16)+'.env')
            vps.write_env(saved,{key:value for key,value in before.items() if key in VOICE_KEYS})
        except Exception as error:
            failure=error
        if failure is None:
            try:
                replace_application(target,after);restart(directory)
                result=dict(status='ok',provider=selected.provider,snapshot=str(saved))
            except Exception:
                # Uncertain restoration propagates through maintenance and keeps
                # its owned gate. A verified restoration leaves it normally.
                replace_application(target,before);restart(directory)
                failure=RuntimeError('voice_change_rolled_back')
    if failure is not None:raise failure
    return result


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['apply','rollback'])
    parser.add_argument('--directory',type=Path,default=vps.CONFIG)
    parser.add_argument('--voice-env',type=Path)
    parser.add_argument('--snapshot',type=Path)
    args=parser.parse_args()
    try:
        if args.action=='apply':
            if not args.voice_env or args.snapshot:raise ValueError('voice_env_required')
            result=change(args.directory,dotenv_values(vps.private_file(args.voice_env)))
        else:
            if not args.snapshot or args.voice_env:raise ValueError('voice_snapshot_required')
            result=change(args.directory,snapshot=args.snapshot)
        print(json.dumps(result))
    except Exception as error:
        code=str(error) if re.fullmatch('[a-z_]{1,100}',str(error)) else 'voice_operation_failed'
        parser.exit(1,code+'\n')


if __name__=='__main__':main()
