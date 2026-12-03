"""Scoped Cloudflare/Twilio snapshot and planned inbound-only activation.

plan is offline. Other actions explicitly contact the selected existing account.
No number purchase, outbound trunk domain, credentials list or Spectrum API exists.
Raw account responses and phone configuration remain in private ignored snapshots.
"""
import argparse
import asyncio
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import re
import secrets
from urllib.parse import urlencode
import aiohttp
from dotenv import dotenv_values
from anita.recordings.store import private_directory,atomic_json
from scripts.telefonia_vps import private_file,prerequisites,validate,ROOT


class Providers:
    def __init__(self,values):
        self.values=values
        if not re.fullmatch(r'AC[0-9a-fA-F]{32}',values.get('TWILIO_ACCOUNT_SID','')):raise ValueError('twilio_account_missing')
        if not values.get('TWILIO_AUTH_TOKEN') or not values.get('CLOUDFLARE_API_TOKEN'):raise ValueError('provider_credentials_missing')
        if not re.fullmatch('[0-9a-fA-F]{32}',values.get('CLOUDFLARE_ZONE_ID','')):raise ValueError('cloudflare_zone_missing')
        if not re.fullmatch(r'\+[1-9][0-9]{7,14}',values.get('TWILIO_PHONE_NUMBER','')):raise ValueError('twilio_exact_did_required')
    async def __aenter__(self):
        self.session=aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12));return self
    async def __aexit__(self,*args):await self.session.close()
    async def request(self,provider,method,path,*,body=None,query=None):
        if provider=='cloudflare':
            base='https://api.cloudflare.com/client/v4/zones/'+self.values['CLOUDFLARE_ZONE_ID'];auth=None
            headers={'Authorization':'Bearer '+self.values['CLOUDFLARE_API_TOKEN']}
            kwargs={'json':body} if body is not None else {}
        else:
            base='https://trunking.twilio.com/v1' if provider=='trunking' else 'https://api.twilio.com/2010-04-01'
            auth=aiohttp.BasicAuth(self.values['TWILIO_ACCOUNT_SID'],self.values['TWILIO_AUTH_TOKEN']);headers={}
            kwargs={'data':body} if body is not None else {}
        if not path.startswith('/') or '://' in path or '..' in path:raise ValueError('provider_path_invalid')
        async with self.session.request(method,base+path,auth=auth,headers=headers,params=query,allow_redirects=False,**kwargs) as response:
            data=await response.content.read(1024*1024+1)
            if len(data)>1024*1024:raise ValueError('provider_response_limit')
            if response.status not in (200,201,204):raise ValueError('provider_request_rejected')
            if not data:return {}
            result=json.loads(data)
            if provider=='cloudflare':
                if not result.get('success'):raise ValueError('cloudflare_request_rejected')
                return result['result']
            return result


def scope(snapshot,values,host,ip):
    if snapshot['account']!=values['TWILIO_ACCOUNT_SID'] or snapshot['zone']!=values['CLOUDFLARE_ZONE_ID'] or snapshot['did']!=values['TWILIO_PHONE_NUMBER'] or snapshot['host']!=host or snapshot['ip']!=ip:
        raise ValueError('provider_snapshot_scope_mismatch')


VOICE_ROUTE_FIELDS=('trunk_sid','voice_application_sid','voice_url','voice_method',
 'voice_fallback_url','voice_fallback_method','status_callback','status_callback_method')


def verify_route(current,before,*,owned_trunk=None):
    expected={k:before.get(k) or '' for k in VOICE_ROUTE_FIELDS}
    if owned_trunk:
        expected['trunk_sid']=owned_trunk
        # Twilio documents that assigning TrunkSid clears VoiceApplicationSid.
        expected['voice_application_sid']=''
    if any((current.get(k) or '')!=value for k,value in expected.items()):
        raise ValueError('twilio_number_route_drift')



async def snapshot(client,directory,host,ip):
    path=directory/'provider-before.json'
    if path.exists():
        existing=json.loads(private_file(path).read_text());scope(existing,client.values,host,ip);return existing
    values=client.values;account=values['TWILIO_ACCOUNT_SID']
    records=await client.request('cloudflare','GET','/dns_records',query={'name':host,'per_page':100})
    result=await client.request('voice','GET','/Accounts/'+account+'/IncomingPhoneNumbers.json',query={'PhoneNumber':values['TWILIO_PHONE_NUMBER'],'PageSize':50})
    numbers=result.get('incoming_phone_numbers',[])
    if len(numbers)!=1 or numbers[0]['phone_number']!=values['TWILIO_PHONE_NUMBER'] or not numbers[0]['capabilities'].get('voice'):
        raise ValueError('twilio_voice_number_not_unique')
    number=numbers[0];before={'account':account,'zone':values['CLOUDFLARE_ZONE_ID'],'did':values['TWILIO_PHONE_NUMBER'],
        'host':host,'ip':ip,'number':number,'dns':records,'created_at':datetime.now(timezone.utc).isoformat(),
        'trunk':None,'origination_urls':None}
    if number.get('trunk_sid'):
        tid=number['trunk_sid']
        before['trunk']=await client.request('trunking','GET','/Trunks/'+tid)
        before['origination_urls']=await client.request('trunking','GET','/Trunks/'+tid+'/OriginationUrls')
    atomic_json(path,before);return before


async def provision(client,directory,host,ip,*,activate=False):
    before=await snapshot(client,directory,host,ip);scope(before,client.values,host,ip)
    path=directory/'provider-inventory.json'
    inventory=json.loads(private_file(path).read_text()) if path.exists() else {'namespace':secrets.token_hex(16),
        'dns_id':None,'trunk_id':None,'origination_id':None,'dns_intent':False,'trunk_intent':False,'origination_intent':False,'number_activated':False}
    atomic_json(path,inventory);name='anita-inbound-'+inventory['namespace'];marker='anita-telefonia:'+inventory['namespace']
    # Never overwrite an occupied hostname, even an apparently equivalent A record.
    records=await client.request('cloudflare','GET','/dns_records',query={'name':host,'per_page':100})
    owned=[r for r in records if r.get('comment')==marker]
    if any(r not in owned for r in records) or before['dns']:raise ValueError('sip_dns_collision')
    if len(owned)>1:raise ValueError('sip_dns_ambiguous')
    if owned:
        record=owned[0]
        if inventory['dns_id'] not in (None,record['id']):raise ValueError('sip_dns_identity_changed')
        if not inventory['dns_intent'] or record['type']!='A' or record['content']!=ip or record['proxied']:raise ValueError('sip_dns_drift')
    else:
        if inventory['dns_id']:raise ValueError('sip_dns_owned_record_missing')
        inventory['dns_intent']=True;atomic_json(path,inventory)
        record=await client.request('cloudflare','POST','/dns_records',body={'type':'A','name':host,'content':ip,'ttl':300,'proxied':False,'comment':marker})
    inventory['dns_id']=record['id'];atomic_json(path,inventory)
    # Uncertain create is reconciled by its unguessable persisted namespace.
    result=await client.request('trunking','GET','/Trunks',query={'PageSize':1000})
    if result.get('meta',{}).get('next_page_url'):raise ValueError('twilio_trunk_list_requires_manual_pagination')
    trunks=[t for t in result.get('trunks',[]) if t.get('friendly_name')==name]
    if len(trunks)>1:raise ValueError('twilio_trunk_ambiguous')
    if trunks:
        trunk=trunks[0]
        if inventory['trunk_id'] not in (None,trunk['sid']):raise ValueError('twilio_trunk_identity_changed')
        if not inventory['trunk_intent'] or not trunk.get('secure') or trunk.get('domain_name'):raise ValueError('twilio_inbound_trunk_drift')
    else:
        if inventory['trunk_id']:raise ValueError('twilio_owned_trunk_missing')
        inventory['trunk_intent']=True;atomic_json(path,inventory)
        trunk=await client.request('trunking','POST','/Trunks',body={'FriendlyName':name,'Secure':'true','CnamLookupEnabled':'false'})
    inventory['trunk_id']=trunk['sid'];atomic_json(path,inventory)
    uri='sip:'+host+':5061;transport=tls';tid=trunk['sid']
    result=await client.request('trunking','GET','/Trunks/'+tid+'/OriginationUrls',query={'PageSize':1000})
    urls=result.get('origination_urls',[])
    if len(urls)>1 or any(u.get('friendly_name')!=name or u.get('sip_url')!=uri or not u.get('enabled') for u in urls):raise ValueError('twilio_origination_drift')
    if urls:
        if not inventory['origination_intent']:raise ValueError('twilio_origination_ownership_unproven')
        origination=urls[0]
        if inventory['origination_id'] not in (None,origination['sid']):raise ValueError('twilio_origination_identity_changed')
    else:
        if inventory['origination_id']:raise ValueError('twilio_owned_origination_missing')
        inventory['origination_intent']=True;atomic_json(path,inventory)
        origination=await client.request('trunking','POST','/Trunks/'+tid+'/OriginationUrls',body={
            'FriendlyName':name,'SipUrl':uri,'Priority':'10','Weight':'10','Enabled':'true'})
    inventory['origination_id']=origination['sid'];atomic_json(path,inventory)
    if activate:
        prerequisites(directory)
        pn=before['number']['sid'];current=await client.request('voice','GET','/Accounts/'+before['account']+'/IncomingPhoneNumbers/'+pn+'.json')
        verify_route(current,before['number'],owned_trunk=tid if current.get('trunk_sid')==tid else None)
        if current.get('trunk_sid')!=tid:
            inventory['number_intent']=True;atomic_json(path,inventory)
            await client.request('trunking','POST','/Trunks/'+tid+'/PhoneNumbers',body={'PhoneNumberSid':pn})
        check=await client.request('voice','GET','/Accounts/'+before['account']+'/IncomingPhoneNumbers/'+pn+'.json')
        verify_route(check,before['number'],owned_trunk=tid)
        inventory['number_activated']=True;atomic_json(path,inventory)
    return {'status':'prepared','dns_only':True,'secure_inbound_only':True,'number_activated':inventory['number_activated']}


async def rollback(client,directory,host,ip):
    before=json.loads(private_file(directory/'provider-before.json').read_text());scope(before,client.values,host,ip)
    inventory=json.loads(private_file(directory/'provider-inventory.json').read_text());tid=inventory['trunk_id'];pn=before['number']['sid']
    current=await client.request('voice','GET','/Accounts/'+before['account']+'/IncomingPhoneNumbers/'+pn+'.json')
    if inventory.get('number_intent') and current.get('trunk_sid')==tid:
        verify_route(current,before['number'],owned_trunk=tid)
        # Restore Twilio's documented side effect too: TrunkSid assignment
        # clears VoiceApplicationSid. Do not submit SMS or unrelated properties.
        original=before['number']
        restore={'VoiceApplicationSid':original['voice_application_sid']} if original.get('voice_application_sid') else {'TrunkSid':original.get('trunk_sid') or ''}
        await client.request('voice','POST','/Accounts/'+before['account']+'/IncomingPhoneNumbers/'+pn+'.json',body=restore)
        checked=await client.request('voice','GET','/Accounts/'+before['account']+'/IncomingPhoneNumbers/'+pn+'.json')
        verify_route(checked,before['number'])
    else:verify_route(current,before['number'])
    records=await client.request('cloudflare','GET','/dns_records',query={'name':host,'per_page':100})
    marker='anita-telefonia:'+inventory['namespace']
    for record in records:
        if record['id']==inventory.get('dns_id'):
            if record.get('comment')!=marker or record['type']!='A' or record['content']!=ip or record['proxied']:raise ValueError('sip_dns_drift_rollback_refused')
            await client.request('cloudflare','DELETE','/dns_records/'+record['id'])
            inventory['dns_id']=None;inventory['dns_intent']=False
    # Leave the owned empty trunk in inventory for audit/reapply; deleting it could
    # terminate calls or affect a number an operator associated subsequently.
    inventory['number_activated']=False;inventory['number_intent']=False;inventory['rolled_back']=True;atomic_json(directory/'provider-inventory.json',inventory)
    return {'status':'routing_restored','trunk_retained':True}


async def run(args):
    directory=private_directory(args.directory.absolute());values=dotenv_values(private_file(args.credentials))
    inventory=validate(directory);host=values.get('SIP_HOST') or inventory['host']
    if host!=inventory['host']:raise ValueError('sip_hostname_scope_mismatch')
    async with Providers(values) as client:
        if args.action=='snapshot':await snapshot(client,directory,host,inventory['public_ip']);return {'status':'snapshotted_privately'}
        if args.action=='apply':return await provision(client,directory,host,inventory['public_ip'],activate=args.activate_number)
        return await rollback(client,directory,host,inventory['public_ip'])


def main():
    os.umask(0o077);parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['plan','snapshot','apply','rollback']);parser.add_argument('--directory',type=Path,default=ROOT/'telefonia-infra')
    parser.add_argument('--credentials',type=Path,default=ROOT/'.env.telephony.local');parser.add_argument('--activate-number',action='store_true');args=parser.parse_args()
    try:
        if args.action=='plan':print(json.dumps({'mutations':False,'order':['private snapshot','DNS-only A','new secure inbound trunk','origination TLS','endpoint/admission smoke','explicit number association'],'purchases':False}));return
        print(json.dumps(asyncio.run(run(args))))
    except Exception as error:
        code=str(error) if re.fullmatch('[a-z_]{1,100}',str(error)) else 'provider_operation_failed'
        parser.exit(1,code+'\n')

if __name__=='__main__':main()
