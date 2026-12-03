"""Scoped private SIP fixture bootstrap; does not start/stop the existing stack."""
import argparse
import asyncio
import json
import ipaddress
import os
from pathlib import Path
import secrets
from dotenv import dotenv_values
from livekit import api
from livekit.protocol import sip,room,agent_dispatch
from anita.recordings.store import private_directory,atomic_json

ROOT=Path(__file__).resolve().parents[1]
SIP_IMAGE='livekit/sip:v1.22.0@sha256:ccca91b38e57b0565d965ee8e7db698f0d7fd1a44a4018c4cacae14eb95bed10'
NAME='anita-sip-private-fixture-v1'
DID='+15555550100'


def read_private(path):
    if path.is_symlink() or path.stat().st_mode&0o077:raise ValueError('sip_private_file_required')
    return json.loads(path.read_text())


def initialize(root=ROOT):
    directory=private_directory(root/'sip-infra')
    env_path=root/'.env.rooms.local'
    if env_path.is_symlink() or env_path.stat().st_mode&0o077:raise ValueError('sip_private_file_required')
    env=dotenv_values(env_path)
    if not all(env.get(k) for k in ('LIVEKIT_API_KEY','LIVEKIT_API_SECRET')):raise ValueError('rooms_bootstrap_required')
    path=directory/'fixture.json'
    if path.exists():return read_private(path)
    config={'namespace':secrets.token_hex(16),'username':'fixture-'+secrets.token_hex(8),'password':secrets.token_hex(32),'did':DID}
    atomic_json(path,config)
    # service:server shares the namespace so Server's existing 127.0.0.1 ICE
    # address is routable on Docker Desktop. No SIP/RTP ports are published.
    atomic_json(directory/'sip.yaml',{'api_key':env['LIVEKIT_API_KEY'],'api_secret':env['LIVEKIT_API_SECRET'],
        'ws_url':env.get('ANITA_SIP_JOIN_URL','ws://host.docker.internal:3006'),'redis':{'address':'anita-transport-redis:6379'},
        'sip_port':5060,'rtp_port':'10000-10199','use_external_ip':False,
        'nat_1_to_1_ip':'127.0.0.1','media_nat_1_to_1_ip':'127.0.0.1',
        'listen_ip':'127.0.0.1','health_port':9094,'logging':{'level':'error'}})
    return config


async def bootstrap(root=ROOT,*,cleanup=False,allowed_addresses=None,require_srtp=False):
    config=initialize(root);env=dotenv_values(root/'.env.rooms.local');path=root/'sip-infra/inventory.json'
    addresses=allowed_addresses or ['127.0.0.1/32']
    for address in addresses:
        network=ipaddress.ip_network(address,strict=True)
        if network.version!=4 or network.prefixlen!=32:raise ValueError('sip_fixture_exact_source_required')
    encryption=sip.SIP_MEDIA_ENCRYPT_REQUIRE if require_srtp else sip.SIP_MEDIA_ENCRYPT_DISABLE
    name=NAME+'-'+config['namespace'];marker='anita-sip-owner:'+config['namespace']
    inventory=read_private(path) if path.exists() else {'name':name,'trunk_id':None,'rule_id':None,'trunk_intent':False,'rule_intent':False}
    if inventory['name']!=name:raise ValueError('sip_inventory_mismatch')
    profile={'allowed_addresses':addresses,'require_srtp':require_srtp}
    if not cleanup and inventory.get('profile',profile)!=profile:raise ValueError('sip_fixture_profile_drift')
    if not cleanup:inventory['profile']=profile
    atomic_json(path,inventory)
    async with api.LiveKitAPI(env['LIVEKIT_URL'],env['LIVEKIT_API_KEY'],env['LIVEKIT_API_SECRET']) as client:
        trunks=(await client.sip.list_inbound_trunk(sip.ListSIPInboundTrunkRequest())).items
        rules=(await client.sip.list_dispatch_rule(sip.ListSIPDispatchRuleRequest())).items
        if cleanup:
            # Never discover ownership by a broad prefix. The inventory's exact IDs
            # AND name must agree; active native rooms prevent cleanup.
            rooms=(await client.room.list_rooms(api.ListRoomsRequest())).rooms
            if any(r.name.startswith('anita-sip-') for r in rooms):raise ValueError('sip_active_rooms_cleanup_refused')
            for rule in rules:
                if rule.sip_dispatch_rule_id==inventory['rule_id'] and rule.name==name and rule.metadata==marker:
                    await client.sip.delete_dispatch_rule(sip.DeleteSIPDispatchRuleRequest(sip_dispatch_rule_id=rule.sip_dispatch_rule_id))
            for trunk in trunks:
                if trunk.sip_trunk_id==inventory['trunk_id'] and trunk.name==name and trunk.metadata==marker:
                    await client.sip.delete_trunk(sip.DeleteSIPTrunkRequest(sip_trunk_id=trunk.sip_trunk_id))
            atomic_json(path,dict(inventory,trunk_id=None,rule_id=None,trunk_intent=False,rule_intent=False))
            return {'status':'removed_scoped_resources'}
        own=[t for t in trunks if t.name==name]
        if any(t.metadata!=marker for t in own):raise ValueError('sip_foreign_name_collision')
        if len(own)>1:raise ValueError('sip_trunk_ambiguous')
        if own:
            if not inventory['trunk_intent'] and inventory['trunk_id']!=own[0].sip_trunk_id:raise ValueError('sip_ownership_unproven')
            trunk=own[0]
            if inventory['trunk_id'] not in (None,trunk.sip_trunk_id):raise ValueError('sip_trunk_identity_changed')
            if (list(trunk.numbers)!=[DID] or trunk.auth_username!=config['username'] or
                trunk.auth_password!=config['password'] or list(trunk.allowed_addresses)!=addresses or trunk.media_encryption!=encryption):
                raise ValueError('sip_trunk_drift')
        else:
            if inventory['trunk_id']:raise ValueError('sip_owned_trunk_missing')
            inventory['trunk_intent']=True;atomic_json(path,inventory)
            trunk=await client.sip.create_inbound_trunk(sip.CreateSIPInboundTrunkRequest(trunk=sip.SIPInboundTrunkInfo(
                name=name,metadata=marker,numbers=[DID],allowed_addresses=addresses,media_encryption=encryption,
                auth_username=config['username'],auth_password=config['password'])))
        inventory['trunk_id']=trunk.sip_trunk_id;atomic_json(path,inventory)
        own=[r for r in rules if r.name==name]
        if any(r.metadata!=marker for r in own):raise ValueError('sip_foreign_name_collision')
        if len(own)>1:raise ValueError('sip_rule_ambiguous')
        if own:
            if not inventory['rule_intent'] and inventory['rule_id']!=own[0].sip_dispatch_rule_id:raise ValueError('sip_ownership_unproven')
            rule=own[0]
            if inventory['rule_id'] not in (None,rule.sip_dispatch_rule_id):raise ValueError('sip_rule_identity_changed')
            if (list(rule.trunk_ids)!=[trunk.sip_trunk_id] or not rule.hide_phone_number or
                rule.rule.dispatch_rule_individual.room_prefix!='anita-sip-' or
                rule.media_encryption!=encryption or len(rule.room_config.agents)!=1 or rule.room_config.agents[0].agent_name!='anita-voz'):
                raise ValueError('sip_rule_drift')
        else:
            if inventory['rule_id']:raise ValueError('sip_owned_rule_missing')
            inventory['rule_intent']=True;atomic_json(path,inventory)
            rule=await client.sip.create_dispatch_rule(sip.CreateSIPDispatchRuleRequest(dispatch_rule=sip.SIPDispatchRuleInfo(
                name=name,metadata=marker,trunk_ids=[trunk.sip_trunk_id],hide_phone_number=True,media_encryption=encryption,
                rule=sip.SIPDispatchRule(dispatch_rule_individual=sip.SIPDispatchRuleIndividual(room_prefix='anita-sip-')),
                room_config=room.RoomConfiguration(agents=[agent_dispatch.RoomAgentDispatch(agent_name='anita-voz')]))))
        inventory['rule_id']=rule.sip_dispatch_rule_id;atomic_json(path,inventory)
        # Separate env for the operator to load in both agent and worker. No secret output.
        target=root/'sip-infra/agent.env'
        fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600)
        with os.fdopen(fd,'w') as file:
            file.write('ANITA_SIP_ENABLED=true\nANITA_SIP_PROXY_ENABLED=true\nANITA_SIP_TRUNK_IDS='+inventory['trunk_id']+'\nANITA_SIP_RULE_IDS='+inventory['rule_id']+'\n')
        return {'status':'configured','image':SIP_IMAGE,'resources':2}


def main():
    os.umask(0o077);parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['prepare','bootstrap','cleanup'])
    parser.add_argument('--allowed-address',action='append',help='Dedicated synthetic probe IPv4 /32; never a provider wildcard')
    parser.add_argument('--require-srtp',action='store_true')
    parser.add_argument('--root',type=Path,default=ROOT,help='Private isolated project directory; reads only its .env.rooms.local')
    args=parser.parse_args();root=args.root.resolve()
    if args.action=='prepare':initialize(root);print('Private SIP configuration prepared; no services changed.')
    else:print(json.dumps(asyncio.run(bootstrap(root,cleanup=args.action=='cleanup',allowed_addresses=args.allowed_address,require_srtp=args.require_srtp))))

if __name__=='__main__':main()
