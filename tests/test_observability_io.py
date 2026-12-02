"""Observed I/O uses real native identities without duplicate invocations."""
import json
import sys
import unittest
from dataclasses import replace
from uuid import uuid4
from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from anita.config import get_settings
from anita.integrations.langfuse import BoundedHTTPExporter
from anita.observability.runtime import ConversationObservation, CorrelationProcessor, ProjectionIdGenerator
from anita.observability.redaction import LocalRedactor


class Repository:
    async def update_observability(self,cid,diagnostic): self.diagnostic=dict(diagnostic)


class Runtime:
    def __init__(self):
        from livekit.agents.telemetry import set_tracer_provider
        self.payloads=[]
        self.exporter=BoundedHTTPExporter('http://localhost','pk','sk',sender=self.payloads.append)
        self.provider=TracerProvider(resource=Resource({}),id_generator=ProjectionIdGenerator())
        self.provider.add_span_processor(CorrelationProcessor())
        self.provider.add_span_processor(SimpleSpanProcessor(self.exporter))
        set_tracer_provider(self.provider,allow_pii=False)
        self.tracer=self.provider.get_tracer('anita.observability')
        self.native=self.provider.get_tracer('livekit-agents')
        self.active_projections=0;self.max_projections=2

    def spans(self):
        return [span for raw in self.payloads
                for resource in ExportTraceServiceRequest.FromString(raw).resource_spans
                for scope in resource.scope_spans for span in scope.spans]


def attributes(span):
    return {attr.key:attr.value.string_value if attr.value.WhichOneof('value')=='string_value' else attr.value.int_value for attr in span.attributes}


class ReadableIOTests(unittest.IsolatedAsyncioTestCase):
    async def test_root_snapshot_contains_conversation_only_in_output(self):
        runtime=Runtime();observation=ConversationObservation(str(uuid4()),get_settings(),runtime)
        token=observation.activate()
        try:
            observation.capture('turn',{'item_id':'item_root_user','role':'user',
                'text':'Necesito alimento para 450 gallinas.','occurred_at':1})
            observation.capture('turn',{'item_id':'item_root_assistant','role':'assistant',
                'text':'¿Qué alimento utiliza actualmente?','occurred_at':2})
            await observation.close(Repository())
        finally: observation.deactivate(token)
        root=attributes(next(span for span in runtime.spans() if span.name=='anita.conversation'))
        self.assertEqual(json.loads(root['langfuse.observation.input']),{
            'source':'observed_conversation','scope':'reconciled_snapshot'})
        conversation=json.loads(root['langfuse.observation.output'])
        self.assertEqual([message['role'] for message in conversation],['user','assistant'])
        self.assertIn('450 gallinas',conversation[0]['content'])
        self.assertNotIn('450 gallinas',root['langfuse.observation.input'])
        self.assertNotEqual(root['langfuse.observation.input'],root['langfuse.observation.output'])
        runtime.provider.shutdown()

    async def test_native_identity_usage_original_arguments_and_ordered_context(self):
        runtime=Runtime();observation=ConversationObservation(str(uuid4()),replace(get_settings(),observability_enabled=True),runtime)
        token=observation.activate()
        try:
            observation.capture('turn',{'item_id':'item_user','role':'user','text':'Necesito cotizar alimento para 450 gallinas.','occurred_at':1})
            with runtime.native.start_as_current_span('agent_turn',start_time=2_000_000_000):
                first=runtime.native.start_span('realtime_inference',start_time=3_000_000_000,attributes={
                    'gen_ai.response.id':'resp_first','gen_ai.usage.input_tokens':100,'gen_ai.usage.output_tokens':20})
                tool=runtime.native.start_span('function_tool',start_time=4_000_000_000,attributes={
                    'gen_ai.tool.call.id':'call_fixture','gen_ai.tool.name':'crear_oportunidad','gen_ai.operation.name':'execute_tool',
                    'gen_ai.tool.call.arguments':'RAW_PRIVATE_SENTINEL'})
                observation.capture('tool',{'tool_call_id':'call_fixture','status':'running','started_at':4,
                    'arguments':{'nombre':'Cotizar alimento para 450 gallinas','correo':None,'telefono':'','monto':0}})
                # Typed observer provides the result while original call fields/types win.
                observation.tool('call_fixture','create_opportunity',{'name':'translated','email':'default'},
                    {'estado':'creado','id':str(uuid4())},'done','observed_result')
                observation.capture('tool',{'tool_call_id':'call_fixture','status':'done','ended_at':5})
                tool_id=tool.get_span_context().span_id;tool.end(end_time=5_000_000_000)
                first_id=first.get_span_context().span_id;first.end(end_time=6_000_000_000)
                second=runtime.native.start_span('realtime_inference',start_time=7_000_000_000,attributes={
                    'gen_ai.response.id':'resp_second','gen_ai.usage.input_tokens':110,'gen_ai.usage.output_tokens':15})
                observation.capture('turn',{'item_id':'item_assistant','role':'assistant','text':'Gracias, recibimos su solicitud para 450 gallinas.','occurred_at':8})
                observation.message_requests('item_assistant',['resp_second'])
                second_id=second.get_span_context().span_id;second.end(end_time=9_000_000_000)
            repo=Repository();await observation.close(repo)
        finally: observation.deactivate(token)
        spans=runtime.spans();by_id={int.from_bytes(span.span_id,'big'):span for span in spans}
        self.assertEqual(len(spans),len(by_id))
        first_attrs=attributes(by_id[first_id]);second_attrs=attributes(by_id[second_id]);tool_attrs=attributes(by_id[tool_id])
        self.assertEqual(first_attrs['gen_ai.usage.input_tokens'],100)
        self.assertEqual(by_id[first_id].start_time_unix_nano,3_000_000_000)
        self.assertEqual(by_id[tool_id].end_time_unix_nano,5_000_000_000)
        self.assertEqual(tool_attrs['langfuse.observation.type'],'tool')
        tool_input=json.loads(tool_attrs['langfuse.observation.input'])
        self.assertEqual(tool_input,{'nombre':'Cotizar alimento para 450 gallinas','correo':None,'telefono':'','monto':0})
        first_output=json.loads(first_attrs['langfuse.observation.output'])
        self.assertEqual(first_output[0]['tool_calls'][0]['id'],'call_fixture')
        self.assertNotIn('tool_calls',json.dumps(json.loads(second_attrs['langfuse.observation.output'])))
        second_input=json.loads(second_attrs['langfuse.observation.input'])
        self.assertEqual([message['role'] for message in second_input],['user','assistant','tool'])
        self.assertEqual(second_input[2]['tool_call_id'],'call_fixture')
        self.assertIn('450 gallinas',json.loads(second_attrs['langfuse.observation.output'])[0]['content'])
        self.assertEqual(second_attrs['anita.io.limitation'],'realtime_provider_context_not_captured')
        self.assertNotIn(b'RAW_PRIVATE_SENTINEL',b''.join(runtime.payloads))
        self.assertEqual(repo.diagnostic['spans_ended'],len(spans))
        runtime.provider.shutdown()

    async def test_redactor_failure_and_timeout_preserve_only_native_technical_spans(self):
        for mode,program in (('failure','raise SystemExit(9)'),
                             ('timeout','import time;time.sleep(60)')):
            with self.subTest(mode=mode):
                runtime=Runtime()
                observation=ConversationObservation(str(uuid4()),replace(get_settings(),observability_enabled=True),runtime)
                observation.worker_command=(sys.executable,'-c',program)
                observation.projection_timeout=.1
                token=observation.activate()
                try:
                    observation.capture('turn',{'item_id':'item_private','role':'user',
                        'text':'PRIVATE_DIALOGUE_SENTINEL Zulma Perdomo','occurred_at':1})
                    with runtime.native.start_as_current_span('agent_turn') as parent:
                        parent_id=parent.get_span_context().span_id
                        generation=runtime.native.start_span('realtime_inference',start_time=2_000_000_000,
                            attributes={'gen_ai.response.id':'resp_failure','gen_ai.request.model':'gpt-realtime-2.1',
                                'gen_ai.usage.input_tokens':123,'gen_ai.usage.output_tokens':17,
                                'gen_ai.input.messages':'PRIVATE_INPUT_SENTINEL'})
                        tool=runtime.native.start_span('function_tool',start_time=3_000_000_000,
                            attributes={'gen_ai.tool.call.id':'call_failure','gen_ai.tool.name':'crear_persona',
                                'gen_ai.operation.name':'execute_tool',
                                'gen_ai.tool.call.arguments':'PRIVATE_ARGUMENT_SENTINEL'})
                        observation.tool('call_failure','create_person',{'first_name':'Zulma Perdomo'},
                            {'detalle':'PRIVATE_RESULT_SENTINEL'},'error','rejected')
                        tool.set_status(trace.Status(trace.StatusCode.ERROR,'PRIVATE_STATUS_SENTINEL'))
                        tool_id=tool.get_span_context().span_id;tool.end(end_time=4_000_000_000)
                        generation.set_status(trace.Status(trace.StatusCode.OK))
                        generation_id=generation.get_span_context().span_id
                        generation.end(end_time=5_000_000_000)
                    self.assertFalse(any(span.name in ('function_tool','realtime_inference') for span in runtime.spans()))
                    repo=Repository();await observation.close(repo)
                finally:
                    observation.deactivate(token)
                spans=runtime.spans()
                for span_id,start,end,status in ((generation_id,2_000_000_000,5_000_000_000,1),
                                                  (tool_id,3_000_000_000,4_000_000_000,2)):
                    matches=[span for span in spans if int.from_bytes(span.span_id,'big')==span_id]
                    self.assertEqual(len(matches),1)
                    span=matches[0]
                    self.assertEqual(span.start_time_unix_nano,start)
                    self.assertEqual(span.end_time_unix_nano,end)
                    self.assertEqual(int.from_bytes(span.parent_span_id,'big'),parent_id)
                    self.assertEqual(span.status.code,status)
                    self.assertEqual(span.status.message,'')
                    attrs=attributes(span)
                    self.assertNotIn('langfuse.observation.input',attrs)
                    self.assertNotIn('langfuse.observation.output',attrs)
                    self.assertEqual(attrs['anita.conversation_id'],observation.conversation_id)
                generation_attrs=attributes(next(span for span in spans if int.from_bytes(span.span_id,'big')==generation_id))
                self.assertEqual(generation_attrs['gen_ai.usage.input_tokens'],123)
                self.assertEqual(generation_attrs['gen_ai.usage.output_tokens'],17)
                self.assertEqual(repo.diagnostic['content'],'omitted')
                self.assertEqual(repo.diagnostic['export'],'degraded')
                self.assertIn('projection_failed_or_timeout',repo.diagnostic['codes'])
                self.assertEqual(repo.diagnostic['spans_ended'],len(spans))
                serialized=b''.join(runtime.payloads)
                for private in (b'PRIVATE_',b'Zulma',b'Perdomo'):
                    self.assertNotIn(private,serialized)
                for span in spans:
                    self.assertNotIn('langfuse.observation.input',attributes(span))
                    self.assertNotIn('langfuse.observation.output',attributes(span))
                runtime.provider.shutdown()

    async def test_ambiguous_generation_never_invents_tool_attribution(self):
        runtime=Runtime();observation=ConversationObservation(str(uuid4()),get_settings(),runtime)
        token=observation.activate()
        try:
            with runtime.native.start_as_current_span('agent_turn'):
                first=runtime.native.start_span('realtime_inference')
                second=runtime.native.start_span('realtime_inference')
                with runtime.native.start_as_current_span('function_tool',attributes={'gen_ai.tool.call.id':'call_ambiguous','gen_ai.tool.name':'crear_empresa'}):
                    observation.tool('call_ambiguous','create_company',{'name':'Finca Nubecita'},None,'incomplete','unknown')
                first.end();second.end()
            repo=Repository();await observation.close(repo)
        finally: observation.deactivate(token)
        generations=[attributes(span) for span in runtime.spans() if span.name=='realtime_inference']
        self.assertEqual(len(generations),2)
        self.assertTrue(all('tool_calls' not in span['langfuse.observation.output'] for span in generations))
        self.assertIn('native_association_missing',repo.diagnostic['codes'])
        runtime.provider.shutdown()

    async def test_native_overflow_is_bounded_and_explicit(self):
        runtime=Runtime();observation=ConversationObservation(str(uuid4()),get_settings(),runtime)
        observation.native.limit=2
        token=observation.activate()
        try:
            for _ in range(3):
                with runtime.native.start_as_current_span('realtime_inference'): pass
            self.assertEqual(len(observation.native.spans),2)
            self.assertFalse(observation.native.active)
            repo=Repository();await observation.close(repo)
        finally: observation.deactivate(token)
        self.assertEqual(repo.diagnostic['dropped'],1)
        self.assertEqual(repo.diagnostic['content'],'partial')
        self.assertIn('native_projection_limit',repo.diagnostic['codes'])
        self.assertEqual(len([span for span in runtime.spans() if span.name=='realtime_inference']),2)
        runtime.provider.shutdown()

    async def test_model_configuration_remains_span_without_a_generation(self):
        runtime=Runtime();observation=ConversationObservation(str(uuid4()),get_settings(),runtime)
        token=observation.activate()
        try:
            with runtime.native.start_as_current_span('configure_model',attributes={'gen_ai.request.model':'gpt-realtime-2.1'}): pass
            await observation.close(Repository())
        finally: observation.deactivate(token)
        configuration=next(span for span in runtime.spans() if span.name=='livekit.operation')
        self.assertEqual(attributes(configuration)['langfuse.observation.type'],'span')
        runtime.provider.shutdown()


class SelectiveRedactionTests(unittest.TestCase):
    def test_public_greeting_imperative_and_technical_result_are_readable(self):
        redactor=LocalRedactor()
        payload=[{'role':'user','text':'Hola Anita, soy Ana Prueba. Registre mi solicitud para 450 gallinas.'},
                 {'tool':'update_person','result':{'detalle':'Actualización verificada en Twenty.'}}]
        redactor.learn(payload);values=redactor.value(payload)
        self.assertIn('Hola Anita',values[0]['text'])
        self.assertNotIn('Ana Prueba',values[0]['text'])
        self.assertIn('Registre mi solicitud para 450 gallinas',values[0]['text'])
        self.assertEqual(values[1]['result']['detalle'],'Actualización verificada en Twenty.')

    def test_assistant_public_name_and_explicit_producer_name(self):
        assistant=LocalRedactor();assistant.learn({'role':'assistant','text':'Hola, soy Anita.'})
        self.assertEqual(assistant.text('Hola, soy Anita.'),'Hola, soy Anita.')
        user=LocalRedactor();user.learn({'role':'user','text':'soy Anita'})
        self.assertNotIn('Anita',user.text('soy Anita'))
        declared=LocalRedactor();declared.learn({'first_name':'Anita'})
        self.assertNotIn('Anita',declared.text('Gracias Anita, recibimos su solicitud.'))

    def test_numbers_null_fields_and_segment_failure_are_faithful(self):
        r=LocalRedactor();payload={'tool':'create_opportunity','arguments':{
            'name':'Cotizar alimento para 450 gallinas','amount':'25000000','currency':'COP','person_id':None,
            'email':None,'phone':'','requirement':'Consulta de alimento; coordenadas 6.25184, -75.56359. Mantener 450 gallinas.'}}
        r.learn(payload);result=r.value(payload)['arguments']
        self.assertEqual(result['name'],payload['arguments']['name'])
        self.assertEqual(result['amount'],'25000000');self.assertIsNone(result['person_id'])
        self.assertEqual(result['phone'],'');self.assertIsNone(result['email'])
        self.assertIn('450 gallinas',result['requirement']);self.assertNotIn('6.25184',result['requirement'])
        r.learn({'first_name':'Anita'})
        self.assertNotIn('Anita',r.text('Gracias Anita, recibimos su solicitud.'))


if __name__=='__main__': unittest.main()
