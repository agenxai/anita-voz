"""Pruebas ficticias de frontera HTTP, aislamiento y degradación sin dispositivos."""
import asyncio
import json
import unittest
from dataclasses import replace
from uuid import uuid4
from unittest.mock import patch
from opentelemetry import trace, context
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from anita.config import get_settings
from anita.integrations.langfuse import BoundedHTTPExporter
from anita.observability.runtime import ConversationObservation,CorrelationProcessor,CURRENT,get_runtime
from anita.observability.redaction import LocalRedactor,OMITTED


class Repository:
    async def update_observability(self,cid,diagnostic): self.diagnostic=dict(diagnostic)


class FakeRuntime:
    def __init__(self):
        self.payloads=[]
        self.exporter=BoundedHTTPExporter('http://localhost','pk','sk',sender=self.payloads.append)
        self.provider=TracerProvider(resource=Resource({'secret':'RESOURCE_SENTINEL'}))
        self.provider.add_span_processor(CorrelationProcessor())
        self.provider.add_span_processor(SimpleSpanProcessor(self.exporter))
        self.tracer=self.provider.get_tracer('anita.observability','SCOPE_SENTINEL')
        self.active_projections=0;self.max_projections=2
        self.redactor=None
    def make_redactor(self): return LocalRedactor()


class PrivacyTests(unittest.TestCase):
    def test_local_spanish_dictionary_contacts_and_fail_closed(self):
        r=LocalRedactor()
        values={'first_name':'Xiomara Lucía','last_name':'Quintero','phone':'+573001234567',
            'email':'ficticia@example.invalid','address':'vereda Ficticia 12',
            'text':'Soy Xiomara Lucía Quintero, mi finca se llama Los Cedros. Necesito alimento para 200 gallinas.',
            'nested':{'token':'TOKEN_SENTINEL','note':'password=PASSWORD_SENTINEL'}}
        r.learn(values)
        clean=json.dumps(r.value(values),ensure_ascii=False)
        for sentinel in ('Xiomara','Quintero','573001234567','ficticia@','vereda Ficticia','TOKEN_SENTINEL','PASSWORD_SENTINEL','Los Cedros'):
            self.assertNotIn(sentinel,clean)
        self.assertEqual(r.text('cédula 123456789'),OMITTED)
        self.assertNotIn('tres cero uno dos tres cuatro cinco seis siete ocho',r.text('Mi teléfono es tres cero uno dos tres cuatro cinco seis siete ocho'))
        self.assertEqual(r.text(object()),OMITTED)

    def test_every_protobuf_channel_is_filtered(self):
        runtime=FakeRuntime();cid=str(uuid4())
        observation=ConversationObservation(cid,get_settings(),runtime)
        tokens=observation.activate()
        try:
            with runtime.tracer.start_as_current_span('NAME_SENTINEL') as span:
                span.set_attribute('lk.pii.name','ATTRIBUTE_SENTINEL')
                span.set_attribute('gen_ai.request.model','gpt-realtime-2.1')
                span.add_event('EVENT_SENTINEL',{'secret':'EVENT_ATTRIBUTE_SENTINEL'})
                span.set_status(trace.Status(trace.StatusCode.ERROR,'STATUS_SENTINEL'))
        finally: observation.deactivate(tokens)
        all_bytes=b''.join(runtime.payloads)
        for sentinel in (b'NAME_SENTINEL',b'ATTRIBUTE_SENTINEL',b'RESOURCE_SENTINEL',b'SCOPE_SENTINEL',b'EVENT_SENTINEL',b'STATUS_SENTINEL'):
            self.assertNotIn(sentinel,all_bytes)
        self.assertIn(cid.encode(),all_bytes)
        runtime.provider.shutdown()


class ObservationTests(unittest.IsolatedAsyncioTestCase):
    async def test_two_conversations_keep_trace_and_opaque_references(self):
        runtime=FakeRuntime()
        observations=[ConversationObservation(str(uuid4()),replace(get_settings(),observability_enabled=True),runtime) for _ in range(2)]
        async def run(o,index):
            tokens=o.activate()
            try:
                with runtime.tracer.start_as_current_span('realtime_inference'):
                    await asyncio.sleep(0)
                o.capture('turn',{'item_id':f'item_{index}','role':'user','text':'Necesito alimento para mis gallinas.'})
                o.tool(f'call_{index}','create_person',{'first_name':'Xiomara Quintero'},
                    {'id':str(uuid4()),'name':'Xiomara Quintero'},'done','observed_result')
                await o.close(Repository())
            finally: o.deactivate(tokens)
        await asyncio.gather(*(run(o,i) for i,o in enumerate(observations)))
        traces={}
        for payload in runtime.payloads:
            request=ExportTraceServiceRequest.FromString(payload)
            for resource in request.resource_spans:
                for scope in resource.scope_spans:
                    for span in scope.spans:
                        attrs={a.key:a.value.string_value for a in span.attributes}
                        cid=attrs['anita.conversation_id']
                        traces.setdefault(cid,set()).add(span.trace_id)
                        self.assertNotIn(b'Xiomara',span.SerializeToString())
        self.assertEqual(set(traces),{o.conversation_id for o in observations})
        self.assertTrue(all(len(ids)==1 for ids in traces.values()))
        self.assertNotEqual(*(next(iter(ids)) for ids in traces.values()))
        runtime.provider.shutdown()

    async def test_disabled_does_not_construct_client(self):
        settings=replace(get_settings(),observability_enabled=False)
        with patch('anita.observability.runtime.Runtime',side_effect=AssertionError):
            o=ConversationObservation(str(uuid4()),settings)
            repo=Repository();await o.close(repo)
            self.assertEqual(repo.diagnostic['export'],'disabled')

    async def test_redactor_failure_and_saturation_omit_content(self):
        runtime=FakeRuntime();settings=replace(get_settings(),observability_enabled=True)
        o=ConversationObservation(str(uuid4()),settings,runtime)
        o.capture('turn',{'item_id':'item','role':'user','text':'SECRET_SENTINEL'})
        with patch.object(o,'_project',side_effect=ValueError('SECRET_SENTINEL')):
            repo=Repository();await o.close(repo)
        self.assertEqual(repo.diagnostic['content'],'omitted')
        self.assertNotIn(b'SECRET_SENTINEL',b''.join(runtime.payloads))
        runtime.provider.shutdown()

    async def test_projection_queue_is_bounded(self):
        runtime=FakeRuntime();o=ConversationObservation(str(uuid4()),get_settings(),runtime)
        for i in range(200):o.capture('turn',{'item_id':str(i),'role':'user','text':'hola'})
        self.assertEqual(len(o.items),128);self.assertEqual(o.dropped,72)
        runtime.active_projections=2
        repo=Repository();await o.close(repo)
        self.assertIn('projection_saturated',repo.diagnostic['codes'])
        runtime.provider.shutdown()

class MetricsTests(unittest.TestCase):
    def test_subtotals_do_not_enter_langfuse_usage_and_ttft_is_available(self):
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
        from anita.integrations.langfuse import safe_payload
        memory=InMemorySpanExporter();provider=TracerProvider(resource=Resource({}))
        provider.add_span_processor(SimpleSpanProcessor(memory))
        with provider.get_tracer('livekit-agents').start_as_current_span('realtime_inference') as span:
            span.set_attributes({'anita.conversation_id':str(uuid4()),'gen_ai.usage.input_tokens':5894,
                'gen_ai.usage.output_tokens':225,'gen_ai.usage.cache_read.input_tokens':5312,
                'gen_ai.usage.text.input_tokens':5617,'gen_ai.usage.audio.input_tokens':277,
                'gen_ai.usage.text.cache_read.input_tokens':5184,'gen_ai.response.time_to_first_chunk':.45,
                'langfuse.observation.completion_start_time':'2026-11-30T10:00:00+00:00'})
        p=ExportTraceServiceRequest.FromString(safe_payload(memory.get_finished_spans()))
        attrs={a.key:a.value for a in p.resource_spans[0].scope_spans[0].spans[0].attributes}
        self.assertEqual({k for k in attrs if k.startswith('gen_ai.usage.')},
            {'gen_ai.usage.input_tokens','gen_ai.usage.output_tokens','gen_ai.usage.cache_read.input_tokens'})
        self.assertEqual(attrs['anita.usage.text.input_tokens'].int_value,5617)
        self.assertEqual(attrs['gen_ai.response.time_to_first_chunk'].double_value,.45)
        self.assertIn('langfuse.observation.completion_start_time',attrs)
        with provider.get_tracer('livekit-agents').start_as_current_span('realtime_inference') as span:
            span.set_attributes({'anita.conversation_id':str(uuid4()),'gen_ai.response.time_to_first_chunk':-1.})
        p=ExportTraceServiceRequest.FromString(safe_payload(memory.get_finished_spans()[-1:]))
        keys={a.key for a in p.resource_spans[0].scope_spans[0].spans[0].attributes}
        self.assertNotIn('gen_ai.response.time_to_first_chunk',keys)
        provider.shutdown()

class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_tool_phases_and_projected_timestamps_are_observed_not_close_time(self):
        import time
        runtime=FakeRuntime();o=ConversationObservation(str(uuid4()),get_settings(),runtime)
        occurred=time.time()-10
        o.capture('turn',{'item_id':'item_fixture','role':'user','text':'Necesito alimento.','occurred_at':occurred})
        o.capture('tool',{'tool_call_id':'call_fixture','status':'running','started_at':occurred+1})
        o.tool('call_fixture','update_person',{'person_id':str(uuid4()),'phone':'+573001234567'},
            {'tipo':'person','estado':'actualizado'},'done','observed_result')
        o.capture('tool',{'tool_call_id':'call_fixture','status':'done','ended_at':occurred+3})
        await o.close(Repository())
        copies={}
        for payload in runtime.payloads:
            p=ExportTraceServiceRequest.FromString(payload)
            for resource in p.resource_spans:
                for scope in resource.scope_spans:
                    for span in scope.spans:
                        if span.name.startswith('anita.') and span.name!='anita.conversation': copies[span.name]=span
        self.assertEqual(copies['anita.dialogue_item'].start_time_unix_nano,copies['anita.dialogue_item'].end_time_unix_nano)
        tool=copies['anita.tool_projection']
        self.assertAlmostEqual((tool.end_time_unix_nano-tool.start_time_unix_nano)/1e9,2,places=5)
        attrs={a.key:a.value.string_value for a in tool.attributes}
        self.assertEqual(attrs['langfuse.observation.type'],'span')
        output=json.loads(attrs['langfuse.observation.output'])
        self.assertEqual(output['business_outcome'],'observed_result')
        self.assertEqual(len(output['phases']),2)
        self.assertEqual(output['result']['tipo'],'person')
        runtime.provider.shutdown()

    async def test_cancelled_close_finishes_once_and_keeps_metadata(self):
        runtime=FakeRuntime();o=ConversationObservation(str(uuid4()),get_settings(),runtime)
        repo=Repository()
        async def project(deadline):
            await asyncio.sleep(.03)
            return 0
        with patch.object(o,'_project',side_effect=project) as projection:
            task=asyncio.create_task(o.close(repo))
            await asyncio.sleep(.005);task.cancel()
            with self.assertRaises(asyncio.CancelledError): await task
            await o.close(repo)
            self.assertEqual(projection.call_count,1)
            self.assertEqual(repo.diagnostic['content'],'redacted')
        runtime.provider.shutdown()

class FailureMatrixTests(unittest.IsolatedAsyncioTestCase):
    async def test_typed_observer_preserves_rejection_unknown_cancel_and_never_retries(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from anita.tools.crm import CRMTools
        from anita.services.crm import CRMError
        from livekit.agents.llm import ToolError
        for error,status,outcome in ((CRMError('fictitious rejection'),'error','rejected'),
                (CRMError('fictitious timeout',outcome_unknown=True),'error','unknown'),
                (asyncio.CancelledError(),'cancelled','unknown')):
            with self.subTest(status=status,outcome=outcome):
                runtime=FakeRuntime();o=ConversationObservation(str(uuid4()),get_settings(),runtime)
                service=SimpleNamespace(create_person=AsyncMock(side_effect=error))
                tool=CRMTools(lambda:service)
                context=SimpleNamespace(function_call=SimpleNamespace(call_id='call_fixture'))
                tokens=o.activate()
                try:
                    with self.assertRaises(asyncio.CancelledError if isinstance(error,asyncio.CancelledError) else ToolError) as raised:
                        await tool._crm_call('create_person',_context=context,first_name='Ficticia')
                    service.create_person.assert_awaited_once_with(first_name='Ficticia')
                    self.assertEqual(o.tools['call_fixture']['status'],status)
                    self.assertEqual(o.tools['call_fixture']['business_outcome'],outcome)
                    if isinstance(error,CRMError) and error.outcome_unknown:
                        self.assertIn('Resultado incierto',str(raised.exception))
                finally:
                    o.deactivate(tokens)
                    with patch.object(o,'_project',return_value=0): await o.close(Repository())
                    runtime.provider.shutdown()

    async def test_invalid_configuration_never_constructs_client(self):
        for base in ('https://external.invalid','http://user:password@localhost:3000','http://[invalid'):
            settings=replace(get_settings(),observability_enabled=True,langfuse_base_url=base,
                langfuse_public_key='pk-fictitious',langfuse_secret_key='sk-fictitious')
            with patch('anita.observability.runtime.Runtime',side_effect=AssertionError):
                o=ConversationObservation(str(uuid4()),settings)
                repo=Repository();await o.close(repo)
                self.assertIn('configuration_invalid',repo.diagnostic['codes'])

    async def test_metadata_failure_does_not_change_closed_durable_history(self):
        import time
        from types import SimpleNamespace
        runtime=FakeRuntime();o=ConversationObservation(str(uuid4()),get_settings(),runtime)
        async def stalled(cid,diagnostic): await asyncio.sleep(60)
        # Elapsed-budget injection avoids a 5-second sleep while testing the same branch.
        start=time.monotonic()
        ticks=iter([start])
        o.clock=lambda:next(ticks,start+5.1)
        repo=SimpleNamespace(update_observability=stalled,lifecycle='closed',storage='synced')
        with patch.object(o,'_project',return_value=0):
            await o.close(repo)
        self.assertIn('metadata_unverified',o.diagnostic['codes'])
        self.assertEqual((repo.lifecycle,repo.storage),('closed','synced'))
        runtime.provider.shutdown()

class StartupFallbackTests(unittest.IsolatedAsyncioTestCase):
    async def test_database_down_and_invalid_optional_tracing_preserve_journal(self):
        import tempfile
        from types import SimpleNamespace
        from livekit.agents import AgentSession
        from anita.assistant import prepare_history,on_session_end,_histories
        from anita.integrations.history_journal import HistoryJournal
        class DownRepository:
            async def open(self): raise ConnectionError('fixture_database_down')
            async def initialize(self): raise ConnectionError('fixture_database_down')
            async def apply(self,event): raise ConnectionError('fixture_database_down')
            async def close(self): self.closed=True
            async def update_observability(self,*args): raise ConnectionError('fixture_database_down')
        class Context:
            room=SimpleNamespace(name='fixture_room',remote_participants={})
        repo=DownRepository();ctx=Context();session=AgentSession()
        with tempfile.TemporaryDirectory() as directory:
            settings=replace(get_settings(),history_database_url='fixture',history_directory=directory,
                observability_enabled=True,langfuse_public_key='',langfuse_secret_key='')
            with patch('anita.assistant.get_settings',return_value=settings),patch('anita.integrations.history_postgres.HistoryPostgres',return_value=repo),patch('anita.observability.runtime.Runtime',side_effect=AssertionError('invalid tracing must not initialize')):
                recorder=await prepare_history(ctx,session)
                cid=recorder.conversation_id
                self.assertFalse(recorder.failed)
                self.assertEqual(_histories[ctx][2].observation.diagnostic['session_id'],cid)
                await on_session_end(ctx)
            self.assertTrue(repo.closed)
            journal=HistoryJournal(directory,cid)
            try:
                events,_=journal.read()
                self.assertEqual(events[0].kind,'started')
                self.assertEqual(events[-1].kind,'finished')
                self.assertEqual(events[0].payload['metadata']['observability']['session_id'],cid)
            finally: journal.close()

class ReviewRuntimeTests(unittest.IsolatedAsyncioTestCase):
    async def test_public_parent_in_preexisting_task_correlates_span_and_typed_tool(self):
        from types import SimpleNamespace
        from anita.observability.runtime import observe_tool
        runtime=FakeRuntime();queue=asyncio.Queue()
        async def preexisting():
            parent=await queue.get()
            self.assertIsNone(CURRENT.get())
            with runtime.tracer.start_as_current_span('function_tool',context=parent):
                observe_tool(SimpleNamespace(function_call=SimpleNamespace(call_id='call_parent')),
                    'create_person',{}, {'tipo':'person'},'done','observed_result')
        task=asyncio.create_task(preexisting())
        o=ConversationObservation(str(uuid4()),get_settings(),runtime)
        await queue.put(trace.set_span_in_context(o.root,context.Context()));await task
        self.assertIn('call_parent',o.tools)
        disabled=ConversationObservation(str(uuid4()),replace(get_settings(),observability_enabled=False))
        tokens=disabled.activate()
        try:
            with runtime.tracer.start_as_current_span('function_tool',context=trace.set_span_in_context(o.root)):
                observe_tool(SimpleNamespace(function_call=SimpleNamespace(call_id='call_disabled')),
                    'create_person',{}, {},'done','observed_result')
        finally:disabled.deactivate(tokens)
        self.assertNotIn('call_disabled',o.tools)
        spans=[span for payload in runtime.payloads for r in ExportTraceServiceRequest.FromString(payload).resource_spans for sc in r.scope_spans for span in sc.spans]
        self.assertEqual(len(spans),1)
        self.assertEqual(spans[0].trace_id,o.root.get_span_context().trace_id.to_bytes(16,'big'))
        await disabled.close(Repository());await o.close(Repository());runtime.provider.shutdown()

    async def test_real_stalled_redactor_is_killed_and_reaped(self):
        import tempfile,time,sys,os
        from pathlib import Path
        runtime=FakeRuntime();o=ConversationObservation(str(uuid4()),get_settings(),runtime)
        o.close_timeout=.4;o.projection_timeout=.2
        with tempfile.TemporaryDirectory() as directory:
            pidfile=Path(directory)/'child.pid'
            o.worker_command=(sys.executable,'-c',"import os,time;open("+repr(str(pidfile))+",'w').write(str(os.getpid()));time.sleep(60)")
            started=time.monotonic();await o.close(Repository())
            self.assertLess(time.monotonic()-started,.8)
            pid=int(pidfile.read_text())
            with self.assertRaises(ProcessLookupError):os.kill(pid,0)
        self.assertEqual(o.diagnostic['content'],'omitted')
        self.assertIn('projection_failed_or_timeout',o.diagnostic['codes'])
        runtime.provider.shutdown()

    async def test_partial_projection_and_unfinished_tool_have_truthful_state(self):
        import sys
        runtime=FakeRuntime();o=ConversationObservation(str(uuid4()),get_settings(),runtime)
        o.capture('turn',{'item_id':'item_one','role':'user','text':'hola'})
        o.capture('turn',{'item_id':'item_two','role':'user','text':'hola'})
        o.worker_command=(sys.executable,'-c',"import json,sys;x=json.load(sys.stdin);print(json.dumps({'values':x,'omitted':0}))")
        ticks=iter([0,0,0,0,10]);o.clock=lambda:next(ticks,10)
        await o.close(Repository())
        self.assertEqual(o.projected_count,1);self.assertEqual(o.diagnostic['content'],'partial')
        o2=ConversationObservation(str(uuid4()),get_settings(),runtime)
        o2.capture('tool',{'tool_call_id':'call_running','status':'running','started_at':1})
        await o2.close(Repository())
        payloads=[span for payload in runtime.payloads for r in ExportTraceServiceRequest.FromString(payload).resource_spans for sc in r.scope_spans for span in sc.spans if span.name=='anita.tool_projection']
        result=json.loads(next(a.value.string_value for a in payloads[-1].attributes if a.key=='langfuse.observation.output'))
        self.assertEqual(result['status'],'incomplete');self.assertEqual(result['business_outcome'],'unknown')
        runtime.provider.shutdown()


class ReviewTransportTests(unittest.TestCase):
    def spans(self,cid,count=64,text='a'*33000):
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
        memory=InMemorySpanExporter();provider=TracerProvider(resource=Resource({}))
        provider.add_span_processor(SimpleSpanProcessor(memory))
        for _ in range(count):
            with provider.get_tracer('anita.observability').start_as_current_span('anita.dialogue_item') as span:
                span.set_attributes({'anita.conversation_id':cid,'anita.source':'redacted_projection','langfuse.observation.output':text})
        spans=memory.get_finished_spans();provider.shutdown();return spans

    def test_encoded_size_splitting_preserves_ids_and_partial_acknowledgements(self):
        cid=str(uuid4());spans=self.spans(cid);bodies=[]
        exporter=BoundedHTTPExporter('http://localhost','pk','sk',sender=bodies.append)
        exporter.register(cid);exporter.export(spans)
        self.assertGreater(len(bodies),1);self.assertTrue(all(len(b)<=exporter.MAX_BYTES for b in bodies))
        ids={span.span_id for body in bodies for r in ExportTraceServiceRequest.FromString(body).resource_spans for sc in r.scope_spans for span in sc.spans}
        self.assertEqual(ids,{s.context.span_id.to_bytes(8,'big') for s in spans})
        self.assertEqual(exporter.counts(cid)['accepted'],64)
        calls=[]
        def partial(body):
            calls.append(body)
            if len(calls)==2:raise ConnectionError('fixture')
        exporter=BoundedHTTPExporter('http://localhost','pk','sk',sender=partial)
        exporter.register(cid);exporter.export(spans)
        counts=exporter.counts(cid)
        self.assertGreater(counts['accepted'],0);self.assertGreater(counts['failed'],0)
        self.assertEqual(counts['accepted']+counts['failed'],64)
        other=str(uuid4());exporter.register(other);exporter.expire(cid)
        exporter.sender=lambda body:None
        exporter.export(self.spans(cid,1,'hola')+self.spans(other,1,'hola'))
        self.assertEqual(exporter.counts(cid)['suppressed'],1)
        self.assertEqual(exporter.counts(other)['accepted'],1)

    def test_saturated_slow_exporter_process_exits_without_flush_thread(self):
        import subprocess,sys,time,threading
        from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
        requests=[]
        class SlowHTTP(BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                requests.append(time.monotonic())
                time.sleep(3) # actual network timeout must stop this request at 2s
                try:self.send_response(200);self.end_headers()
                except OSError:pass
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),SlowHTTP)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        code="""
import asyncio,time,json
from uuid import uuid4
from dataclasses import replace
from anita.config import get_settings
from anita.observability.runtime import Runtime,ConversationObservation
from anita.integrations.langfuse import BoundedHTTPExporter
settings=replace(get_settings(),observability_enabled=True,langfuse_public_key='pk-lf-fixture',langfuse_secret_key='sk-lf-fixture',langfuse_base_url=URL)
exporter=BoundedHTTPExporter(URL,'pk-lf-fixture','sk-lf-fixture')
runtime=Runtime(settings,exporter)
class Repo:
    async def update_observability(self,*args):pass
async def run():
    o=ConversationObservation(str(uuid4()),settings,runtime)
    o.close_timeout=.15;o.projection_timeout=.01
    tokens=o.activate()
    for _ in range(4096):
        with runtime.tracer.start_as_current_span('anita.dialogue_item') as span:
            span.set_attributes({'anita.source':'redacted_projection','langfuse.observation.output':'a'*33000})
    started=time.monotonic();await o.close(Repo())
    elapsed=time.monotonic()-started
    assert elapsed<.8
    assert o.diagnostic['spans_unverified']>0
    o.deactivate(tokens)
    print(json.dumps({'close_seconds':elapsed}))
asyncio.run(run())
"""
        try:
            started=time.monotonic()
            process=subprocess.run([sys.executable,'-c','URL='+repr('http://127.0.0.1:'+str(server.server_port))+'\n'+code],capture_output=True,timeout=6)
            self.assertEqual(process.returncode,0,process.stderr.decode())
            self.assertLess(time.monotonic()-started,5)
            self.assertLess(json.loads(process.stdout)['close_seconds'],.8)
            self.assertLessEqual(len(requests),1)
            self.assertGreaterEqual(len(requests),1)
        finally:server.shutdown();server.server_close();thread.join(timeout=1)


if __name__ == "__main__":
    unittest.main()
