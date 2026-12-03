"""Voice selection, transport budgets, sanitation and selective maintenance."""
import asyncio
from contextlib import contextmanager
from dataclasses import replace
import json
import logging
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from livekit import rtc
from livekit.agents import APIConnectOptions, APIStatusError, APITimeoutError, tts
from anita.config import Settings, get_settings, validate_config
from anita.voice import select_voice, create_tts, GuardedTTS, close_on_tts_error, TTS_CONNECTION

BASE=Settings('gpt-realtime-2.1','marin','openai-test','https://crm.invalid','crm-test')
ELEVEN=replace(BASE,voice_provider='elevenlabs',eleven_api_key='eleven-secret',eleven_voice_id='a'*20)


class ConfigTests(unittest.TestCase):
    def test_default_and_key_presence_do_not_activate_eleven(self):
        for key in ('','present'):
            settings=replace(BASE,eleven_api_key=key)
            self.assertEqual(select_voice(settings).metadata,dict(voice_provider='openai',voice='marin',tts_model=''))
            self.assertIsNone(create_tts(settings))

    def test_invalid_config_is_bounded(self):
        for updates,code in [({'voice_provider':'url-secret'},'voice_provider_invalid'),
                ({'eleven_api_key':''},'eleven_api_key_missing'),({'eleven_voice_id':'https://secret'},'eleven_voice_id_invalid'),
                ({'eleven_voice_id_alternative':'bad'},'eleven_alternative_voice_id_invalid'),
                ({'eleven_model':'any-secret'},'eleven_model_unsupported')]:
            with self.subTest(updates=list(updates)),self.assertRaisesRegex(ValueError,'^'+code+'$'):
                select_voice(replace(ELEVEN,**updates))
        self.assertNotIn('eleven-secret',repr(ELEVEN))

    def test_environment_validation_before_audio(self):
        with patch.dict(os.environ,{'OPENAI_API_KEY':'test','ANITA_VOICE_PROVIDER':'elevenlabs'},clear=True):
            with self.assertRaisesRegex(SystemExit,'eleven_api_key_missing'):validate_config()

    def test_text_model_and_external_tts_preserve_contract(self):
        from anita.assistant import create_session
        env={'OPENAI_API_KEY':'test','ANITA_VOICE_PROVIDER':'elevenlabs','ELEVEN_API_KEY':'secret','ELEVENLABS_VOICE_ID':'a'*20}
        with patch.dict(os.environ,env,clear=True),patch('anita.assistant.load_environment'),patch('anita.assistant.openai.realtime.RealtimeModel') as model,patch('anita.assistant.create_tts',return_value='tts'),patch('anita.assistant.AgentSession') as session:
            create_session()
        self.assertEqual(model.call_args.kwargs['modalities'],['text'])
        self.assertEqual(model.call_args.kwargs['model'],'gpt-realtime-2.1')
        self.assertEqual(model.call_args.kwargs['tool_choice'],'auto')
        options=session.call_args.kwargs
        self.assertEqual(options['tts'],'tts');self.assertEqual(options['max_tool_steps'],8)
        self.assertTrue(options['use_tts_aligned_transcript'])
        self.assertEqual(options['conn_options'].tts_conn_options.max_retry,1)
        self.assertEqual(options['conn_options'].tts_conn_options.timeout,5)

    def test_first_definitive_tts_error_closes_once(self):
        session=rtc.EventEmitter();session.shutdown=Mock()
        close_on_tts_error(session)
        for kind,recoverable in [('llm_error',False),('tts_error',True),('tts_error',False),('tts_error',False)]:
            session.emit('error',SimpleNamespace(error=SimpleNamespace(type=kind,recoverable=recoverable)))
        session.shutdown.assert_called_once_with(drain=False)

    def test_provider_diagnostics_strip_raw_message_exception_and_extras(self):
        from anita.voice import _ProviderLogFilter
        record=logging.makeLogRecord(dict(msg='raw secret %s',args=('private body',),
            exc_info=(RuntimeError,RuntimeError('secret'),None),headers={'xi-api-key':'secret'},
            **{'lk.pii.error':'raw response'}))
        self.assertTrue(_ProviderLogFilter().filter(record))
        self.assertEqual(record.getMessage(),'eleven_provider_diagnostic')
        self.assertIsNone(record.exc_info)
        self.assertNotIn('headers',record.__dict__)
        self.assertNotIn('lk.pii.error',record.__dict__)


class FakeProvider(tts.TTS):
    def __init__(self,events):
        super().__init__(capabilities=tts.TTSCapabilities(streaming=True,aligned_transcript=True),sample_rate=24000,num_channels=1)
        self.events=events;self.closed=False;self.options=None;self.inputs=[]
    @property
    def model(self):return 'eleven_flash_v2_5'
    def stream(self,*,conn_options):
        self.options=conn_options;return FakeStream(self,self.events)
    def synthesize(self,*args,**kwargs):raise AssertionError()
    async def aclose(self):self.closed=True


class FakeStream:
    def __init__(self,provider,events):self.provider=provider;self.events=iter(events);self.closed=False;self.done=False;self.exception=None
    def push_text(self,text):self.provider.inputs.append(('text',text))
    def flush(self):self.provider.inputs.append(('flush',))
    def end_input(self):self.provider.inputs.append(('end',))
    async def __anext__(self):
        event=next(self.events,'stop')
        if event=='stop':raise StopAsyncIteration
        if event=='stall':await asyncio.Future()
        if isinstance(event,Exception):raise event
        return event
    async def aclose(self):self.closed=True


def frame():return tts.SynthesizedAudio(rtc.AudioFrame(bytes(480),24000,1,240),'request')


class StreamingTests(unittest.IsolatedAsyncioTestCase):
    def factory(self,attempts):
        providers=[]
        # Prototype is metadata-only and must never connect.
        def create():
            provider=FakeProvider([] if not providers else attempts[min(len(providers)-1,len(attempts)-1)])
            providers.append(provider);return provider
        return create,providers

    async def test_pre_audio_retry_exactly_once_and_safe(self):
        factory,providers=self.factory([[APIStatusError('secret raw response',status_code=429)],[frame()]])
        voice=GuardedTTS(factory,idle_timeout=.01);errors=[];voice.on('error',errors.append)
        async with voice.stream() as stream:
            stream.push_text('hello');stream.end_input()
            output=[ev async for ev in stream]
        self.assertEqual(len(output),1);self.assertEqual(len(providers),3)
        self.assertEqual(providers[1].inputs,providers[2].inputs)
        self.assertTrue(errors[0].recoverable);self.assertNotIn('secret',str(errors[0].error))
        self.assertTrue(all(p.options.max_retry==0 for p in providers[1:]))
        await voice.aclose();self.assertTrue(all(p.closed for p in providers))

    async def test_plugin_wrapped_transport_errors_keep_one_pre_audio_retry(self):
        # Plugin1.8.13 wraps waiter timeouts and connection closes in a status
        # error with no HTTP code. Preserve its retryability, never its cause.
        def wrapped(cause):
            try:
                raise cause
            except Exception as error:
                try:
                    raise APIStatusError('Could not synthesize',body='private response') from error
                except APIStatusError as result:
                    return result

        for cause_type in (APITimeoutError, ConnectionError):
            for scenario in ('recovered','exhausted','partial'):
                with self.subTest(cause=cause_type.__name__,scenario=scenario):
                    first=wrapped(cause_type('private provider cause'))
                    second=wrapped(cause_type('private second cause'))
                    self.assertEqual(first.status_code,-1)
                    self.assertTrue(first.retryable)
                    self.assertIsNotNone(first.__cause__)
                    attempts=([[first],[frame()]] if scenario=='recovered' else
                        [[first],[second]] if scenario=='exhausted' else [[frame(),first]])
                    factory,providers=self.factory(attempts)
                    voice=GuardedTTS(factory);errors=[];voice.on('error',errors.append)
                    async with voice.stream() as stream:
                        stream.push_text('hello');stream.end_input()
                        if scenario=='recovered':
                            self.assertIsNotNone(await stream.__anext__())
                        else:
                            if scenario=='partial':await stream.__anext__()
                            with self.assertRaises(APIStatusError) as caught:
                                await stream.__anext__()
                            self.assertTrue(caught.exception.__suppress_context__)
                            self.assertIsNone(caught.exception.__cause__)
                    self.assertEqual(len(providers),2 if scenario=='partial' else 3)
                    self.assertEqual([event.recoverable for event in errors],
                        [True] if scenario=='recovered' else [True,False] if scenario=='exhausted' else [False])
                    if scenario!='partial':self.assertEqual(providers[1].inputs,providers[2].inputs)
                    for event in errors:
                        self.assertNotIn('private',str(event.error))
                        self.assertIsNone(event.error.body)
                        self.assertIsNone(event.error.__cause__)
                    await voice.aclose()
                    self.assertTrue(all(provider.closed for provider in providers))

    async def test_partial_audio_never_retried(self):
        factory,providers=self.factory([[frame(),APIStatusError('secret',status_code=429)]])
        voice=GuardedTTS(factory);errors=[];voice.on('error',errors.append)
        async with voice.stream() as stream:
            stream.push_text('hello');stream.end_input()
            await stream.__anext__()
            with self.assertRaises(APIStatusError):await stream.__anext__()
        self.assertEqual(len(providers),2);self.assertFalse(errors[-1].recoverable)
        await voice.aclose()

    async def test_401_403_and_missing_voice_are_definitive(self):
        for status in (401,403,404):
            factory,providers=self.factory([[APIStatusError('secret',status_code=status)]])
            voice=GuardedTTS(factory);errors=[];voice.on('error',errors.append)
            async with voice.stream() as stream:
                stream.push_text('hello');stream.end_input()
                with self.assertRaises(APIStatusError):await stream.__anext__()
            self.assertEqual(len(providers),2);self.assertFalse(errors[0].recoverable)
            await voice.aclose()

    async def test_audio_stall_is_bounded_and_next_session_works(self):
        factory,providers=self.factory([['stall'],['stall'],[frame()]])
        voice=GuardedTTS(factory,idle_timeout=.01);errors=[];voice.on('error',errors.append)
        async with voice.stream() as stream:
            stream.push_text('hello');stream.end_input()
            with self.assertRaises(APITimeoutError):await asyncio.wait_for(stream.__anext__(),.5)
        self.assertEqual(len(errors),2);self.assertTrue(errors[0].recoverable);self.assertFalse(errors[1].recoverable)
        async with voice.stream() as stream:
            stream.push_text('hello');stream.end_input();self.assertIsNotNone(await stream.__anext__())
        await voice.aclose();self.assertFalse(voice.streams)

    async def test_silence_before_text_and_cancel_pending(self):
        factory,providers=self.factory([['stall']]);voice=GuardedTTS(factory,idle_timeout=.01)
        stream=voice.stream();task=asyncio.create_task(stream.__anext__())
        await asyncio.sleep(.03);self.assertFalse(task.done())
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):await task
        await stream.aclose();await voice.aclose();self.assertFalse(voice.streams)

    async def test_partial_audio_stall_does_not_retry(self):
        factory,providers=self.factory([[frame(),'stall']]);voice=GuardedTTS(factory,idle_timeout=.01)
        async with voice.stream() as stream:
            stream.push_text('hello');stream.end_input();await stream.__anext__()
            with self.assertRaises(APITimeoutError):await stream.__anext__()
        self.assertEqual(len(providers),2);await voice.aclose()


class MetadataTests(unittest.TestCase):
    def test_exact_otlp_voice_metadata_without_raw_channels_or_tokens(self):
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor
        from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
        from anita.integrations.langfuse import BoundedHTTPExporter
        payloads=[];provider=TracerProvider();provider.add_span_processor(SimpleSpanProcessor(BoundedHTTPExporter('http://localhost','pk','sk',sender=payloads.append)))
        tracer=provider.get_tracer('anita.observability')
        with tracer.start_as_current_span('anita.conversation',attributes={
                'anita.conversation_id':'11111111-1111-4111-8111-111111111111',
                'langfuse.trace.metadata.voice_provider':'elevenlabs','langfuse.trace.metadata.voice':'a'*20,
                'langfuse.trace.metadata.tts_model':'eleven_flash_v2_5','ELEVEN_API_KEY':'secret',
                'http.error':'secret','langfuse.observation.input':'secret'}) as span:pass
        request=ExportTraceServiceRequest.FromString(payloads[0])
        output=request.resource_spans[0].scope_spans[0].spans[0]
        values={attr.key:attr.value.string_value for attr in output.attributes}
        self.assertEqual(values['langfuse.trace.metadata.voice'],'a'*20)
        self.assertEqual(values['langfuse.trace.metadata.voice_provider'],'elevenlabs')
        self.assertEqual(values['langfuse.trace.metadata.tts_model'],'eleven_flash_v2_5')
        self.assertNotIn('secret',str(request));provider.shutdown()


class OperationTests(unittest.TestCase):
    def test_selective_env_validate_and_reapply_allowlist(self):
        from scripts.voz_vps import validate_application
        values={'OPENAI_API_KEY':'key','ANITA_VOICE_PROVIDER':'elevenlabs','ELEVEN_API_KEY':'secret','ELEVENLABS_VOICE_ID':'a'*20}
        self.assertEqual(validate_application(values).provider,'elevenlabs')
        with self.assertRaisesRegex(ValueError,'selective'):validate_application({**values,'HISTORY_DATABASE_URL':'private'})

    def test_snapshot_inside_maintenance_and_rollback_preserves_other_secrets(self):
        from scripts import voz_vps as ops
        from scripts.telefonia_vps import write_env
        events=[]
        @contextmanager
        def gate(*args):events.append('lock');yield;events.append('unlock')
        with tempfile.TemporaryDirectory() as folder:
            folder=Path(folder).resolve();target=folder/'application.env'
            write_env(target,{'OPENAI_API_KEY':'original','TWENTY_API_KEY':'crm'})
            actual=ops.vps.private_file
            def read(path):events.append('read');self.assertIn('lock',events);return actual(path)
            with patch.object(ops.vps,'require_host'),patch.object(ops.vps,'verify_resources'),patch.object(ops.vps,'verify_units'),patch.object(ops,'maintenance',gate),patch.object(ops,'wait_idle',lambda *a:events.append('idle')),patch.object(ops,'restart',lambda *a:events.append('restart')),patch.object(ops.vps,'private_file',side_effect=read):
                result=ops.change(folder,{'ANITA_VOICE_PROVIDER':'elevenlabs','ELEVEN_API_KEY':'secret','ELEVENLABS_VOICE_ID':'a'*20})
                from dotenv import dotenv_values
                values=dotenv_values(target);self.assertEqual(values['TWENTY_API_KEY'],'crm')
                target.unlink();write_env(target,{**values,'TWENTY_API_KEY':'new-crm'})
                ops.change(folder,snapshot=Path(result['snapshot']))
                restored=dotenv_values(target)
                self.assertEqual(restored,{'OPENAI_API_KEY':'original','TWENTY_API_KEY':'new-crm'})
            self.assertLess(events.index('lock'),events.index('read'))
            self.assertEqual(target.stat().st_mode&0o777,0o600)

    def test_readiness_requires_new_registration_and_stability(self):
        from scripts import voz_vps as ops
        calls=[];ticks=iter(range(100));journals=0
        def command(args,**kwargs):
            nonlocal journals
            calls.append(args)
            if '--property=MainPID' in args:return '123'
            if '--property=InvocationID' in args:return 'a'*32
            if args[0]=='journalctl':
                journals+=1
                return json.dumps({'MESSAGE':'not ready' if journals==1 else 'registered worker'})
        connection=Mock();connection.getresponse.return_value=SimpleNamespace(status=200,close=Mock())
        with patch.object(ops.vps,'command',side_effect=command),patch.object(ops,'private_ready') as ready,patch('http.client.HTTPConnection',return_value=connection),patch.object(ops.time,'monotonic',side_effect=lambda:next(ticks)),patch.object(ops.time,'sleep'):
            ops.agent_ready(Path('/private/tmp'),timeout=40)
        self.assertGreater(journals,2)
        self.assertGreater(ready.call_count,1)
        self.assertTrue(all('_SYSTEMD_INVOCATION_ID='+('a'*32) in args for args in calls if args[0]=='journalctl'))

    def test_real_gate_removed_after_verified_rollback_and_validation(self):
        from scripts import voz_vps as ops
        from scripts.telefonia_vps import write_env
        for scenario in ('restored','unrecoverable','invalid'):
            with self.subTest(scenario=scenario),tempfile.TemporaryDirectory() as directory:
                folder=Path(directory).resolve()
                write_env(folder/'application.env',{'OPENAI_API_KEY':'key'})
                restarts=Mock(side_effect=[RuntimeError('start_failed'),None] if scenario=='restored' else RuntimeError('start_failed'))
                patch_values={'ANITA_VOICE_PROVIDER':'bad' if scenario=='invalid' else 'openai'}
                with patch.object(ops.vps,'require_host'),patch.object(ops.vps,'verify_resources'),patch.object(ops.vps,'verify_units'),patch.object(ops.vps,'DATA',folder),patch.object(ops,'wait_idle'),patch.object(ops,'restart',restarts):
                    with self.assertRaises((ValueError,RuntimeError)):ops.change(folder,patch_values)
                self.assertEqual((folder/'sip-draining').exists(),scenario=='unrecoverable')
                if scenario=='invalid':restarts.assert_not_called()



if __name__=='__main__':unittest.main()
