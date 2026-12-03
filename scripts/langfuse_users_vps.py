"""Scoped SIP Users toggle after reviewed code installation; no transport restart."""
import argparse
import asyncio
import base64
import json
import os
from pathlib import Path
import secrets

from dotenv import dotenv_values
from livekit import api
from livekit.protocol import sip
from anita.recordings.store import private_directory,sync_directory
from anita.rooms.maintenance import maintenance
from scripts import telefonia_vps as vps
from scripts.langfuse_publico import wait_idle,private_ready
from scripts.voz_vps import agent_ready

FLAG='ANITA_LANGFUSE_SIP_USER_TRACKING'


def tracking(inventory,env):
    enabled=inventory.get('langfuse_sip_user_tracking',False)
    if not isinstance(enabled,bool) or env.get(FLAG,'false')!=str(enabled).lower():
        raise ValueError('users_tracking_state_drift')
    return enabled


def owned_rule(rule,inventory,enabled):
    namespace=inventory.get('sip_namespace','')
    if (not namespace or rule.sip_dispatch_rule_id!=inventory.get('sip_rule_id') or
        rule.name!='anita-public-'+namespace or rule.metadata!='anita-public-owner:'+namespace or
        list(rule.trunk_ids)!=[inventory.get('sip_trunk_id')] or rule.hide_phone_number!= (not enabled) or
        rule.media_encryption!=sip.SIP_MEDIA_ENCRYPT_REQUIRE or
        rule.rule.dispatch_rule_individual.room_prefix!='anita-sip-' or
        len(rule.room_config.agents)!=1 or rule.room_config.agents[0].agent_name!='anita-voz'):
        raise ValueError('users_owned_rule_drift')


def replace_env(target,values):
    stat=vps.private_file(target).stat();temp=target.with_name('.users-'+secrets.token_hex(8))
    try:
        vps.write_env(temp,values);os.chown(temp,stat.st_uid,stat.st_gid)
        os.replace(temp,target);sync_directory(target.parent)
    finally:temp.unlink(missing_ok=True)


def restart(directory):
    # Validate readability/imports as the actual service user before reload.
    vps.command(['runuser','-u','anita-voz','--',str(vps.CODE/'.venv/bin/python'),'-c',
        'import anita.phone, anita.integrations.langfuse, anita.integrations.langfuse_media'],timeout=15)
    vps.command(['systemctl','restart','anita-publisher.service','anita-agent.service'],timeout=90)
    agent_ready(directory);private_ready(directory)


async def set_rule(client,rule):
    await client.sip.update_dispatch_rule(rule.sip_dispatch_rule_id,rule)
    rules=(await client.sip.list_dispatch_rule(sip.ListSIPDispatchRuleRequest())).items
    actual=next((r for r in rules if r.sip_dispatch_rule_id==rule.sip_dispatch_rule_id),None)
    if actual is None:raise ValueError('users_rule_missing')
    # Server timestamps may change; everything else must remain exact.
    expected=sip.SIPDispatchRuleInfo();expected.CopyFrom(rule)
    actual.ClearField('created_at');actual.ClearField('updated_at')
    expected.ClearField('created_at');expected.ClearField('updated_at')
    if actual!=expected:raise ValueError('users_rule_update_drift')


async def transition(directory,enabled,snapshot=None,*,mutation_state=None):
    inventory=vps.validate(directory);target=directory/'runtime.env'
    before=dotenv_values(vps.private_file(target));old=tracking(inventory,before)
    folder=private_directory(directory/'langfuse-users')
    if snapshot is not None:
        snapshot=Path(snapshot)
        if snapshot.parent.resolve()!=folder.resolve():raise ValueError('users_snapshot_scope_invalid')
        saved=json.loads(vps.private_file(snapshot).read_text())
        if saved.get('instance_id')!=inventory['instance_id']:raise ValueError('users_snapshot_instance_invalid')
        enabled=saved['enabled']
        if not isinstance(enabled,bool):raise ValueError('users_snapshot_invalid')
    async with api.LiveKitAPI(before['LIVEKIT_URL'],before['LIVEKIT_API_KEY'],before['LIVEKIT_API_SECRET']) as client:
        rules=(await client.sip.list_dispatch_rule(sip.ListSIPDispatchRuleRequest())).items
        rule=next((r for r in rules if r.sip_dispatch_rule_id==inventory.get('sip_rule_id')),None)
        if rule is None:raise ValueError('users_rule_missing')
        owned_rule(rule,inventory,old)
        original=sip.SIPDispatchRuleInfo();original.CopyFrom(rule);rule=original
        saved_path=folder/('before-'+secrets.token_hex(16)+'.json')
        vps.atomic_json(saved_path,{'enabled':old,'instance_id':inventory['instance_id'],
            'rule':base64.b64encode(rule.SerializeToString()).decode()})
        after_rule=sip.SIPDispatchRuleInfo();after_rule.CopyFrom(rule);after_rule.hide_phone_number=not enabled
        try:
            # An update timeout may already have changed LiveKit. Mark BEFORE I/O.
            if mutation_state is not None:mutation_state['started']=True
            await set_rule(client,after_rule)
            replace_env(target,{**before,FLAG:str(enabled).lower()})
            inventory['langfuse_sip_user_tracking']=enabled;vps.atomic_json(directory/'inventory.json',inventory)
            restart(directory)
        except Exception:
            # Failure here escapes maintenance and intentionally retains its gate.
            await set_rule(client,rule);replace_env(target,before)
            inventory['langfuse_sip_user_tracking']=old;vps.atomic_json(directory/'inventory.json',inventory)
            restart(directory)
            return {'status':'rolled_back','snapshot':str(saved_path)}
    return {'status':'ok','enabled':enabled,'snapshot':str(saved_path)}


def change(directory,enabled=False,*,snapshot=None):
    directory=Path(directory);vps.require_host(directory);vps.verify_resources(directory)
    vps.verify_units(directory,['anita-agent.service','anita-publisher.service'])
    failure=None;result=None;mutation_state={'started':False}
    with maintenance(vps.DATA/'sip-draining'):
        try:
            wait_idle(directory)
            result=asyncio.run(transition(directory,enabled,snapshot,mutation_state=mutation_state))
        except Exception as error:
            # Validation/read failures changed nothing. Release only our owned
            # gate normally, then report. Once update starts, uncertainty must
            # propagate inside maintenance and retain the gate.
            if mutation_state['started']:raise
            failure=error
    if failure is not None:raise failure
    return result


def main():
    os.umask(0o077)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['enable','disable','rollback'])
    parser.add_argument('--directory',type=Path,default=vps.CONFIG)
    parser.add_argument('--snapshot',type=Path)
    args=parser.parse_args()
    try:
        if (args.action=='rollback') != bool(args.snapshot):raise ValueError('users_snapshot_required_for_rollback')
        print(json.dumps(change(args.directory,args.action=='enable',snapshot=args.snapshot)))
    except Exception:
        parser.exit(1,'users_operation_failed_gate_may_be_retained\n')


if __name__=='__main__':main()
