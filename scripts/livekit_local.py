"""Prepare new local credentials without replacing existing resources or keys."""
import argparse
import json
import os
from pathlib import Path
import secrets
from dotenv import dotenv_values
from anita.recordings.store import private_directory,atomic_json,sync_directory

ROOT=Path(__file__).resolve().parents[1]


def initialize(root=ROOT):
    directory=private_directory(root/'livekit-infra')
    for name in ('backup','spike','recordings'): private_directory(directory/name)
    env=root/'.env.rooms.local'
    if env.exists():
        if env.is_symlink() or env.stat().st_mode&0o077: raise ValueError('credentials_not_private')
        return False
    key='rooms'+secrets.token_hex(8); secret=secrets.token_hex(32)
    s3key='egress-'+secrets.token_hex(8);s3secret=secrets.token_hex(32)
    s3config=root/'recordings-infra/s3.json'
    if s3config.is_symlink() or s3config.stat().st_mode&0o077: raise ValueError('credentials_not_private')
    content=json.loads(s3config.read_text())
    backup=directory/'s3-before-rooms.json'
    if backup.exists(): raise ValueError('initialization_incomplete_check_private_backup')
    atomic_json(backup,content)
    content['identities'].append({'name':'anita-egress','credentials':[{'accessKey':s3key,'secretKey':s3secret}],
        'actions':['Read:anita-egress','Write:anita-egress','List:anita-egress','Admin:anita-egress']})
    atomic_json(s3config,content)
    values={'LIVEKIT_URL':'ws://127.0.0.1:7880','LIVEKIT_API_KEY':key,'LIVEKIT_API_SECRET':secret,
        'ANITA_ROOMS_ENABLED':'true','ANITA_ROOMS_CONTROL_SECRET':secrets.token_hex(32),
        'ANITA_ROOMS_CONTROL_PORT':'3005','ANITA_ROOMS_CONTROL_URL':'http://127.0.0.1:3005',
        'ANITA_ROOMS_SPOOL_BYTES':'2147483648',
        'ANITA_WEB_PASSWORD':secrets.token_urlsafe(24),'ANITA_WEB_SESSION_SECRET':secrets.token_hex(32),
        'ANITA_ROOMS_S3_KEY':s3key,'ANITA_ROOMS_S3_SECRET':s3secret,
        'ANITA_ROOMS_S3_ENDPOINT':'http://localhost:9090','ANITA_ROOMS_S3_INTERNAL_ENDPOINT':'http://seaweed:8333'}
    fd=os.open(env,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as file:
        for k,v in values.items(): file.write(k+'='+v+'\n')
        file.flush();os.fsync(file.fileno())
    config={'port':7880,'bind_addresses':['0.0.0.0'],'rtc':{'tcp_port':7881,'udp_port':7882,
        'use_external_ip':False,'node_ip':'127.0.0.1','advertise_internal_ip':True,'enable_loopback_candidate':True},
        'redis':{'address':'redis:6379'},'keys':{key:secret},'room':{'auto_create':False,'empty_timeout':60},
        'logging':{'level':'error'}}
    # JSON is a valid YAML subset; all private secrets stay outside compose/repository.
    atomic_json(directory/'server.yaml',config)
    atomic_json(directory/'egress.yaml',{'api_key':key,'api_secret':secret,'ws_url':'ws://server:7880',
        'insecure':True,'redis':{'address':'anita-transport-redis:6379'},'health_port':9091,
        'backup':{'prefix':'/backup'},'logging':{'level':'error'},
        'session_limits':{'file_output_max_duration':'1800s'}})
    sync_directory(directory)
    return True


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--initialize-bucket',action='store_true')
    parser.add_argument('--prepare-web',action='store_true');args=parser.parse_args()
    created=initialize()
    if args.initialize_bucket:
        from anita.integrations.s3_archive import client,ensure_bucket
        env=dotenv_values(ROOT/'.env.rooms.local')
        ensure_bucket(client(env['ANITA_ROOMS_S3_ENDPOINT'],env['ANITA_ROOMS_S3_KEY'],env['ANITA_ROOMS_S3_SECRET']),'anita-egress')
    if args.prepare_web:
        env=dotenv_values(ROOT/'.env.rooms.local')
        path=ROOT/'web/.env.local'
        if not path.exists():
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'w') as file:
                for key in ('ANITA_WEB_PASSWORD','ANITA_WEB_SESSION_SECRET','ANITA_ROOMS_CONTROL_SECRET'):
                    file.write(key+'='+env[key]+'\n')
                file.write('ANITA_ROOMS_CONTROL_URL=http://127.0.0.1:3005\nANITA_WEB_ORIGIN=http://localhost:3004,http://127.0.0.1:3004\n')
                file.flush();os.fsync(file.fileno())
        elif path.is_symlink() or path.stat().st_mode&0o077:raise ValueError('web_credentials_not_private')
    print('Credenciales/config local creadas.' if created else 'Credenciales existentes conservadas.')

if __name__=='__main__': main()
