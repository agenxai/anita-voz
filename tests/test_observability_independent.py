"""Verificación independiente de los canales completos del protobuf exportado."""

import unittest
import json
import subprocess
import sys
from pathlib import Path
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import Status, StatusCode, TraceState

from anita.integrations.langfuse import safe_payload, BoundedHTTPExporter
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.sdk.trace.export import SpanExportResult
from anita.observability.redaction import LocalRedactor


class WholePayloadIndependentTests(unittest.TestCase):
    def test_sensitive_auxiliary_channels_never_leave_exporter(self):
        sentinel = "IDENTIDAD_PRIVADA_ZULMA"
        memory = InMemorySpanExporter()
        provider = TracerProvider(resource=Resource({"private": sentinel}, schema_url="https://" + sentinel))
        provider.add_span_processor(SimpleSpanProcessor(memory))
        tracer = provider.get_tracer("livekit-agents", sentinel, schema_url="https://scope/" + sentinel)
        parent = trace.NonRecordingSpan(trace.SpanContext(
            trace_id=123, span_id=456, is_remote=True,
            trace_flags=trace.TraceFlags(1), trace_state=TraceState([("identity", sentinel)])))
        cid=str(uuid4())
        with tracer.start_as_current_span(sentinel, context=trace.set_span_in_context(parent),links=[trace.Link(parent.get_span_context(),{"private":sentinel})]) as span:
            span.set_attributes({"anita.conversation_id": cid,
                "langfuse.session.id": str(uuid4()),
                "gen_ai.request.model": sentinel, "gen_ai.provider.name": sentinel,
                "lk." + sentinel + ".duration": 1.0, "gen_ai.usage." + sentinel: 1,
                "lk.pii.input": sentinel})
            span.add_event(sentinel, {"private": sentinel})
            span.set_status(Status(StatusCode.ERROR, sentinel))
        payload = safe_payload(memory.get_finished_spans())
        self.assertNotIn(sentinel.encode(), payload)
        request=ExportTraceServiceRequest.FromString(payload)
        retained=[span for resource in request.resource_spans for scope in resource.scope_spans for span in scope.spans]
        self.assertEqual(len(retained),1)
        exported=retained[0]
        self.assertEqual(next(a.value.string_value for a in exported.attributes if a.key=='anita.conversation_id'),cid)
        self.assertEqual(exported.trace_state,'')
        self.assertFalse(exported.events);self.assertFalse(exported.links)
        self.assertEqual(exported.status.message,'')
        for resource in request.resource_spans:
            self.assertEqual(resource.schema_url,'');self.assertFalse(resource.resource.attributes)
            for scope in resource.scope_spans:
                self.assertEqual(scope.schema_url,'');self.assertEqual(scope.scope.name,'')
                self.assertEqual(scope.scope.version,'');self.assertFalse(scope.scope.attributes)
        provider.shutdown()


class HTTPDeadlineIndependentTests(unittest.TestCase):
    def setUp(self):
        self.memory=InMemorySpanExporter()
        self.provider=TracerProvider()
        self.provider.add_span_processor(SimpleSpanProcessor(self.memory))
        with self.provider.get_tracer('anita.observability').start_as_current_span('anita.conversation') as span:
            span.set_attribute('anita.conversation_id',str(uuid4()))

    def tearDown(self):
        self.provider.shutdown()

    def exercise(self,status,drip=False):
        requests=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_POST(self):
                requests.append(self.rfile.read(int(self.headers['Content-Length'])))
                try:
                    if drip:
                        # A socket inactivity timeout alone resets on every byte.
                        for byte in b'HTTP/1.1 200 OK\r\nContent-Length: 0\r\n\r\n':
                            self.wfile.write(bytes([byte]));self.wfile.flush();time.sleep(.05)
                    else:
                        self.send_response(status);self.send_header('Content-Length','0');self.end_headers()
                except (BrokenPipeError,ConnectionResetError): pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        exporter=BoundedHTTPExporter(f'http://127.0.0.1:{server.server_port}','pk-fixture','sk-fixture',timeout=.25)
        start=time.monotonic()
        try:
            result=exporter.export(self.memory.get_finished_spans())
            elapsed=time.monotonic()-start
        finally:
            exporter.shutdown();server.shutdown();server.server_close();thread.join(1)
        self.assertEqual(result,SpanExportResult.FAILURE)
        self.assertEqual(len(requests),1)
        return elapsed

    def test_401_429_500_do_not_retry(self):
        for status in (401,429,500):
            with self.subTest(status=status):
                self.assertLess(self.exercise(status),.75)

    def test_trickling_headers_obey_total_deadline(self):
        self.assertLess(self.exercise(200,drip=True),.75)


class SpanishPrivacyIndependentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import spacy
        cls.nlp = spacy.load('es_core_news_sm', disable=['parser','lemmatizer','attribute_ruler'])

    def test_identity_before_tools_and_repeated_by_assistant(self):
        redactor = LocalRedactor(self.nlp)
        turns = [
            'Me llamo Zulma Perdomo y vengo de la finca La Nubecita. Necesito cotizar alimento para 450 gallinas.',
            'Gracias, Zulma. Voy a revisar su solicitud de La Nubecita.',
            'Soy el productor juanes, de finca almería.',
        ]
        for turn in turns:
            redactor.learn(turn)
        result = ' '.join(redactor.text(turn) for turn in turns).casefold()
        for private in ('zulma', 'perdomo', 'nubecita', 'juanes', 'almería'):
            self.assertNotIn(private, result)

    def test_dictated_phone_and_email_withhold_entire_contact(self):
        redactor = LocalRedactor(self.nlp)
        for text, private in [
            ('Mi celular es trescientos veinte, quinientos treinta y seis, setenta y dos, ochenta y nueve.',
             ('trescientos', 'quinientos', 'setenta', 'ochenta')),
            ('Mi correo es juanes arroba correo punto com.', ('juanes', 'arroba', 'punto com')),
        ]:
            redactor.learn(text)
            result = redactor.text(text).casefold()
            for value in private:
                self.assertNotIn(value, result)

    def test_unknown_structure_does_not_export_identifying_keys(self):
        redactor=LocalRedactor(self.nlp)
        payload={'result':{'ZULMA_PRIVATE_SENTRY':'cantidad de gallinas',
                           'unrecognized_metadata':{'persona_en_la_clave':'contenido'}}}
        redactor.learn(payload)
        encoded=json.dumps(redactor.value(payload))
        self.assertNotIn('ZULMA_PRIVATE_SENTRY',encoded)
        self.assertGreater(redactor.omitted,0)

    def test_lowercase_dotted_contact_and_precise_coordinates(self):
        from types import SimpleNamespace
        redactor=LocalRedactor(lambda text:SimpleNamespace(ents=[]))
        fixtures=[('le habla juanes perdomo desde almería',('juanes','perdomo','almería')),
            ('el número es 300.123.45.67',('300.123.45.67',)),
            ('coordenadas 6.25184, -75.56359',('6.25184','75.56359'))]
        for text,private in fixtures:
            redactor.learn(text)
            result=redactor.text(text).casefold()
            for value in private:self.assertNotIn(value,result)

    def test_brackets_are_not_a_pii_bypass_and_omissions_are_counted(self):
        from types import SimpleNamespace
        from copy import deepcopy
        from anita.observability.redaction import OMITTED
        redactor=LocalRedactor(lambda text:SimpleNamespace(ents=[]))
        redactor.learn({'name':'Zulma Perdomo'})
        self.assertNotIn('ZULMA',redactor.text('[ZULMA PERDOMO]'))
        self.assertEqual(redactor.text('[IDENTIDAD DESCONOCIDA]'),OMITTED)
        original={'role':'arbitrary','id':'invalid','first_name':'not learned','status':'arbitrary','stage':'arbitrary'}
        copy=deepcopy(original);before=redactor.omitted
        result=redactor.value(original)
        self.assertTrue(all(v==OMITTED for v in result.values()))
        self.assertEqual(redactor.omitted-before,5);self.assertEqual(original,copy)
        before=redactor.omitted
        self.assertEqual(len(redactor.value(['hola']*102)),100)
        self.assertEqual(redactor.omitted-before,2)
        before=redactor.omitted;redactor.value({f'unknown_{i}':1 for i in range(103)})
        self.assertEqual(redactor.omitted-before,103)
        redactor=LocalRedactor(lambda text:SimpleNamespace(ents=[]))
        redactor.learn({'first_name':'Anita','text':'Gracias Anita, recibimos su solicitud.'})
        self.assertNotIn('Anita',redactor.text('Gracias Anita, recibimos su solicitud.'))

    def test_full_projection_preserves_technical_fields_and_useful_dialogue(self):
        snapshot = [
            {'item_id':'item_fixture1','role':'assistant','text':'Hola, soy Anita. ¿En qué le puedo ayudar hoy?',
             'source':'conversation_item_added','playback':'uncertain'},
            {'item_id':'item_fixture2','role':'user','text':'Me llamo Zulma Perdomo y vengo de la finca La Nubecita. Necesito cotizar alimento para 450 gallinas.',
             'source':'conversation_item_added','playback':'not_applicable'},
            {'tool':'create_person','status':'done','business_outcome':'observed_result',
             'arguments':{'first_name':'Zulma','last_name':'Perdomo','company_id':'11111111-1111-4111-8111-111111111111'},
             'result':{'tipo':'person','registro':{'id':'22222222-2222-4222-8222-222222222222','name':'Zulma Perdomo'}}},
            {'tool':'update_person','status':'done','business_outcome':'observed_result',
             'arguments':{'person_id':'22222222-2222-4222-8222-222222222222','phone':'+573001234567'},
             'result':{'tipo':'person','estado':'actualizado'}},
        ]
        process = subprocess.run([sys.executable,'-m','anita.observability.worker'],
            input=json.dumps(snapshot).encode(),capture_output=True,timeout=5,
            cwd=Path(__file__).resolve().parents[1],check=True)
        values=json.loads(process.stdout)['values']
        self.assertEqual(values[0]['role'],'assistant')
        self.assertEqual(values[1]['role'],'user')
        self.assertEqual(values[2]['tool'],'create_person')
        self.assertEqual(values[3]['tool'],'update_person')
        self.assertEqual(values[2]['result']['tipo'],'person')
        self.assertEqual(values[2]['status'],'done')
        self.assertIn('450',values[1]['text'])
        self.assertIn('gallinas',values[1]['text'])
        result=json.dumps(values,ensure_ascii=False).casefold()
        for private in ('zulma','perdomo','nubecita','573001234567'):
            self.assertNotIn(private,result)


if __name__ == "__main__":
    unittest.main()


class TraceReadabilityIndependentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import spacy
        cls.nlp = spacy.load('es_core_news_sm', disable=['parser','lemmatizer','attribute_ruler'])

    def test_conversation_remains_readable_around_private_entities(self):
        redactor = LocalRedactor(self.nlp)
        texts = [
            'Hola, soy Anita, su asistente virtual de Grupo BIOS. ¿En qué le puedo ayudar hoy?',
            'Me llamo Zulma Perdomo y vengo de la finca La Nubecita. Necesito cotizar alimento para 450 gallinas. Por ahora no deseo dar correo ni teléfono.',
            'Mi celular es +57 300.123.45.67 y mi correo es zulma.perdomo@example.com. Prefiero recibir una cotización para 450 gallinas.',
            'Desde ayer tengo 450 gallinas y necesito alimento de postura.',
        ]
        for text in texts: redactor.learn(text)
        clean = [redactor.text(text) for text in texts]
        self.assertEqual(clean[0], texts[0])
        self.assertIn('Necesito cotizar alimento para 450 gallinas', clean[1])
        self.assertIn('no deseo dar correo ni teléfono', clean[1])
        self.assertIn('Prefiero recibir una cotización para 450 gallinas', clean[2])
        self.assertIn('450 gallinas', clean[3])
        joined = json.dumps(clean, ensure_ascii=False).casefold()
        for private in ('zulma', 'perdomo', 'nubecita', '300.123', 'example.com'):
            self.assertNotIn(private, joined)
        self.assertNotIn('[contenido omitido]', joined)

    def test_null_empty_and_non_person_title_keep_original_meaning(self):
        redactor = LocalRedactor(self.nlp)
        payload = {'tool':'create_opportunity', 'arguments': {
            'name':'Cotizar alimento para 450 gallinas', 'email':None,
            'phone':'', 'amount':0, 'currency':'COP', 'company_id':None}}
        redactor.learn(payload)
        clean = redactor.value(payload)['arguments']
        self.assertEqual(clean['name'], payload['arguments']['name'])
        self.assertIsNone(clean['email'])
        self.assertEqual(clean['phone'], '')
        self.assertEqual(clean['amount'], 0)
        self.assertIsNone(clean['company_id'])

    def test_late_structured_identity_masks_earlier_conversation(self):
        redactor = LocalRedactor(self.nlp)
        earlier = 'Recibimos su solicitud, Zulma, para 450 gallinas de postura.'
        redactor.learn(earlier)
        redactor.learn({'first_name':'Zulma','last_name':'Perdomo'})
        cleaned = redactor.text(earlier)
        self.assertNotIn('Zulma', cleaned)
        self.assertIn('450 gallinas de postura', cleaned)
