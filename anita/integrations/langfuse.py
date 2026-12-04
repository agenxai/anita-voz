"""Transporte OTLP sin reintentos: allowlist final cubre todo el protobuf HTTP."""
import base64
import asyncio
import aiohttp
import re
import json
import threading
import time
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.proto.common.v1.common_pb2 import KeyValue, AnyValue
from opentelemetry.exporter.otlp.proto.common.trace_encoder import encode_spans
from opentelemetry.sdk.trace.export import SpanExporter, SpanExportResult

# String values are validated by field, never accepted by prefix alone.
NUMERIC = {'gen_ai.usage.input_tokens','gen_ai.usage.output_tokens',
    'gen_ai.usage.cache_read.input_tokens','gen_ai.usage.cache_write.input_tokens',
    'gen_ai.usage.reasoning.output_tokens','gen_ai.usage.text.input_tokens',
    'gen_ai.usage.text.output_tokens','gen_ai.usage.text.cache_read.input_tokens',
    'gen_ai.usage.audio.input_tokens','gen_ai.usage.audio.output_tokens',
    'gen_ai.usage.audio.cache_read.input_tokens','gen_ai.usage.image.input_tokens',
    'gen_ai.usage.image.cache_read.input_tokens','lk.response.ttft','lk.response.ttfb',
    'anita.interrupted','anita.revision','gen_ai.response.time_to_first_chunk'}
# Langfuse sums every GenAI usage category. Modalities/reasoning/cache-write
# are subsets, so retain them as ordinary technical metadata instead.
USAGE_DETAILS={key:'anita.usage.'+key.removeprefix('gen_ai.usage.') for key in NUMERIC
    if key.startswith('gen_ai.usage.') and key not in ('gen_ai.usage.input_tokens','gen_ai.usage.output_tokens','gen_ai.usage.cache_read.input_tokens')}
NUMERIC=(NUMERIC-set(USAGE_DETAILS))|set(USAGE_DETAILS.values())
TOOLS={'search_companies','search_people','create_company','create_person','create_opportunity',
       'update_company','update_person','update_opportunity'}
VALUES={'gen_ai.system':{'openai'},'gen_ai.provider.name':{'openai'},
    'gen_ai.operation.name':{'generate_content','chat','execute_tool'},
    'langfuse.observation.type':{'span','tool','generation','agent'},
    'anita.role':{'user','assistant'},'anita.capture':{'unknown','partial'},'langfuse.trace.metadata.capture':{'unknown','partial'},
    'anita.playback':{'uncertain','not_applicable'},'anita.tool':TOOLS,
    'anita.status':{'running','done','error','cancelled','incomplete'},
    'anita.business_outcome':{'observed_result','unknown','rejected'},
    'anita.io.source':{'observed_conversation'},'anita.io.limitation':{'realtime_provider_context_not_captured'},'anita.source':{'redacted_projection'},'anita.policy_version':{'1','2'},
    'langfuse.trace.metadata.voice_provider':{'openai','elevenlabs'},
    'langfuse.trace.metadata.tts_model':{'eleven_flash_v2_5'},
    'anita.tts.provider':{'elevenlabs'},'anita.tts.model':{'eleven_flash_v2_5'},
    'anita.tts.error':{'http_401','http_403','http_429','http_other','timeout','synthesis_failed'},
    'langfuse.trace.name':{'anita.conversation'}}


def allowed_string(key,value):
    if key in ('langfuse.session.id','anita.conversation_id','langfuse.trace.metadata.conversation_id'):
        return bool(re.fullmatch(r'[0-9a-f-]{36}',value))
    if key in ('anita.item_id','anita.call_id','gen_ai.tool.call.id'):
        return bool(re.fullmatch(r'(?:item|call|msg|fnc|hist)[A-Za-z0-9_-]{1,120}|[0-9a-f-]{36}',value))
    if key=='langfuse.trace.metadata.voice':
        return value in {'marin','alloy','ash','ballad','coral','echo','sage','shimmer','verse','cedar'} or bool(re.fullmatch(r'[A-Za-z0-9]{20,64}',value))
    if key=='langfuse.trace.metadata.code_revision':
        return value=='unknown' or bool(re.fullmatch(r'[a-f0-9]{7,40}',value))
    if key=='langfuse.trace.metadata.policy_version': return value in ('1','2')
    if key=='langfuse.environment': return value=='development'
    if key=='gen_ai.tool.name':
        return value in {'buscar_empresa','buscar_persona','crear_empresa','crear_persona','crear_oportunidad','actualizar_empresa','actualizar_persona','actualizar_oportunidad'}
    if key=='langfuse.observation.completion_start_time':
        return bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:\+00:00|Z)',value))
    if key=='gen_ai.response.id': return bool(re.fullmatch(r'resp_[A-Za-z0-9_-]{1,120}',value))
    if key=='gen_ai.conversation.id':
        return bool(re.fullmatch(r'[0-9a-f-]{36}|(?:conv|chat|sess)_[A-Za-z0-9_-]{1,120}',value))
    if key in ('gen_ai.request.model','gen_ai.response.model'):
        return bool(re.fullmatch(r'gpt-realtime(?:-2\.1)?(?:-\d{4}-\d{2}-\d{2})?',value))
    return value in VALUES.get(key,set())
TECHNICAL = {'gen_ai.system','gen_ai.operation.name','gen_ai.request.model','gen_ai.response.model',
             'gen_ai.provider.name','gen_ai.response.id','langfuse.observation.type','langfuse.session.id','anita.conversation_id',
             'anita.item_id','anita.call_id','anita.policy_version','langfuse.trace.metadata.capture','anita.capture','anita.playback',
             'anita.io.source','anita.io.limitation','anita.role','anita.tool','anita.status','anita.business_outcome','anita.source',
             'langfuse.trace.name','langfuse.observation.completion_start_time','gen_ai.conversation.id','gen_ai.tool.call.id','gen_ai.tool.name','langfuse.trace.metadata.conversation_id','langfuse.trace.metadata.policy_version','langfuse.trace.metadata.code_revision','langfuse.environment'}
TECHNICAL |= {'langfuse.trace.metadata.voice_provider','langfuse.trace.metadata.voice',
    'langfuse.trace.metadata.tts_model','anita.tts.provider','anita.tts.model','anita.tts.error'}
NAMES = {'anita.tts','anita.conversation','anita.dialogue_item','anita.tool_projection','agent_session',
         'realtime_inference','function_tool','agent_turn','user_turn','agent_speaking','user_speaking',
         'llm_node','realtime_metrics','realtime_model','session','agent_activity','generate_reply','tool_call'}


def safe_payload(spans, authorized_users=None):
    """Build fresh protobuf and remove resource/scope/event/link/status channels."""
    spans=[span for span in spans if span.instrumentation_scope and span.instrumentation_scope.name in ('livekit-agents','anita.observability')]
    request = encode_spans(spans)
    retained=[]
    for resource_spans in request.resource_spans:
        resource_spans.resource.Clear()
        resource_spans.schema_url=""
        for scope_spans in resource_spans.scope_spans:
            own_projection=scope_spans.scope.name=='anita.observability'
            scope_spans.scope.Clear()
            scope_spans.schema_url=""
            for span in scope_spans.spans:
                attrs={a.key:a for a in span.attributes}
                if 'anita.export_allowed' in attrs and not attrs['anita.export_allowed'].value.bool_value: continue
                if attrs.get('anita.deferred') and attrs['anita.deferred'].value.bool_value: continue
                cid=attrs.get('anita.conversation_id')
                if cid is None or not re.fullmatch(r'[0-9a-f-]{36}',cid.value.string_value):
                    continue
                # SDK-created names may include tool names or labels; normalize all unknowns.
                span.name = span.name if span.name in NAMES else 'livekit.operation'
                span.trace_state=''
                span.ClearField('events');span.ClearField('links');span.status.ClearField('message')
                keep=[]
                for key,attr in attrs.items():
                    if key in USAGE_DETAILS:
                        key=USAGE_DETAILS[key]
                        attr.key=key
                    value=attr.value
                    if key in ('langfuse.observation.input','langfuse.observation.output'):
                        # Only own projection, already marked by our trusted origin.
                        if own_projection and span.name in ('anita.conversation','realtime_inference','function_tool','anita.dialogue_item','anita.tool_projection') and attrs.get('anita.source') and attrs['anita.source'].value.string_value=='redacted_projection':
                            keep.append(attr)
                    elif key in TECHNICAL and value.WhichOneof('value')=='string_value' and allowed_string(key,value.string_value):
                        keep.append(attr)
                    elif key in NUMERIC and value.WhichOneof('value') in ('int_value','double_value','bool_value'):
                        if not (('ttft' in key or 'ttfb' in key or key=='gen_ai.response.time_to_first_chunk') and (value.int_value<0 or value.double_value<0)):
                            keep.append(attr)
                # Ignore span-supplied identity; only the registered CID authority wins.
                from anita.phone import normalize_phone
                user=normalize_phone((authorized_users or {}).get(cid.value.string_value))
                if user: keep.append(KeyValue(key='user.id',value=AnyValue(string_value=user)))
                # Model/configuration metadata must not manufacture a generation.
                if span.name not in ('realtime_inference','function_tool'):
                    keep=[attr for attr in keep if attr.key!='langfuse.observation.type']
                    keep.append(KeyValue(key='langfuse.observation.type',value=AnyValue(
                        string_value='agent' if span.name=='anita.conversation' else 'span')))
                # Langfuse 4.90 mirrors every OTLP attribute into metadata.attributes,
                # including user.id. Override that catch-all with our own technical
                # projection AFTER sanitizing; never reuse incoming metadata/IO.
                technical={}
                for attr in keep:
                    if attr.key not in TECHNICAL | NUMERIC or '.metadata' in attr.key:
                        continue
                    kind=attr.value.WhichOneof('value')
                    value=getattr(attr.value,kind) if kind else ''
                    technical[attr.key]=str(value).lower() if isinstance(value,bool) else str(value)
                keep.append(KeyValue(key='langfuse.observation.metadata',value=AnyValue(
                    string_value=json.dumps({'attributes':technical},separators=(',',':')))))
                span.ClearField('attributes');span.attributes.extend(keep)
                retained.append(span)
            scope_spans.ClearField('spans');scope_spans.spans.extend(retained)
            retained=[]
    return request.SerializeToString()


class BoundedHTTPExporter(SpanExporter):
    MAX_BYTES=2*1024*1024

    def __init__(self, base_url, public_key, secret_key, timeout=2, sender=None, require_registration=False):
        self.endpoint=base_url.rstrip('/')+'/api/public/otel/v1/traces'
        self.auth='Basic '+base64.b64encode(f'{public_key}:{secret_key}'.encode()).decode()
        self.timeout=timeout
        self.sender=sender
        self.accepted=0
        self.failed=0
        self.closed=False
        self.require_registration=require_registration
        self.lock=threading.Lock()
        self.sessions={}

    def register(self, cid, *, user_id=None):
        with self.lock:
            if len(self.sessions)<1024:
                from anita.phone import normalize_phone
                self.sessions[cid]={'user_id':normalize_phone(user_id),'accepted':0,'failed':0,'suppressed':0,'deadline':None}

    def counts(self,cid):
        with self.lock:
            return {k:v for k,v in self.sessions.get(cid,{}).items() if k not in ('deadline','user_id')}

    def closing(self,cid,deadline):
        with self.lock:
            if cid in self.sessions: self.sessions[cid]['deadline']=deadline

    def expire(self,cid): self.closing(cid,time.monotonic())

    def expire_all(self):
        # Registered after the SDK's atexit handler: queued batches are discarded
        # before its shutdown drain. At most the current HTTP request remains (2s).
        self.closed=True

    def forget(self,cid):
        with self.lock: self.sessions.pop(cid,None)

    def _remaining(self,cid):
        with self.lock:
            entry=self.sessions.get(cid)
            if self.closed or (entry is None and self.require_registration): return 0
            if entry and entry['deadline'] is not None:
                return max(0,min(self.timeout,entry['deadline']-time.monotonic()))
            return self.timeout

    async def _send(self,payload,timeout):
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout),trust_env=False) as client:
            async with client.post(self.endpoint,data=payload,headers={
                'Content-Type':'application/x-protobuf','Authorization':self.auth,
                'x-langfuse-ingestion-version':'4'},allow_redirects=False) as response:
                if response.status not in (200,202,204): raise ValueError('http_rejected')
                await response.content.read(65537)

    def _record(self,cid,count,state):
        with self.lock:
            if state=='accepted': self.accepted+=count
            elif state=='failed': self.failed+=count
            if cid in self.sessions: self.sessions[cid][state]+=count

    @staticmethod
    def _request(spans):
        request=ExportTraceServiceRequest()
        request.resource_spans.add().scope_spans.add().spans.extend(spans)
        return request.SerializeToString()

    def export(self, spans):
        if self.closed: return SpanExportResult.FAILURE
        eligible=[];suppressed=False
        for span in spans:
            cid=(span.attributes or {}).get('anita.conversation_id')
            if self._remaining(cid)>0: eligible.append(span)
            else:
                self._record(cid,1,'suppressed');suppressed=True
        if not eligible: return SpanExportResult.FAILURE
        # Sanitize once, then split by CID and actual encoded size. Grouping avoids
        # shortening another active conversation's timeout to a closing CID's budget.
        try:
            with self.lock:
                users={cid:entry.get('user_id') for cid,entry in self.sessions.items()}
            request=ExportTraceServiceRequest.FromString(safe_payload(eligible,users))
            groups={}
            for resource in request.resource_spans:
                for scope in resource.scope_spans:
                    for span in scope.spans:
                        cid=next(a.value.string_value for a in span.attributes if a.key=='anita.conversation_id')
                        groups.setdefault(cid,[]).append(span)
            failed=suppressed
            for cid,items in groups.items():
                chunks=[];chunk=[]
                for span in items:
                    if len(self._request(chunk+[span]))>self.MAX_BYTES:
                        if chunk: chunks.append(chunk);chunk=[]
                        if len(self._request([span]))>self.MAX_BYTES:
                            self._record(cid,1,'failed');failed=True;continue
                    chunk.append(span)
                if chunk: chunks.append(chunk)
                for chunk in chunks:
                    remaining=self._remaining(cid)
                    if remaining<=0:
                        self._record(cid,len(chunk),'suppressed');failed=True;continue
                    try:
                        payload=self._request(chunk)
                        if self.sender: self.sender(payload)
                        else: asyncio.run(self._send(payload,remaining))
                        self._record(cid,len(chunk),'accepted')
                    except Exception:
                        self._record(cid,len(chunk),'failed');failed=True
            return SpanExportResult.FAILURE if failed else SpanExportResult.SUCCESS
        except Exception:
            return SpanExportResult.FAILURE

    def shutdown(self): self.expire_all()
