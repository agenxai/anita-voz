"""Fictitious caller IDs; final wire identity and operation ownership boundaries."""
import unittest
from dataclasses import replace
from uuid import uuid4
from unittest.mock import AsyncMock,patch
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from anita.phone import normalize_phone
from anita.config import get_settings
from anita.integrations.langfuse import BoundedHTTPExporter
from anita.integrations.langfuse_media import LangfuseMedia,MediaError
from scripts.langfuse_users_vps import tracking,owned_rule
from livekit.protocol import sip,room,agent_dispatch


class UsersTests(unittest.TestCase):
    def test_normalization_and_absence(self):
        for value in ('+57 (300) 000-0001','0057 300 000 0001','+573000000001'):
            self.assertEqual(normalize_phone(value),'+573000000001')
        for value in (None,'','anonymous','private','restricted','3000000001','sip:+573000000001@x',
                      '+573000000001;ext=2','+0000000','+123456','+1234567890123456','+'+'1'*65,'+57\n3000000001'):
            self.assertIsNone(normalize_phone(value))
        with patch.dict('os.environ',{},clear=True):self.assertFalse(get_settings().langfuse_sip_user_tracking)

    def test_wire_authority_is_per_cid_and_counts_exclude_phone(self):
        bodies=[];exporter=BoundedHTTPExporter('http://localhost','pk','sk',sender=bodies.append,require_registration=True)
        provider=TracerProvider();provider.add_span_processor(SimpleSpanProcessor(exporter))
        cids=[str(uuid4()) for _ in range(3)];phones=['+573000000001','+573000000002',None]
        for cid,phone in zip(cids,phones):exporter.register(cid,user_id=phone)
        for cid in cids:
            with provider.get_tracer('anita.observability').start_as_current_span('anita.conversation') as span:
                span.set_attributes({'anita.conversation_id':cid,'user.id':'+573000000099','gen_ai.usage.input_tokens':7,
                    'langfuse.user.id':'+573000000099','arbitrary.phone':'+573000000099',
                    'langfuse.observation.metadata':'{"attributes":{"injected":"+573000000099"}}'})
                span.add_event('+573000000099')
        spans=[s for b in bodies for r in ExportTraceServiceRequest.FromString(b).resource_spans for sc in r.scope_spans for s in sc.spans]
        for s,phone,cid in zip(spans,phones,cids):
            attrs={a.key:a.value.string_value for a in s.attributes}
            self.assertEqual(attrs.get('user.id'),phone)
            self.assertNotIn('langfuse.user.id',attrs);self.assertFalse(s.events)
            import json
            metadata=json.loads(attrs['langfuse.observation.metadata'])
            self.assertNotIn('573000000',repr(metadata))
            self.assertNotIn('user.id',metadata['attributes'])
            self.assertEqual(metadata['attributes']['anita.conversation_id'],cid)
            self.assertEqual(metadata['attributes']['gen_ai.usage.input_tokens'],'7')
            self.assertEqual(next(a.value.int_value for a in s.attributes if a.key=='gen_ai.usage.input_tokens'),7)
            self.assertNotIn('user_id',exporter.counts(cid));self.assertNotIn('573000000',repr(exporter.counts(cid)))
        self.assertNotIn(b'573000000099',b''.join(bodies))
        exporter.forget(cids[0]);self.assertNotIn(cids[0],exporter.sessions)
        provider.shutdown()

    def test_owned_rule_retains_security_and_state(self):
        inventory={'sip_namespace':'fixture','sip_rule_id':'SDR_fixture','sip_trunk_id':'ST_fixture'}
        rule=sip.SIPDispatchRuleInfo(sip_dispatch_rule_id='SDR_fixture',name='anita-public-fixture',
            metadata='anita-public-owner:fixture',trunk_ids=['ST_fixture'],hide_phone_number=True,
            media_encryption=sip.SIP_MEDIA_ENCRYPT_REQUIRE,
            rule=sip.SIPDispatchRule(dispatch_rule_individual=sip.SIPDispatchRuleIndividual(room_prefix='anita-sip-')),
            room_config=room.RoomConfiguration(agents=[agent_dispatch.RoomAgentDispatch(agent_name='anita-voz')]))
        owned_rule(rule,inventory,False)
        self.assertFalse(tracking(inventory,{}))
        with self.assertRaises(ValueError):tracking(inventory,{'ANITA_LANGFUSE_SIP_USER_TRACKING':'true'})
        with self.assertRaises(ValueError):owned_rule(rule,inventory,True)
        rule.hide_phone_number=False;owned_rule(rule,inventory,True)
        rule.trunk_ids[:]=['ST_alien']
        with self.assertRaises(ValueError):owned_rule(rule,inventory,True)


class MediaUsersTests(unittest.IsolatedAsyncioTestCase):
    async def test_verifier_requires_root_user(self):
        from types import SimpleNamespace
        m=SimpleNamespace(trace_id='a'*32,observation_id='b'*16,parent_span_id='c'*16,media_id='fixture')
        result=dict(id=m.observation_id,traceId=m.trace_id,parentObservationId=m.parent_span_id,
            type='SPAN',name='anita.recording',output={'recording':'removed'},userId='+573000000001')
        media=LangfuseMedia('http://localhost','pk','sk');media.request=AsyncMock(return_value={'data':[result]})
        await media.verify_observation(m,removed=True,user_id='+573000000001')
        with self.assertRaises(MediaError):await media.verify_observation(m,removed=True,user_id='+573000000002')
        result.pop('userId');await media.verify_observation(m,removed=True)
        for absent in (None,''):
            result['userId']=absent
            await media.verify_observation(m,removed=True)
        for invalid in ('malformed','anonymous','+573000000002',123,False):
            result['userId']=invalid
            with self.assertRaises(MediaError):await media.verify_observation(m,removed=True)
        for wrong in ('','+57 300 000 0001','malformed',None):
            result['userId']=wrong
            with self.assertRaises(MediaError):await media.verify_observation(m,removed=True,user_id='+573000000001')
        result['userId']=''
        with self.assertRaises(MediaError):await media.verify_observation(m,removed=True,user_id='malformed')

class SIPSourceTests(unittest.TestCase):
    def test_only_validated_source_is_read_and_never_destination(self):
        from test_sip import facts
        from anita.rooms.sip import SIPSettings,authenticate,SIPRejected
        room,p,d,job=facts();settings=SIPSettings(frozenset(['ST_fixture']),frozenset(['SDR_fixture']))
        identity=authenticate(settings,room,[p],[d],job)
        self.assertEqual(identity.caller_id,'+15555550199');self.assertNotIn('1555555',repr(identity))
        p.attributes.pop('sip.phoneNumber');self.assertIsNone(authenticate(settings,room,[p],[d],job).caller_id)
        p.attributes['sip.phoneNumber']='+573000000001';p.attributes['sip.trunkID']='ST_alien'
        with self.assertRaises(SIPRejected):authenticate(settings,room,[p],[d],job)

    def test_runtime_roots_and_technical_spans_keep_distinct_users(self):
        from test_observability import FakeRuntime
        from anita.observability.runtime import ConversationObservation
        runtime=FakeRuntime();users=['+573000000001','+573000000001','+573000000002',None]
        observations=[]
        for user in users:
            o=ConversationObservation(str(uuid4()),get_settings(),runtime,user_id=user);observations.append(o)
            tokens=o.activate()
            try:
                with runtime.tracer.start_as_current_span('anita.tts'):pass
            finally:o.deactivate(tokens)
            o.root.end()
            self.assertNotIn('573000000',repr(o.diagnostic))
        spans=[s for b in runtime.payloads for r in ExportTraceServiceRequest.FromString(b).resource_spans for sc in r.scope_spans for s in sc.spans]
        self.assertEqual(len({o.conversation_id for o in observations}),4)
        expected={o.conversation_id:u for o,u in zip(observations,users)}
        self.assertEqual(len(spans),8)
        for span in spans:
            a={x.key:x.value.string_value for x in span.attributes}
            self.assertEqual(a.get('user.id'),expected[a['anita.conversation_id']])
        runtime.provider.shutdown()

class DurableUsersTests(unittest.IsolatedAsyncioTestCase):
    async def test_retry_new_processor_recovers_root_without_persisting_user(self):
        import json
        from test_recordings import RecordingsDeliveryTests,FakeMedia
        from anita.recordings.processor import Processor
        from anita.integrations.langfuse_media import recording_payload
        fixture=RecordingsDeliveryTests()
        await fixture.asyncSetUp()
        try:
            class Media(FakeMedia):
                async def trace(self,m):
                    await self.step('trace');return {'userId':'+573000000001'}
                async def publish(self,m,*,user_id=None):
                    self.user=user_id
                    # Real dedicated encoder, no user copy in the manifest.
                    self.payload=recording_payload(m,user_id=user_id)
                    await self.step('publish')
                async def verify_observation(self,m,*,user_id=None):
                    if user_id!=self.user:raise AssertionError('fixture_user_mismatch')
                    await self.step('verify_observation')
            first=Media(fail='verify_observation')
            result=await Processor(fixture.store,fixture.repository,first).process(fixture.m.recording_id)
            self.assertEqual(result.delivery,'pending')
            second=Media()
            result=await Processor(fixture.store,fixture.repository,second).process(fixture.m.recording_id,retry=True)
            self.assertEqual(result.delivery,'verified');self.assertEqual(second.user,'+573000000001')
            self.assertEqual(second.calls.count('trace'),2)
            self.assertNotIn('573000000001',repr(result))
            for path in fixture.store.root.rglob('*.json'):
                self.assertNotIn('573000000001',path.read_text())
            payload=ExportTraceServiceRequest.FromString(second.payload)
            span=payload.resource_spans[0].scope_spans[0].spans[0]
            attrs={a.key:a.value.string_value for a in span.attributes}
            self.assertEqual(attrs.pop('user.id'),'+573000000001')
            self.assertEqual(json.loads(attrs['langfuse.observation.metadata'])['attributes'],{})
            self.assertNotIn('573000000001',repr(attrs))
        finally:await fixture.asyncTearDown()

class OperationUsersTests(unittest.IsolatedAsyncioTestCase):
    async def test_transition_reapply_rollback_preserve_rule_and_private_snapshot(self):
        import json,os,tempfile
        from pathlib import Path
        from types import SimpleNamespace
        from scripts import langfuse_users_vps as operation
        inventory={'instance_id':'fixture','sip_namespace':'fixture','sip_rule_id':'SDR_fixture','sip_trunk_id':'ST_fixture'}
        rule=sip.SIPDispatchRuleInfo(sip_dispatch_rule_id='SDR_fixture',name='anita-public-fixture',
            metadata='anita-public-owner:fixture',trunk_ids=['ST_fixture'],hide_phone_number=True,
            media_encryption=sip.SIP_MEDIA_ENCRYPT_REQUIRE,
            rule=sip.SIPDispatchRule(dispatch_rule_individual=sip.SIPDispatchRuleIndividual(room_prefix='anita-sip-')),
            room_config=room.RoomConfiguration(agents=[agent_dispatch.RoomAgentDispatch(agent_name='anita-voz')]))
        original=sip.SIPDispatchRuleInfo();original.CopyFrom(rule)
        from unittest.mock import create_autospec
        from livekit.api.sip_service import SipService
        async def update(rule_id,replacement):
            self.assertEqual(rule_id,rule.sip_dispatch_rule_id)
            rule.CopyFrom(replacement)
        service=create_autospec(SipService,instance=True)
        service.update_dispatch_rule.side_effect=update
        service.list_dispatch_rule.side_effect=lambda request:SimpleNamespace(items=[rule])
        client=SimpleNamespace(sip=service)
        from unittest.mock import MagicMock
        context=MagicMock();context.__aenter__=AsyncMock(return_value=client);context.__aexit__=AsyncMock(return_value=False)
        with tempfile.TemporaryDirectory() as temp:
            directory=Path(temp).resolve();os.chmod(directory,0o700)
            operation.vps.write_env(directory/'runtime.env',{'LIVEKIT_URL':'http://fixture','LIVEKIT_API_KEY':'key','LIVEKIT_API_SECRET':'secret'})
            with patch.object(operation.vps,'validate',return_value=inventory),patch.object(operation.api,'LiveKitAPI',return_value=context),patch.object(operation,'restart') as restart:
                first=await operation.transition(directory,True)
                self.assertFalse(rule.hide_phone_number);self.assertTrue(inventory['langfuse_sip_user_tracking'])
                snapshot=Path(first['snapshot']);self.assertEqual(snapshot.stat().st_mode&0o777,0o600)
                await operation.transition(directory,True)
                await operation.transition(directory,False,snapshot)
                self.assertEqual(rule,original);self.assertFalse(inventory['langfuse_sip_user_tracking'])
                self.assertEqual(restart.call_count,3)
                # A failed reload restores both values, then verifies readiness again.
                restart.side_effect=[RuntimeError('fixture'),None]
                result=await operation.transition(directory,True)
                self.assertEqual(result['status'],'rolled_back');self.assertEqual(rule,original)
                self.assertFalse(inventory['langfuse_sip_user_tracking'])
                restart.side_effect=RuntimeError('fixture_readiness_failed')
                from anita.rooms.maintenance import maintenance
                gate=directory/'owned-gate'
                with self.assertRaisesRegex(RuntimeError,'fixture_readiness_failed'):
                    with maintenance(gate):
                        await operation.transition(directory,True)
                self.assertTrue(gate.exists())

    async def test_uncertain_transition_recovery_keeps_owned_gate(self):
        import tempfile
        from pathlib import Path
        from scripts import langfuse_users_vps as operation
        with tempfile.TemporaryDirectory() as temp:
            directory=Path(temp).resolve()
            # change() owns maintenance and must not release on uncertain transition.
            async def uncertain_transition(*args,mutation_state,**kwargs):
                mutation_state['started']=True
                raise RuntimeError('recovery_failed')
            with patch.object(operation.vps,'require_host'),patch.object(operation.vps,'verify_resources'),patch.object(operation.vps,'verify_units'),patch.object(operation.vps,'DATA',directory),patch.object(operation,'wait_idle'),patch.object(operation,'transition',AsyncMock(side_effect=uncertain_transition)):
                # change is sync and uses asyncio.run, so call outside this event loop.
                import asyncio
                with self.assertRaisesRegex(RuntimeError,'recovery_failed'):
                    await asyncio.to_thread(operation.change,directory,True)
            self.assertTrue((directory/'sip-draining').exists())

    async def test_invalid_snapshot_releases_only_owned_gate_before_mutation(self):
        import asyncio,tempfile,os
        from pathlib import Path
        from scripts import langfuse_users_vps as operation
        with tempfile.TemporaryDirectory() as temp:
            directory=Path(temp).resolve();os.chmod(directory,0o700)
            inventory={'instance_id':'fixture'}
            operation.vps.write_env(directory/'runtime.env',{'LIVEKIT_URL':'http://fixture','LIVEKIT_API_KEY':'key','LIVEKIT_API_SECRET':'secret'})
            outside=directory/'outside.json'
            operation.vps.atomic_json(outside,{'instance_id':'fixture','enabled':True})
            snapshots=[directory/'langfuse-users'/'missing.json',outside]
            with patch.object(operation.vps,'require_host'),patch.object(operation.vps,'verify_resources'),patch.object(operation.vps,'verify_units'),patch.object(operation.vps,'validate',return_value=inventory),patch.object(operation.vps,'DATA',directory),patch.object(operation,'wait_idle'),patch.object(operation.api,'LiveKitAPI') as api:
                for snapshot in snapshots:
                    with self.subTest(snapshot=snapshot):
                        with self.assertRaises((ValueError,FileNotFoundError)):
                            await asyncio.to_thread(operation.change,directory,snapshot=snapshot)
                        self.assertFalse((directory/'sip-draining').exists())
                api.assert_not_called()


class PrepareUsersTests(unittest.IsolatedAsyncioTestCase):
    async def test_prepare_history_requires_flag_and_sip_origin(self):
        from types import SimpleNamespace
        from unittest.mock import MagicMock
        from anita.assistant import prepare_history
        class Ctx:pass
        for flag,origin,expected in [(True,'sip','+573000000001'),(False,'sip',None),(True,'web',None),(True,None,None)]:
            with self.subTest(flag=flag,origin=origin):
                repository=SimpleNamespace(open=AsyncMock(),initialize=AsyncMock(),close=AsyncMock())
                recorder=SimpleNamespace(conversation_id=str(uuid4()),journal=None)
                settings=replace(get_settings(),history_database_url='fixture',langfuse_sip_user_tracking=flag)
                observation=MagicMock(side_effect=RuntimeError('stop_after_identity'))
                with patch('anita.assistant.get_settings',return_value=settings),patch('anita.integrations.history_postgres.HistoryPostgres',return_value=repository),patch('anita.services.history.HistoryRecorder',return_value=recorder),patch('anita.observability.runtime.ConversationObservation',observation):
                    with self.assertRaisesRegex(RuntimeError,'stop_after_identity'):
                        await prepare_history(Ctx(),SimpleNamespace(),room_call={'origin':origin} if origin else None,sip_caller_id='+573000000001')
                self.assertEqual(observation.call_args.kwargs['user_id'],expected)
                repository.close.assert_awaited_once()


class PurgeUsersTests(unittest.IsolatedAsyncioTestCase):
    async def test_removed_audio_inherits_root_and_does_not_persist_user(self):
        from types import SimpleNamespace
        from test_recordings import RecordingsDeliveryTests,FakeMedia
        from anita.recordings.purge import purge
        fixture=RecordingsDeliveryTests();await fixture.asyncSetUp()
        try:
            m=fixture.store.load(fixture.m.recording_id);m.media_id='fixture';fixture.store.save(m)
            media=SimpleNamespace(trace=AsyncMock(return_value={'userId':'+573000000001'}),
                publish=AsyncMock(),verify_observation=AsyncMock())
            catalog=SimpleNamespace(unlink_own=AsyncMock(return_value={'other_refs':True}))
            result=await purge(fixture.store,m.recording_id,media,catalog=catalog,s3=object(),maintenance=True,repository=fixture.repository)
            self.assertEqual(result.deletion,'shared_retained')
            self.assertEqual(media.publish.call_args.kwargs,{'removed':True,'user_id':'+573000000001'})
            self.assertEqual(media.verify_observation.call_args.kwargs,{'removed':True,'user_id':'+573000000001'})
            for path in fixture.store.root.rglob('*.json'):
                self.assertNotIn('573000000001',path.read_text())
        finally:await fixture.asyncTearDown()
