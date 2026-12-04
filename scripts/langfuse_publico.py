"""Scoped public Langfuse addon. Apply only on the reviewed canonical VPS.

No SSH, Twilio, account creation, service restart of telephony or Traefik.
"""
import argparse
import asyncio
import hashlib
import json
import os
from pathlib import Path
import secrets
import time
from dotenv import dotenv_values
from anita.recordings.store import atomic_json,private_directory,sync_directory
from scripts import telefonia_vps as vps

TEMPLATES=vps.ROOT/'deploy/langfuse-publico'
UI='https://langfuse.agenxai.co'
MEDIA='https://langfuse-media.agenxai.co'
HOSTS=('langfuse.agenxai.co','langfuse-media.agenxai.co')


def addon(directory):return Path(directory)/'langfuse-publico'


def validate(directory):
    root=addon(directory);inventory=json.loads(vps.private_file(root/'inventory.json').read_text())
    base=json.loads(vps.private_file(Path(directory)/'inventory.json').read_text())
    if inventory.get('instance')!=base['instance_id'] or inventory.get('hosts')!=list(HOSTS):raise ValueError('public_inventory_scope_invalid')
    for name in ('compose.yaml','nginx.conf'):
        target=root/name
        if target.is_symlink() or not target.is_file():raise ValueError('public_overlay_drift')
        if name!='nginx.conf':vps.private_file(target)
        elif target.stat().st_mode&0o022:raise ValueError('public_config_writable')
        actual=hashlib.sha256(target.read_bytes()).hexdigest()
        expected=hashlib.sha256((TEMPLATES/name).read_bytes()).hexdigest()
        if actual!=expected or inventory['hashes'].get(name)!=actual:raise ValueError('public_overlay_drift')
    return inventory


def overlay(directory):
    base=json.loads(vps.private_file(Path(directory)/'inventory.json').read_text())
    marker=base.get('langfuse_publico')
    root=addon(directory)
    if not marker:
        # Rendered-but-disabled addon is allowed, but cannot silently be enabled.
        if (root/'inventory.json').exists() and validate(directory).get('enabled'):raise ValueError('public_overlay_marker_missing')
        return []
    value=validate(directory)
    if marker!=value['namespace'] or not value.get('enabled'):raise ValueError('public_overlay_state_drift')
    return ['-f',root/'compose.yaml']


def render(directory):
    base=vps.validate(directory);root=addon(directory)
    if root.exists():validate(directory);return False
    root=private_directory(root)
    hashes={}
    for name in ('compose.yaml','nginx.conf'):
        data=(TEMPLATES/name).read_bytes();target=root/name;target.write_bytes(data);target.chmod(0o644 if name=='nginx.conf' else 0o600)
        hashes[name]=hashlib.sha256(data).hexdigest()
    atomic_json(root/'inventory.json',dict(instance=base['instance_id'],namespace=secrets.token_hex(16),hosts=list(HOSTS),hashes=hashes,enabled=False))
    return True


def set_enabled(directory,enabled):
    root=addon(directory);value=validate(directory)
    base=json.loads(vps.private_file(Path(directory)/'inventory.json').read_text())
    # Every intermediate combination fails closed, including after power loss.
    value['enabled']=enabled;atomic_json(root/'inventory.json',value)
    if enabled:base['langfuse_publico']=value['namespace']
    else:base.pop('langfuse_publico',None)
    atomic_json(Path(directory)/'inventory.json',base)


def runtime(directory,public):
    target=Path(directory)/'runtime.env';values=dotenv_values(vps.private_file(target))
    before=addon(directory)/'runtime-before.env'
    original=dotenv_values(vps.private_file(before)) if before.exists() else {}
    for key,new in [('ANITA_ROOMS_MEDIA_ORIGIN',MEDIA),('ANITA_ROOMS_PUBLIC_MEDIA_ENABLED','true')]:
        if public:values[key]=new
        elif before.exists():
            if key in original:values[key]=original[key]
            else:values.pop(key,None)
        elif key=='ANITA_ROOMS_MEDIA_ORIGIN':values[key]='http://localhost:19090'
        else:values.pop(key,None)
    temporary=target.with_name('.runtime-'+secrets.token_hex(8));vps.write_env(temporary,values)
    stat=target.stat();os.chown(temporary,stat.st_uid,stat.st_gid);os.replace(temporary,target);sync_directory(target.parent)


async def idle(directory):
    from anita.rooms.repository import Control
    from livekit import api
    values=dotenv_values(Path(directory)/'runtime.env');control=Control(values['HISTORY_DATABASE_URL'])
    try:
        await control.open()
        async with control.pool.connection() as conn:
            row=await (await conn.execute("SELECT EXISTS(SELECT 1 FROM anita_rooms.web_calls WHERE state IN ('preparing','active','closing')) OR EXISTS(SELECT 1 FROM anita_rooms.recording_jobs WHERE delivery NOT IN ('verified','cancelled','failed','missing_trace')) AS busy")).fetchone()
        if row['busy']:return False
        async with api.LiveKitAPI(values['LIVEKIT_URL'],values['LIVEKIT_API_KEY'],values['LIVEKIT_API_SECRET']) as client:
            if (await client.room.list_rooms(api.ListRoomsRequest())).rooms:return False
        # Also covers joins/streams in the older runtime, before any DB row or
        # room exists. Do not assume copying new code instruments running PIDs.
        sockets=vps.command(['ss','-Htn','state','established','(','sport','=',':3006','or','dport','=',':3006',')'],capture=True)
        return not sockets.strip()
    finally:await control.close()


def wait_idle(directory,timeout=2100):
    deadline=time.monotonic()+timeout;stable=None
    while time.monotonic()<deadline:
        if asyncio.run(idle(directory)):
            if stable is None:stable=time.monotonic()
            if time.monotonic()-stable>=20:return
        else:stable=None
        time.sleep(.5)
    raise TimeoutError('public_idle_pending')


def reload(directory):
    vps.compose(directory,'up','-d','--no-deps','--wait','langfuse-web','langfuse-worker',timeout=240)
    vps.command(['systemctl','restart','anita-publisher.service'],timeout=90)
    private_ready(directory)


def private_probe(directory):
    from http.client import HTTPConnection
    values=dotenv_values(vps.private_file(Path(directory)/'runtime.env'))
    control_port=int(values.get('ANITA_ROOMS_CONTROL_PORT','3005'))
    proxy_port=int(values.get('ANITA_SIP_PROXY_PORT','3006'))
    if not all(1<=port<=65535 for port in (control_port,proxy_port)):raise ValueError('public_readiness_port_invalid')
    probes=[(control_port,'/calls/00000000-0000-0000-0000-000000000000',
             {'X-Anita-Control':values['ANITA_ROOMS_CONTROL_SECRET'],'X-Anita-Owner':'readiness'+('0'*32)},404),
            (proxy_port,'/rtc/validate',{},401)]
    for port,path,headers,expected in probes:
        connection=HTTPConnection('127.0.0.1',port,timeout=1)
        try:
            connection.request('GET',path,headers=headers)
            response=connection.getresponse()
            status=response.status;response.close()
        finally:connection.close()
        if status!=expected:raise RuntimeError('public_private_readiness_pending')


def private_ready(directory,timeout=30):
    deadline=time.monotonic()+timeout
    while True:
        try:
            vps.command(['systemctl','is-active','--quiet','anita-publisher.service'],timeout=3)
            private_probe(directory)
            vps.command(['systemctl','is-active','--quiet','anita-publisher.service'],timeout=3)
            return
        except (OSError,RuntimeError):
            if time.monotonic()>=deadline:raise RuntimeError('public_private_readiness_failed') from None
            time.sleep(.25)


def ready(directory):
    container=vps.compose(directory,'ps','-q','langfuse-public-gateway',capture=True)
    import re
    if not re.fullmatch('[a-f0-9]{12,64}',container or ''):raise ValueError('public_gateway_identity_invalid')
    deadline=time.monotonic()+30
    while True:
        try:
            vps.command(['docker','exec',container,'wget','-q','-O','/dev/null','--header=Host: langfuse.agenxai.co','http://127.0.0.1:8080/api/public/health'])
            return
        except RuntimeError:
            if time.monotonic()>=deadline:raise
            time.sleep(.5)


def apply(directory):
    vps.require_host(directory);vps.verify_resources(directory);value=validate(directory)
    vps.verify_units(directory,['anita-publisher.service'])
    # Rootless NGINX must traverse/read its config; this file contains no secret.
    root=addon(directory);root.chmod(0o755);(root/'nginx.conf').chmod(0o644)
    from anita.rooms.maintenance import maintenance
    with maintenance(vps.DATA/'sip-draining'):
        wait_idle(directory)
        # Validate actual merged Compose and real NGINX before changing URLs.
        args=['docker','compose','--project-name',vps.PROJECT,'--env-file',Path(directory)/'compose.env','-f',Path(directory)/'compose.yaml','-f',root/'compose.yaml']
        vps.command([*args,'config','--quiet'])
        vps.command([*args,'run','--rm','--no-deps','langfuse-public-gateway','-t'])
        if not (root/'runtime-before.env').exists():
            target=root/'runtime-before.env';target.write_bytes(vps.private_file(Path(directory)/'runtime.env').read_bytes());target.chmod(0o600)
        was_public=validate(directory)['enabled']
        try:
            set_enabled(directory,True)
            vps.compose(directory,'up','-d','--no-deps','langfuse-public-gateway',timeout=90)
            runtime(directory,True);reload(directory);ready(directory)
        except Exception:
            # Restore the previous coherent URL state before removing routing.
            set_enabled(directory,was_public);runtime(directory,was_public);reload(directory)
            if was_public:ready(directory)
            if not was_public:vps.command([*args,'rm','-s','-f','langfuse-public-gateway'],timeout=90)
            raise


def rollback(directory):
    vps.require_host(directory);vps.verify_resources(directory);validate(directory)
    vps.verify_units(directory,['anita-publisher.service'])
    from anita.rooms.maintenance import maintenance
    with maintenance(vps.DATA/'sip-draining'):
        wait_idle(directory)
        runtime(directory,False);set_enabled(directory,False);reload(directory)
        # Only this service is removed, after private URLs and publisher are ready.
        vps.command(['docker','compose','--project-name',vps.PROJECT,'--env-file',Path(directory)/'compose.env',
            '-f',Path(directory)/'compose.yaml','-f',addon(directory)/'compose.yaml','rm','-s','-f','langfuse-public-gateway'],timeout=90)


async def dns(client,directory,*,remove=False):
    """Only the two fixed names; retain intent before POST for crash recovery."""
    value=validate(directory);root=addon(directory);path=root/'dns.json'
    zone=client.values['CLOUDFLARE_ZONE_ID'];state=json.loads(vps.private_file(path).read_text()) if path.exists() else dict(zone=zone,namespace=value['namespace'],records={})
    if (state['zone'],state['namespace'])!=(zone,value['namespace']):raise ValueError('public_dns_scope_mismatch')
    ip=json.loads(vps.private_file(Path(directory)/'inventory.json').read_text())['public_ip']
    marker='anita-langfuse-public:'+value['namespace']
    # Check BOTH names for foreign records before making any change.
    existing={}
    for host in HOSTS:
        rows=await client.request('cloudflare','GET','/dns_records',query={'name':host})
        if len(rows)>1:raise ValueError('public_dns_collision')
        if rows and (rows[0].get('comment')!=marker or rows[0].get('type')!='A' or rows[0].get('content')!=ip or rows[0].get('proxied') is not False):raise ValueError('public_dns_collision_or_drift')
        if rows and state['records'].get(host,{}).get('id') not in (None,rows[0]['id']):raise ValueError('public_dns_identity_drift')
        existing[host]=rows
    atomic_json(path,state)
    for host,rows in existing.items():
        if remove:
            if rows:
                await client.request('cloudflare','DELETE','/dns_records/'+rows[0]['id'])
            state['records'].pop(host,None)
        elif not rows:
            state['records'][host]={'intent':True};atomic_json(path,state)
            record=await client.request('cloudflare','POST','/dns_records',body=dict(type='A',name=host,content=ip,ttl=120,proxied=False,comment=marker))
            state['records'][host]={'id':record['id']}
        else:state['records'][host]={'id':rows[0]['id']}
        atomic_json(path,state)


def main():
    os.umask(0o077);parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['plan','render','validate','apply','rollback','dns-apply','dns-rollback'])
    parser.add_argument('--directory',type=Path,default=vps.CONFIG);parser.add_argument('--provider-env',type=Path)
    args=parser.parse_args();directory=args.directory.absolute()
    try:
        if args.action=='plan':print(json.dumps(dict(hosts=HOSTS,mutations=False,apply='VPS only, owned maintenance gate, idle')));return
        if args.action=='render':render(directory)
        elif args.action=='validate':vps.validate(directory);validate(directory)
        elif args.action=='apply':apply(directory)
        elif args.action=='rollback':rollback(directory)
        else:
            if not args.provider_env:raise ValueError('public_provider_env_required')
            from scripts.telefonia_proveedor import Providers
            async def operation():
                async with Providers(dotenv_values(vps.private_file(args.provider_env))) as client:
                    await dns(client,directory,remove=args.action=='dns-rollback')
            asyncio.run(operation())
        print(json.dumps(dict(status='ok',action=args.action)))
    except Exception as error:
        import re
        code=str(error) if re.fullmatch('[a-z_]{1,100}',str(error)) else 'public_operation_failed'
        parser.exit(1,code+'\n')

if __name__=='__main__':main()
