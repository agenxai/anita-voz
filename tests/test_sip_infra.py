"""Offline bootstrap/render tests: no provider account, Docker or audio required."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock,patch
from dotenv import dotenv_values
import yaml
from scripts.telefonia_vps import render,validate,prerequisites,render_firewall,apply
from scripts.telefonia_proveedor import provision,rollback,scope
from scripts.sip_local import initialize


class VPSRendering(unittest.TestCase):
    def test_isolated_idempotent_and_new_credentials(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root).resolve()/'pilot';self.assertTrue(render(path));before={p.name:p.read_bytes() for p in path.iterdir()}
            self.assertFalse(render(path));self.assertEqual(before,{p.name:p.read_bytes() for p in path.iterdir()})
            validate(path);compose=yaml.safe_load((path/'compose.yaml').read_text())
            self.assertNotIn('minio',compose['services']);self.assertFalse(any(n.get('external') for n in compose['networks'].values()))
            self.assertEqual(compose['services']['sip']['command'],['--config','/etc/sip.yaml'])
            self.assertEqual(compose['services']['sip']['stop_signal'],'SIGTERM')
            self.assertEqual(compose['services']['egress']['user'],'${ANITA_UID:?render}:${ANITA_GID:?render}')
            for service in compose['services'].values():
                for port in service.get('ports',[]):self.assertTrue(port.startswith('127.0.0.1:'))
            runtime=dotenv_values(path/'runtime.env');env=dotenv_values(path/'compose.env')
            self.assertEqual(runtime['ANITA_SIP_ENABLED'],'false');self.assertEqual(runtime['ANITA_ROOMS_MEDIA_ORIGIN'],'http://localhost:19090')
            self.assertNotEqual(env['TRANSPORT_REDIS_PASSWORD'],env['LF_REDIS_PASSWORD'])
            self.assertNotIn('OPENAI_API_KEY',runtime)
            with self.assertRaises(ValueError):render(path,host='other.agenxai.co')
            for file in path.iterdir():self.assertFalse(file.stat().st_mode&0o077)
    def test_external_acceptance_not_inferred_from_render(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root).resolve()/'pilot';render(path)
            with self.assertRaisesRegex(ValueError,'external_checks_pending'):prerequisites(path)
            with self.assertRaisesRegex(ValueError,'source_acl_missing'):render_firewall(path)
            facts=json.loads((path/'prerequisites.json').read_text())
            facts.update(firewall_host_verified=True,firewall_provider_verified=True,twilio_sources_reviewed_at='2026-12-02',
                twilio_signaling_cidrs=['54.172.60.0/30'],twilio_media_cidrs=['54.172.60.0/23'])
            (path/'prerequisites.json').write_text(json.dumps(facts))
            prerequisites(path,endpoint=True)
            with self.assertRaisesRegex(ValueError,'external_checks_pending'):prerequisites(path)
            rules=render_firewall(path);self.assertRegex(rules,r'tcp dport \{[^}]*8081[^}]*\} drop');self.assertIn('table inet anita_telefonia',rules);self.assertIn('udp dport 10000-10199 drop',rules)
            self.assertNotIn('flush ruleset',rules);self.assertNotIn('dport 22',rules)
            facts['twilio_signaling_cidrs']=['0.0.0.0/0'];(path/'prerequisites.json').write_text(json.dumps(facts))
            with self.assertRaisesRegex(ValueError,'too_broad'):render_firewall(path)
    def test_refuse_unknown_target_symlink_and_non_linux_apply(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root).resolve()/'pilot';path.mkdir(mode=0o700);(path/'unrelated').write_text('keep')
            with self.assertRaisesRegex(ValueError,'target_not_empty'):render(path)
            (path/'unrelated').unlink();render(path)
            with patch('scripts.telefonia_vps.platform.system',return_value='Darwin'):
                with self.assertRaisesRegex(ValueError,'requires_vps'):apply(path)
    def test_local_initialization_keeps_namespace_credentials_and_separate_root(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root).resolve();env=path/'.env.rooms.local';env.write_text('LIVEKIT_API_KEY=fake\nLIVEKIT_API_SECRET=fake-secret\n');env.chmod(0o600)
            first=initialize(path);second=initialize(path);self.assertEqual(first,second)
            self.assertEqual(len(first['namespace']),32);self.assertEqual(len(first['password']),64)
            config=json.loads((path/'sip-infra/sip.yaml').read_text())
            self.assertEqual(config['listen_ip'],'127.0.0.1');self.assertNotIn('node_ip',config)

    def test_apply_owns_private_s3_config_for_pinned_seaweed_before_compose(self):
        from types import SimpleNamespace
        from scripts import telefonia_vps as vps
        with tempfile.TemporaryDirectory() as root:
            path=Path(root).resolve()/'pilot';render(path)
            code=Path(root)/'code';(code/'.venv/bin').mkdir(parents=True);(code/'.venv/bin/python').touch()
            (path/'application.env').write_text('OPENAI_API_KEY=fake\n');(path/'application.env').chmod(0o600)
            inventory=vps.validate(path);events=[]
            def chown(target,uid,gid):events.append(('chown',Path(target),uid,gid))
            def compose(*args,**kwargs):
                self.assertIn(('chown',path/'s3.json',1000,1000),events)
                self.assertEqual((path/'s3.json').stat().st_mode&0o777,0o600)
                raise RuntimeError('test_stop_before_services')
            with patch.object(vps,'require_host'),patch.object(vps,'validate',return_value=inventory),patch.object(vps,'verify_resources'),patch.object(vps,'CODE',code),patch.object(vps,'DATA',Path(root).resolve()/'data'),patch('pwd.getpwnam',return_value=SimpleNamespace(pw_uid=1001)),patch('grp.getgrnam',return_value=SimpleNamespace(gr_gid=1001)),patch.object(vps.os,'chown',side_effect=chown),patch.object(vps,'compose',side_effect=compose):
                with self.assertRaisesRegex(RuntimeError,'test_stop_before_services'):vps.apply(path)


class ProviderPlans(unittest.IsolatedAsyncioTestCase):
    async def test_dns_collision_fails_before_trunk_or_route_mutation(self):
        with tempfile.TemporaryDirectory() as root:
            directory=Path(root).resolve();before={'account':'ACfake','zone':'zone','did':'+15555550100','host':'sip.agenxai.co','ip':'31.97.14.13',
                'number':{'sid':'PNfake','trunk_sid':''},'dns':[{'id':'foreign'}]}
            client=AsyncMock();client.values={'TWILIO_ACCOUNT_SID':'ACfake','CLOUDFLARE_ZONE_ID':'zone','TWILIO_PHONE_NUMBER':'+15555550100'}
            client.request.return_value=[{'id':'foreign','comment':'somebody-else'}]
            with patch('scripts.telefonia_proveedor.snapshot',new=AsyncMock(return_value=before)):
                with self.assertRaisesRegex(ValueError,'dns_collision'):await provision(client,directory,'sip.agenxai.co','31.97.14.13')
            self.assertEqual(client.request.await_count,1)
            self.assertTrue(all(c.args[1]=='GET' for c in client.request.await_args_list))
    async def test_snapshot_scope_rejects_other_number(self):
        before={'account':'ACfake','zone':'zone','did':'+15555550100','host':'sip.agenxai.co','ip':'31.97.14.13'}
        with self.assertRaisesRegex(ValueError,'scope_mismatch'):
            scope(before,{'TWILIO_ACCOUNT_SID':'ACfake','CLOUDFLARE_ZONE_ID':'zone','TWILIO_PHONE_NUMBER':'+15555550199'},'sip.agenxai.co','31.97.14.13')

    async def test_rollback_restores_twilio_application_side_effect_and_preserves_sms(self):
        from anita.recordings.store import atomic_json
        original={'sid':'PNfake','trunk_sid':'','voice_application_sid':'APoriginal','voice_url':'https://example.invalid/voice',
            'voice_method':'POST','sms_url':'https://example.invalid/sms'}
        current=dict(original,trunk_sid='TKowned',voice_application_sid='')
        before={'account':'ACfake','zone':'zone','did':'+15555550100','host':'sip.agenxai.co','ip':'31.97.14.13','number':original,'dns':[]}
        with tempfile.TemporaryDirectory() as root:
            path=Path(root).resolve();atomic_json(path/'provider-before.json',before)
            atomic_json(path/'provider-inventory.json',{'namespace':'n','trunk_id':'TKowned','dns_id':None,'number_intent':True})
            client=AsyncMock();client.values={'TWILIO_ACCOUNT_SID':'ACfake','CLOUDFLARE_ZONE_ID':'zone','TWILIO_PHONE_NUMBER':'+15555550100'}
            async def request(provider,method,url,**kwargs):
                if provider=='cloudflare':return []
                if method=='POST':
                    self.assertEqual(kwargs['body'],{'VoiceApplicationSid':'APoriginal'})
                    # Twilio's reciprocal assignment clears TrunkSid.
                    current.update(voice_application_sid=kwargs['body']['VoiceApplicationSid'],trunk_sid='')
                return dict(current)
            client.request.side_effect=request
            result=await rollback(client,path,'sip.agenxai.co','31.97.14.13')
            self.assertEqual(result['status'],'routing_restored');self.assertEqual(current,original)
    async def test_rollback_refuses_route_drift_without_writes(self):
        from anita.recordings.store import atomic_json
        before={'account':'ACfake','zone':'zone','did':'+15555550100','host':'sip.agenxai.co','ip':'31.97.14.13',
            'number':{'sid':'PNfake','trunk_sid':'','voice_application_sid':'APoriginal','voice_url':'https://example.invalid/old'},'dns':[]}
        with tempfile.TemporaryDirectory() as root:
            path=Path(root).resolve();atomic_json(path/'provider-before.json',before)
            atomic_json(path/'provider-inventory.json',{'namespace':'n','trunk_id':'TKowned','dns_id':None,'number_intent':True})
            client=AsyncMock();client.values={'TWILIO_ACCOUNT_SID':'ACfake','CLOUDFLARE_ZONE_ID':'zone','TWILIO_PHONE_NUMBER':'+15555550100'}
            client.request.return_value={'sid':'PNfake','trunk_sid':'TKowned','voice_application_sid':'','voice_url':'https://example.invalid/changed'}
            with self.assertRaisesRegex(ValueError,'route_drift'):await rollback(client,path,'sip.agenxai.co','31.97.14.13')
            self.assertEqual(client.request.await_count,1);self.assertEqual(client.request.await_args.args[1],'GET')
