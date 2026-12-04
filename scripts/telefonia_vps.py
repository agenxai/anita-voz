"""Render/validate an isolated Linux pilot; never connects to SSH/provider APIs.

apply runs ON the VPS after review. It does not touch Traefik, DNS, the number,
firewall rules or unrelated Compose projects. Generated secrets stay private.
"""
import argparse
import asyncio
from datetime import datetime,timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import platform
import re
import secrets
import shutil
import socket
import subprocess
import time
from dotenv import dotenv_values
import yaml
from anita.recordings.store import private_directory,atomic_json,sync_directory

ROOT=Path(__file__).resolve().parents[1]
TEMPLATES=ROOT/'deploy/telefonia'
PROJECT='anita-telefonia'
CONFIG=Path('/etc/anita-voz')
DATA=Path('/var/lib/anita-voz')
CODE=Path('/opt/anita-voz')
REQUIRED_FLAGS=('firewall_host_verified','firewall_provider_verified','unauthorized_source_rejected',
 'unencrypted_media_rejected','tls_hostname_verified','egress_backup_roundtrip_verified',
 's3_roundtrip_verified','public_endpoint_smoke_verified')


def private_file(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_mode&0o077:raise ValueError('private_file_required')
    return path


def write_env(path,values):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as file:
        for key,value in values.items():
            if not re.fullmatch(r'[A-Z][A-Z0-9_]*',key) or any(c in str(value) for c in '\n\r\x00'):raise ValueError('env_value_invalid')
            # Quoting protects systemd, dotenv and Compose from whitespace/$ expansion.
            file.write(key+"='"+str(value).replace("'","\\'")+"'\n")
        file.flush();os.fsync(file.fileno())


def render(output,*,host='sip.agenxai.co',public_ip='31.97.14.13',uid=1001,gid=1001):
    if not re.fullmatch(r'(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}',host):raise ValueError('sip_hostname_invalid')
    if not ipaddress.ip_address(public_ip).is_global:raise ValueError('sip_public_ipv4_required')
    if ipaddress.ip_address(public_ip).version!=4:raise ValueError('sip_ipv6_unverified')
    if not 1<=uid<=65534 or not 1<=gid<=65534:raise ValueError('service_uid_invalid')
    output=private_directory(output)
    inventory=output/'inventory.json'
    if inventory.exists():
        value=json.loads(private_file(inventory).read_text())
        if (value['project'],value['host'],value['public_ip'],value['uid'],value['gid'])!=(PROJECT,host,public_ip,uid,gid):raise ValueError('telephony_render_drift')
        validate(output);return False
    # Refuse a partially populated target: do not overwrite unknown secrets/config.
    if any(output.iterdir()):raise ValueError('telephony_target_not_empty')
    instance=secrets.token_hex(16)
    key='telephony'+secrets.token_hex(8);secret=secrets.token_hex(32)
    password=lambda:secrets.token_hex(32)
    env={k:password() for k in ('LF_POSTGRES_PASSWORD','LF_SALT','LF_ENCRYPTION_KEY','LF_CLICKHOUSE_PASSWORD',
        'LF_REDIS_PASSWORD','LF_S3_SECRET','LF_NEXTAUTH_SECRET','LF_USER_PASSWORD','LANGFUSE_SECRET_KEY',
        'HISTORY_POSTGRES_PASSWORD','TRANSPORT_REDIS_PASSWORD')}
    env.update(TELEPHONY_INSTANCE_ID=instance,TELEPHONY_CONFIG_DIR=str(CONFIG),TELEPHONY_DATA_DIR=str(DATA),ANITA_UID=str(uid),ANITA_GID=str(gid),
        LANGFUSE_PUBLIC_KEY='pk-lf-'+secrets.token_hex(16),LF_USER_EMAIL='operator@localhost.invalid',
        LF_SEAWEED_ACCESS_KEY='langfuse',LF_SEAWEED_SECRET_KEY=env['LF_S3_SECRET'])
    write_env(output/'compose.env',env)
    runtime={'LIVEKIT_URL':'ws://127.0.0.1:7880','LIVEKIT_API_KEY':key,'LIVEKIT_API_SECRET':secret,
        'ANITA_ROOMS_ENABLED':'true','ANITA_SIP_ENABLED':'false','ANITA_SIP_TRUNK_IDS':'','ANITA_SIP_RULE_IDS':'',
        'ANITA_SIP_DRAIN_FILE':str(DATA/'sip-draining'),'ANITA_SIP_PROXY_ENABLED':'true','ANITA_SIP_PROXY_PORT':'3006',
        'ANITA_ROOMS_CONTROL_SECRET':password(),'ANITA_ROOMS_CONTROL_PORT':'3005',
        'ANITA_ROOMS_DIRECTORY':str(DATA/'transport'),'ANITA_ROOMS_SPOOL_BYTES':'8589934592',
        'ANITA_ROOMS_S3_KEY':'egress-'+secrets.token_hex(8),'ANITA_ROOMS_S3_SECRET':password(),
        'ANITA_ROOMS_S3_ENDPOINT':'http://localhost:19090','ANITA_ROOMS_S3_INTERNAL_ENDPOINT':'http://127.0.0.1:19090',
        'ANITA_ROOMS_MEDIA_ORIGIN':'http://localhost:19090',
        'HISTORY_DATABASE_URL':'postgresql://anita:'+env['HISTORY_POSTGRES_PASSWORD']+'@127.0.0.1:55433/anita_history',
        'HISTORY_DIRECTORY':str(DATA/'history'),'ANITA_RECORDING_DIRECTORY':str(DATA/'recordings'),
        'ANITA_RECORDING_SPOOL_BYTES':'8589934592','ANITA_OBSERVABILITY_ENABLED':'true',
        'LANGFUSE_BASE_URL':'http://127.0.0.1:13000','LANGFUSE_PROJECT_ID':'anita-telefonia',
        'LANGFUSE_PUBLIC_KEY':env['LANGFUSE_PUBLIC_KEY'],'LANGFUSE_SECRET_KEY':env['LANGFUSE_SECRET_KEY']}
    write_env(output/'runtime.env',runtime)
    redis={'address':'127.0.0.1:16379','password':env['TRANSPORT_REDIS_PASSWORD']}
    atomic_json(output/'server.yaml',{'port':7880,'bind_addresses':['127.0.0.1'],
        'rtc':{'tcp_port':7881,'udp_port':7882,'use_external_ip':False,'node_ip':'127.0.0.1',
            'advertise_internal_ip':True,'enable_loopback_candidate':True},'redis':redis,'keys':{key:secret},
        'room':{'auto_create':False,'empty_timeout':60},'logging':{'level':'error'},
        'webhook':{'api_key':key,'urls':['http://127.0.0.1:3005/api/livekit/events']}})
    atomic_json(output/'egress.yaml',{'api_key':key,'api_secret':secret,'ws_url':runtime['LIVEKIT_URL'],
        'insecure':True,'redis':redis,'health_port':0,'backup':{'prefix':'/backup'},
        'logging':{'level':'error'},'session_limits':{'file_output_max_duration':'1800s'}})
    atomic_json(output/'sip.yaml',{'api_key':key,'api_secret':secret,'ws_url':'ws://127.0.0.1:3006','redis':redis,
        'listen_ip':'0.0.0.0','nat_1_to_1_ip':public_ip,'media_nat_1_to_1_ip':public_ip,
        'use_external_ip':False,'rtp_port':'10000-10199','sip_hostname':host,'sip_port':5060,
        'hide_inbound_port':True,'logging':{'level':'error'},
        'tls':{'port':5061,'min_version':'tls1.2','certs':[{'cert_file':'/etc/anita-tls/current/fullchain.pem',
            'key_file':'/etc/anita-tls/current/privkey.pem'}]}})
    atomic_json(output/'s3.json',{'identities':[
        {'name':'langfuse','credentials':[{'accessKey':'langfuse','secretKey':env['LF_S3_SECRET']}],
         'actions':['Admin:langfuse','Read:langfuse','Write:langfuse','List:langfuse']},
        {'name':'anita-egress','credentials':[{'accessKey':runtime['ANITA_ROOMS_S3_KEY'],'secretKey':runtime['ANITA_ROOMS_S3_SECRET']}],
         'actions':['Admin:anita-egress','Read:anita-egress','Write:anita-egress','List:anita-egress']}]})
    shutil.copyfile(TEMPLATES/'compose.yaml',output/'compose.yaml');os.chmod(output/'compose.yaml',0o600)
    atomic_json(output/'prerequisites.json',json.loads((TEMPLATES/'prerequisites.example.json').read_text()))
    atomic_json(inventory,{'project':PROJECT,'host':host,'public_ip':public_ip,'uid':uid,'gid':gid,
        'instance_id':instance,'schema_version':1,'template_sha256':hashlib.sha256((TEMPLATES/'compose.yaml').read_bytes()).hexdigest(),
        'created_at':datetime.now(timezone.utc).isoformat(),'installed':False,'public_activated':False})
    sync_directory(output);validate(output);return True


def validate(directory):
    directory=Path(directory);inventory=json.loads(private_file(directory/'inventory.json').read_text())
    if inventory['project']!=PROJECT or inventory.get('schema_version')!=1:raise ValueError('telephony_inventory_invalid')
    expected=hashlib.sha256((TEMPLATES/'compose.yaml').read_bytes()).hexdigest()
    if inventory.get('template_sha256')!=expected or hashlib.sha256((directory/'compose.yaml').read_bytes()).hexdigest()!=expected:
        raise ValueError('telephony_bundle_version_or_drift')
    compose=yaml.safe_load(private_file(directory/'compose.yaml').read_text());services=compose['services']
    if compose['name']!=PROJECT or 'minio' in services or any(n.get('external') for n in compose.get('networks',{}).values()):raise ValueError('telephony_isolation_invalid')
    for name,service in services.items():
        if not re.search(r'@sha256:[a-f0-9]{64}$',service['image']):raise ValueError('telephony_image_not_pinned')
        if any(not port.startswith('127.0.0.1:') for port in service.get('ports',[])):raise ValueError('telephony_public_port')
        if service.get('network_mode')=='host' and name not in ('server','sip','egress'):raise ValueError('telephony_host_network_invalid')
    env=dotenv_values(private_file(directory/'compose.env'))
    if env.get('TELEPHONY_INSTANCE_ID')!=inventory.get('instance_id') or env.get('TELEPHONY_CONFIG_DIR')!=str(CONFIG) or env.get('TELEPHONY_DATA_DIR')!=str(DATA):
        raise ValueError('telephony_instance_or_paths_drift')
    for name in ('runtime.env','compose.env','server.yaml','egress.yaml','sip.yaml','s3.json','prerequisites.json'):private_file(directory/name)
    server=json.loads((directory/'server.yaml').read_text())
    if server['bind_addresses']!=['127.0.0.1'] or server['rtc']['node_ip']!='127.0.0.1':raise ValueError('telephony_control_public')
    if inventory.get('langfuse_publico') or (directory/'langfuse-publico/inventory.json').exists():
        from scripts.langfuse_publico import overlay
        overlay(directory)
    return inventory


def command(args,*,timeout=30,capture=False):
    # No shell; raw responses/secrets never enter ordinary stdout.
    result=subprocess.run([str(x) for x in args],check=False,stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE if capture else subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=timeout)
    if result.returncode:raise RuntimeError('telephony_command_failed')
    if capture and len(result.stdout)>1024*1024:raise ValueError('telephony_command_output_limit')
    return result.stdout.decode().strip() if capture else None


def compose(directory,*args,timeout=60,capture=False):
    from scripts.langfuse_publico import overlay
    return command(['docker','compose','--project-name',PROJECT,'--env-file',directory/'compose.env',
        '-f',directory/'compose.yaml',*overlay(directory),*args],timeout=timeout,capture=capture)


def verify_resource_labels(labels,instance):
    if (not isinstance(labels,dict) or labels.get('com.docker.compose.project')!=PROJECT or
        labels.get('io.agenx.anita.telephony.instance')!=instance):
        raise ValueError('telephony_foreign_docker_resource')


def verify_resources(directory):
    inventory=validate(directory);instance=inventory.get('instance_id')
    if not re.fullmatch('[a-f0-9]{32}',instance or ''):raise ValueError('telephony_instance_missing')
    # Inspect both matching project labels and reserved physical names. Docker
    # Compose otherwise adopts existing named volumes even without its labels.
    kinds=(('container',['docker','ps','-a','--format','{{.Names}}'],['docker','ps','-a','--filter','label=com.docker.compose.project='+PROJECT,'--format','{{.Names}}']),
           ('volume',['docker','volume','ls','--format','{{.Name}}'],['docker','volume','ls','--filter','label=com.docker.compose.project='+PROJECT,'--format','{{.Name}}']),
           ('network',['docker','network','ls','--format','{{.Name}}'],['docker','network','ls','--filter','label=com.docker.compose.project='+PROJECT,'--format','{{.Name}}']))
    for kind,names_cmd,project_cmd in kinds:
        names={n for n in command(names_cmd,capture=True).splitlines() if n.startswith(PROJECT+'_') or n.startswith(PROJECT+'-')}
        names.update(command(project_cmd,capture=True).splitlines())
        for name in names:
            if not re.fullmatch('[A-Za-z0-9_.-]{1,255}',name):raise ValueError('telephony_docker_identity_invalid')
            prefix=['docker','inspect'] if kind=='container' else ['docker',kind,'inspect']
            field='{{json .Config.Labels}}' if kind=='container' else '{{json .Labels}}'
            verify_resource_labels(json.loads(command([*prefix,'--format',field,name],capture=True)),instance)


def verify_units(directory,names):
    inventory=validate(directory)
    for name in names:
        target=Path('/etc/systemd/system')/name
        expected=inventory.get('unit_hashes',{}).get(name)
        if not expected or target.is_symlink() or not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest()!=expected:
            raise ValueError('telephony_systemd_ownership_unproven')


def prerequisites(directory,*,endpoint=False):
    facts=json.loads(private_file(directory/'prerequisites.json').read_text())
    required=('firewall_host_verified','firewall_provider_verified') if endpoint else REQUIRED_FLAGS
    if not all(facts.get(k) is True for k in required):raise ValueError('telephony_external_checks_pending')
    if not facts.get('twilio_sources_reviewed_at'):raise ValueError('telephony_source_review_missing')
    for name in ('twilio_signaling_cidrs','twilio_media_cidrs'):
        if not facts.get(name):raise ValueError('telephony_source_acl_missing')
        for cidr in facts[name]:
            network=ipaddress.ip_network(cidr,strict=True)
            if network.version!=4 or network.prefixlen<8:raise ValueError('telephony_source_acl_too_broad')
    return facts


def render_firewall(directory):
    # Review source CIDRs from Twilio's current official IP page. Do not hardcode
    # stale lists or open a generic worldwide RTP range.
    facts=json.loads(private_file(directory/'prerequisites.json').read_text())
    networks=[]
    for name in ('twilio_signaling_cidrs','twilio_media_cidrs'):
        values=facts.get(name,[])
        if not values:raise ValueError('telephony_source_acl_missing')
        for value in values:
            network=ipaddress.ip_network(value,strict=True)
            if network.version!=4 or network.prefixlen<8:raise ValueError('telephony_source_acl_too_broad')
        networks.append(', '.join(values))
    return ("table inet anita_telefonia {\n chain input {\n  type filter hook input priority -10; policy accept;\n"
        "  iifname lo accept\n"
        "  tcp dport { 5060, 7880, 7881, 8081, 3005, 3006, 55433, 16379, 13000, 19090 } drop\n"
        "  udp dport { 5060, 7882 } drop\n"
        "  ip saddr { "+networks[0]+" } tcp dport 5061 accept\n"
        "  tcp dport 5061 drop\n"
        "  ip saddr { "+networks[1]+" } udp dport 10000-10199 accept\n"
        "  udp dport 10000-10199 drop\n }\n}\n")


def firewall_apply(directory):
    require_host(directory);inventory=validate(directory)
    target=directory/'firewall.nft'
    expected=render_firewall(directory)
    if not target.exists() or target.read_text()!=expected:raise ValueError('telephony_firewall_reviewed_file_required')
    # Preserve the preflight rules privately, but rollback deletes ONLY our table;
    # replaying an entire ruleset could undo concurrent SSH/Traefik/admin changes.
    before=directory/'firewall-before.json'
    if not before.exists():
        raw=command(['nft','-j','list','ruleset'],capture=True)
        rules=json.loads(raw)
        if any(x.get('table',{}).get('name')=='anita_telefonia' for x in rules.get('nftables',[])):
            raise ValueError('telephony_firewall_table_collision')
        atomic_json(before,rules)
    elif not inventory.get('firewall_owned'):raise ValueError('telephony_firewall_uncertain_inspect_before_retry')
    command(['nft','-c','-f',target])
    if inventory.get('firewall_owned'):
        # Atomic replacement scoped to our table; leaves unrelated rules intact.
        temp=directory/'firewall-update.nft'
        temp.write_text('delete table inet anita_telefonia\n'+expected);os.chmod(temp,0o600)
        command(['nft','-f',temp]);temp.unlink()
    else:command(['nft','-f',target])
    inventory['firewall_owned']=True;atomic_json(directory/'inventory.json',inventory)


async def configure_public_sip(directory,did):
    from livekit import api
    from livekit.protocol import sip,room,agent_dispatch
    from google.protobuf.duration_pb2 import Duration
    if not re.fullmatch(r'\+[1-9][0-9]{7,14}',did):raise ValueError('twilio_exact_did_required')
    inventory=validate(directory);facts=json.loads(private_file(directory/'prerequisites.json').read_text())
    render_firewall(directory)  # Validate nonempty, scoped CIDRs before trunk create.
    namespace=inventory.setdefault('sip_namespace',secrets.token_hex(16));atomic_json(directory/'inventory.json',inventory)
    name='anita-public-'+namespace;marker='anita-public-owner:'+namespace
    env=dotenv_values(directory/'runtime.env')
    from scripts.langfuse_users_vps import tracking
    user_tracking=tracking(inventory,env)
    async with api.LiveKitAPI(env['LIVEKIT_URL'],env['LIVEKIT_API_KEY'],env['LIVEKIT_API_SECRET']) as client:
        trunks=(await client.sip.list_inbound_trunk(sip.ListSIPInboundTrunkRequest())).items
        rules=(await client.sip.list_dispatch_rule(sip.ListSIPDispatchRuleRequest())).items
        owned=[t for t in trunks if t.name==name]
        if len(owned)>1 or any(t.metadata!=marker for t in owned):raise ValueError('telephony_public_trunk_ambiguous')
        if owned:
            trunk=owned[0]
            if inventory.get('sip_trunk_id') not in (None,trunk.sip_trunk_id):raise ValueError('telephony_public_trunk_identity_changed')
            if (list(trunk.numbers)!=[did] or list(trunk.allowed_addresses)!=facts['twilio_signaling_cidrs'] or
                trunk.auth_username or trunk.auth_password or trunk.media_encryption!=sip.SIP_MEDIA_ENCRYPT_REQUIRE):
                raise ValueError('telephony_public_trunk_drift')
        else:
            if inventory.get('sip_trunk_id'):raise ValueError('telephony_public_trunk_missing')
            trunk=await client.sip.create_inbound_trunk(sip.CreateSIPInboundTrunkRequest(trunk=sip.SIPInboundTrunkInfo(
                name=name,metadata=marker,numbers=[did],allowed_addresses=facts['twilio_signaling_cidrs'],
                media_encryption=sip.SIP_MEDIA_ENCRYPT_REQUIRE,max_call_duration=Duration(seconds=1800))))
        inventory['sip_trunk_id']=trunk.sip_trunk_id;atomic_json(directory/'inventory.json',inventory)
        owned=[r for r in rules if r.name==name]
        if len(owned)>1 or any(r.metadata!=marker for r in owned):raise ValueError('telephony_public_rule_ambiguous')
        if owned:
            rule=owned[0]
            if inventory.get('sip_rule_id') not in (None,rule.sip_dispatch_rule_id):raise ValueError('telephony_public_rule_identity_changed')
            if (list(rule.trunk_ids)!=[trunk.sip_trunk_id] or rule.hide_phone_number != (not user_tracking) or
                rule.media_encryption!=sip.SIP_MEDIA_ENCRYPT_REQUIRE or
                rule.rule.dispatch_rule_individual.room_prefix!='anita-sip-' or len(rule.room_config.agents)!=1 or
                rule.room_config.agents[0].agent_name!='anita-voz'):raise ValueError('telephony_public_rule_drift')
        else:
            if inventory.get('sip_rule_id'):raise ValueError('telephony_public_rule_missing')
            rule=await client.sip.create_dispatch_rule(sip.CreateSIPDispatchRuleRequest(dispatch_rule=sip.SIPDispatchRuleInfo(
                name=name,metadata=marker,trunk_ids=[trunk.sip_trunk_id],hide_phone_number=not user_tracking,
                media_encryption=sip.SIP_MEDIA_ENCRYPT_REQUIRE,
                rule=sip.SIPDispatchRule(dispatch_rule_individual=sip.SIPDispatchRuleIndividual(room_prefix='anita-sip-')),
                room_config=room.RoomConfiguration(agents=[agent_dispatch.RoomAgentDispatch(agent_name='anita-voz')]))))
        inventory['sip_rule_id']=rule.sip_dispatch_rule_id;atomic_json(directory/'inventory.json',inventory)
    env.update(ANITA_SIP_ENABLED='true',ANITA_SIP_TRUNK_IDS=inventory['sip_trunk_id'],ANITA_SIP_RULE_IDS=inventory['sip_rule_id'])
    temporary=directory/('.runtime-'+secrets.token_hex(8)+'.env');write_env(temporary,env)
    stat=(directory/'runtime.env').stat();os.chown(temporary,stat.st_uid,stat.st_gid)
    os.replace(temporary,directory/'runtime.env');sync_directory(directory)
    # Operator performs a drained agent reload before associating the DID. Never
    # restart the agent while it owns a call merely because this file changed.


def require_host(directory):
    if platform.system()!='Linux' or platform.machine() not in ('x86_64','amd64') or os.geteuid()!=0:
        raise ValueError('telephony_apply_requires_vps_root_amd64')
    if directory.resolve()!=CONFIG:raise ValueError('telephony_apply_requires_canonical_directory')
    if ROOT.resolve()!=CODE:raise ValueError('telephony_code_location_invalid')
    validate(directory)


def apply(directory,*,activate=False):
    require_host(directory);inventory=validate(directory);verify_resources(directory)
    if activate:prerequisites(directory,endpoint=True)
    # The user/account is provisioned explicitly before apply; never silently adopt
    # a system UID, alter existing users, install global software or join networks.
    import pwd,grp
    user=pwd.getpwnam('anita-voz');group=grp.getgrnam('anita-voz')
    if (user.pw_uid,group.gr_gid)!=(inventory['uid'],inventory['gid']):raise ValueError('telephony_uid_mismatch')
    if not (CODE/'.venv/bin/python').is_file():raise ValueError('telephony_uv_sync_required')
    private_file(directory/'application.env')
    application=dotenv_values(directory/'application.env')
    from anita.voice import APPLICATION_KEYS
    if set(application)-APPLICATION_KEYS or not application.get('OPENAI_API_KEY'):
        raise ValueError('telephony_selective_application_keys_required')
    # systemd reads both files. No old Mac .env is copied or consulted.
    for path in (DATA,DATA/'transport',DATA/'transport/backup',DATA/'history',DATA/'recordings'):
        private_directory(path);os.chown(path,user.pw_uid,group.gr_gid)
    for name in ('runtime.env','application.env','egress.yaml'):
        os.chown(directory/name,user.pw_uid,group.gr_gid)
    # Pinned SeaweedFS4.56 entrypoint drops to container UID/GID1000:1000.
    # Keep S3 credentials0600; this numeric ownership is not a VPS user change.
    os.chown(directory/'s3.json',1000,1000)
    # Config root stays traversable only by root/service user, never public.
    os.chown(directory,user.pw_uid,group.gr_gid)
    compose(directory,'up','-d','--wait','transport-redis','history','postgres','redis','clickhouse','seaweed',timeout=180)
    from anita.integrations.s3_archive import client,ensure_bucket
    runtime=dotenv_values(directory/'runtime.env');infra=dotenv_values(directory/'compose.env')
    ensure_bucket(client('http://127.0.0.1:19090','langfuse',infra['LF_S3_SECRET']),'langfuse')
    ensure_bucket(client(runtime['ANITA_ROOMS_S3_ENDPOINT'],runtime['ANITA_ROOMS_S3_KEY'],runtime['ANITA_ROOMS_S3_SECRET']),'anita-egress')
    compose(directory,'up','-d','langfuse-web','langfuse-worker','server','egress',timeout=180)
    units=('anita-agent.service','anita-publisher.service','anita-cert-renew.service','anita-cert-renew.timer','anita-firewall.service','anita-sip.service')
    owned=inventory.setdefault('unit_hashes',{})
    for name in units:
        target=Path('/etc/systemd/system')/name
        if target.is_symlink() or (target.exists() and hashlib.sha256(target.read_bytes()).hexdigest()!=owned.get(name)):
            raise ValueError('telephony_systemd_collision_or_drift')
    for name in units:
        target=Path('/etc/systemd/system')/name
        owned[name]=hashlib.sha256((TEMPLATES/name).read_bytes()).hexdigest()
        atomic_json(directory/'inventory.json',inventory)  # owned intent survives partial installation
        shutil.copyfile(TEMPLATES/name,target)
    command(['systemctl','daemon-reload'])
    # Initial installation starts private workers. Reapply never restarts a live
    # agent/public SIP implicitly; systemctl start is idempotent.
    command(['systemctl','enable','--now','anita-publisher.service','anita-agent.service'])
    inventory['installed']=True;atomic_json(directory/'inventory.json',inventory)
    if activate:
        runtime=dotenv_values(directory/'runtime.env')
        if runtime.get('ANITA_SIP_ENABLED')!='true' or not runtime.get('ANITA_SIP_TRUNK_IDS') or not runtime.get('ANITA_SIP_RULE_IDS'):
            raise ValueError('telephony_sip_admission_not_configured')
        check_certificate(directory/'tls/current',inventory['host'])
        command(['systemctl','enable','--now','anita-firewall.service','anita-sip.service'],timeout=120)
        inventory['public_activated']=True;atomic_json(directory/'inventory.json',inventory)


def check_certificate(directory,host):
    cert=private_file(directory/'fullchain.pem');key=private_file(directory/'privkey.pem')
    command(['openssl','x509','-in',cert,'-noout','-checkhost',host])
    command(['openssl','x509','-in',cert,'-noout','-checkend','86400'])
    public=command(['openssl','x509','-in',cert,'-pubkey','-noout'],capture=True)
    private=command(['openssl','pkey','-in',key,'-pubout'],capture=True)
    if public!=private:raise ValueError('telephony_tls_key_mismatch')
    # A self-signed/OriginCA certificate must fail OS public trust verification.
    command(['openssl','verify','-untrusted',cert,cert])


def sip_drain(directory):
    require_host(directory);verify_resources(directory)
    gate=DATA/'sip-draining';created=None
    try:
        descriptor=os.open(gate,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError:pass
    else:
        created=os.fstat(descriptor);os.close(descriptor)
    def completed():
        if created is not None:
            try:current=gate.lstat()
            except FileNotFoundError:return
            if (current.st_dev,current.st_ino)==(created.st_dev,created.st_ino):gate.unlink()
    container=compose(directory,'--profile','public-sip','ps','-q','sip',capture=True)
    if not container:completed();return
    if not re.fullmatch(r'[a-f0-9]{12,64}',container):raise ValueError('telephony_sip_container_invalid')
    command(['docker','kill','--signal','SIGTERM',container])
    deadline=time.monotonic()+2100
    while time.monotonic()<deadline:
        if command(['docker','inspect','--format','{{.State.Running}}',container],capture=True)=='false':completed();return
        time.sleep(1)
    raise TimeoutError('telephony_drain_pending_no_force_kill')


def sip_serve(directory):
    import signal
    require_host(directory);verify_resources(directory);prerequisites(directory,endpoint=True)
    stopping=False
    def stop(*_):
        nonlocal stopping
        stopping=True
    for sig in (signal.SIGTERM,signal.SIGINT):signal.signal(sig,stop)
    compose(directory,'--profile','public-sip','up','-d','--no-deps','sip',timeout=90)
    while not stopping:
        container=compose(directory,'--profile','public-sip','ps','-q','sip',capture=True)
        if not container:
            if (DATA/'sip-draining').exists():return
            raise RuntimeError('telephony_sip_process_exited')
        if command(['docker','inspect','--format','{{.State.Running}}',container],capture=True)!='true':
            if (DATA/'sip-draining').exists():return
            raise RuntimeError('telephony_sip_process_exited')
        time.sleep(1)


def drain_restart(directory,staged):
    from anita.rooms.maintenance import maintenance
    with maintenance(DATA/'sip-draining'):
        return _drain_restart(directory,staged)


def _drain_restart(directory,staged):
    require_host(directory);inventory=validate(directory)
    lineage=directory/'acme/live'/inventory['host']
    if staged.absolute()==lineage:
        target=private_directory(directory/'tls/staged')
        for name in ('fullchain.pem','privkey.pem'):
            source=(staged/name).resolve()
            if not source.is_relative_to((directory/'acme/archive').resolve()):raise ValueError('telephony_acme_path_invalid')
            fd=os.open(target/name,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'wb') as file:file.write(source.read_bytes())
        staged=target
    check_certificate(staged,inventory['host'])
    gate=DATA/'sip-draining'
    # Dedicated systemd ExecStop sends SIGTERM, waits without Docker's kill timer.
    # On drain failure leave old loaded cert + gate untouched, with no forced kill.
    verify_units(directory,['anita-sip.service'])
    command(['systemctl','stop','anita-sip.service'],timeout=2160)
    container=compose(directory,'--profile','public-sip','ps','-q','sip',capture=True)
    if container and command(['docker','inspect','--format','{{.State.Running}}',container],capture=True)=='true':
        raise RuntimeError('telephony_drain_pending_no_force_kill')
    tls=private_directory(directory/'tls');current=tls/'current';previous=tls/'previous'
    if previous.exists():
        # Preserve the last known pair even after a failed prior rotation. Never
        # overwrite the only rollback copy on a subsequent retry.
        previous.rename(tls/('previous-'+secrets.token_hex(12)))
    if current.exists():current.rename(previous)
    shutil.copytree(staged,current);os.chmod(current,0o700)
    try:
        command(['systemctl','start','anita-sip.service'])
        context=__import__('ssl').create_default_context();deadline=time.monotonic()+15
        while True:
            try:
                with socket.create_connection(('127.0.0.1',5061),timeout=3) as connection:
                    with context.wrap_socket(connection,server_hostname=inventory['host']):pass
                break
            except (OSError,__import__('ssl').SSLError):
                if time.monotonic()>=deadline:raise
                time.sleep(.25)
    except Exception:
        # Keep current/previous intact for an explicit drained retry. The new
        # process may still be running: replacing files would not roll it back.
        raise RuntimeError('telephony_restart_failed_manual_drained_rollback_required') from None



def renew(directory):
    require_host(directory)
    binary=CODE/'.acme-venv/bin/certbot'
    if not binary.is_file():raise ValueError('telephony_certbot_environment_missing')
    command([binary,'renew','--no-random-sleep-on-renew','--config-dir',directory/'acme','--work-dir',DATA/'acme-work',
        '--logs-dir',DATA/'acme-logs','--deploy-hook',str(CODE/'deploy/telefonia/cert-deploy-hook')],timeout=2250)


def rollback(directory):
    require_host(directory)
    # Public routing rollback belongs to the provider snapshot helper and occurs
    # first. Local rollback refuses any active call and never deletes volumes.
    from anita.rooms.repository import Control
    async def active():
        env=dotenv_values(directory/'runtime.env');control=Control(env['HISTORY_DATABASE_URL'])
        try:
            await control.open()
            async with control.pool.connection() as conn:
                return await (await conn.execute("SELECT 1 FROM anita_rooms.web_calls WHERE state IN ('preparing','active','closing') LIMIT 1")).fetchone()
        finally:await control.close()
    verify_units(directory,['anita-sip.service','anita-agent.service','anita-publisher.service'])
    (DATA/'sip-draining').touch(mode=0o600,exist_ok=True)
    if asyncio.run(active()):raise ValueError('telephony_active_calls_rollback_refused')
    # SIGTERM + generous grace; no down -v, no removal of databases/backups.
    command(['systemctl','stop','anita-sip.service'],timeout=2160)
    if asyncio.run(active()):raise ValueError('telephony_active_calls_rollback_refused')
    command(['systemctl','stop','anita-agent.service','anita-publisher.service'],timeout=2200)


def main():
    os.umask(0o077);parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['plan','render','validate','apply','status','renew','cert-deploy','rollback','firewall-render','firewall-apply','sip-bootstrap','sip-drain','sip-serve'])
    parser.add_argument('--directory',type=Path,default=ROOT/'telefonia-infra');parser.add_argument('--host',default='sip.agenxai.co')
    parser.add_argument('--ip',default='31.97.14.13');parser.add_argument('--uid',type=int,default=1001);parser.add_argument('--gid',type=int,default=1001)
    parser.add_argument('--did');parser.add_argument('--activate',action='store_true');parser.add_argument('--staged',type=Path);args=parser.parse_args()
    directory=(CONFIG if args.action=='renew' and args.directory==ROOT/'telefonia-infra' else args.directory.absolute())
    try:
        if args.action=='plan':
            print(json.dumps({'project':PROJECT,'host':args.host,'public_ip':args.ip,'public':['TCP5061 allowlisted','UDP10000-10199 allowlisted'],
                'private':['API/RTC/control','UI13000','S319090','Postgres','Redis'],'external_activation':'pending_prerequisites','mutations':False}));return
        if args.action=='render':render(directory,host=args.host,public_ip=args.ip,uid=args.uid,gid=args.gid)
        elif args.action=='validate':validate(directory)
        elif args.action=='apply':apply(directory,activate=args.activate)
        elif args.action=='status':
            require_host(directory);print(compose(directory,'ps','--format','json',capture=True));return
        elif args.action=='renew':renew(directory)
        elif args.action=='cert-deploy':
            if not args.staged:raise ValueError('telephony_staged_certificate_required')
            drain_restart(directory,args.staged)
        elif args.action=='sip-drain':sip_drain(directory)
        elif args.action=='sip-serve':sip_serve(directory)
        elif args.action=='firewall-render':
            validate(directory);target=directory/'firewall.nft';target.write_text(render_firewall(directory));os.chmod(target,0o600)
        elif args.action=='firewall-apply':firewall_apply(directory)
        elif args.action=='sip-bootstrap':
            require_host(directory);asyncio.run(configure_public_sip(directory,args.did or ''))
        elif args.action=='rollback':rollback(directory)
        print(json.dumps({'status':'ok','action':args.action}))
    except Exception as error:
        code=str(error) if re.fullmatch(r'[a-z_]{1,100}',str(error)) else 'telephony_operation_failed'
        parser.exit(1,code+'\n')

if __name__=='__main__':main()
