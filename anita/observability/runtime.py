"""Runtime único por proceso, identidad context-local y exportación best effort."""
import asyncio
import atexit
import sys
from contextvars import ContextVar
import json
import hashlib
import logging
import os
import re
import threading
import weakref
import time
from urllib.parse import urlparse
from opentelemetry import context, trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider, SpanProcessor
from opentelemetry.sdk.trace.id_generator import RandomIdGenerator
from anita.integrations.langfuse import BoundedHTTPExporter

CURRENT = ContextVar('anita_observation', default=None)
PROJECTION_ID = ContextVar('anita_projection_span_id', default=None)


class ProjectionIdGenerator(RandomIdGenerator):
    def generate_span_id(self):
        return PROJECTION_ID.get() or super().generate_span_id()

_runtime = None
_observations=weakref.WeakValueDictionary()
_roots=weakref.WeakValueDictionary()
logger=logging.getLogger(__name__)
_lock = threading.Lock()


def resolve_observation(parent_context=None, *, projection=False):
    current=CURRENT.get()
    parent=trace.get_current_span(parent_context).get_span_context()
    inherited=_roots.get(parent.trace_id) if parent.is_valid else None
    if current is not None:
        if not current.runtime or (current.closed and not projection): return None
        if inherited is not None and inherited is not current: return None
        if parent.is_valid and current.root and parent.trace_id!=current.root.get_span_context().trace_id: return None
        return current
    if inherited and inherited.runtime and (not inherited.closed or projection): return inherited
    return None


class CorrelationProcessor(SpanProcessor):
    def on_start(self, span, parent_context=None):
        observation=resolve_observation(parent_context,projection=PROJECTION_ID.get() is not None)
        span.set_attribute('anita.export_allowed',bool(observation))
        if observation:
            span.set_attributes({'anita.conversation_id':observation.conversation_id,
                'langfuse.session.id':observation.conversation_id,'anita.policy_version':'1'})
        else: logger.debug('observability_span_without_identity')

    def on_end(self, span):
        if (span.attributes or {}).get('anita.export_allowed') is False: return
        cid=(span.attributes or {}).get('anita.conversation_id')
        observation=_observations.get(cid)
        if observation: observation.ended_spans+=1
    def shutdown(self): pass
    def force_flush(self, timeout_millis=30000): return True


class Runtime:
    def __init__(self, settings, exporter=None):
        from langfuse import Langfuse
        from livekit.agents.telemetry import set_tracer_provider
        self.provider=TracerProvider(resource=Resource({'service.name':'anita-voz'}),id_generator=ProjectionIdGenerator())
        self.provider.add_span_processor(CorrelationProcessor())
        self.exporter=exporter or BoundedHTTPExporter(settings.langfuse_base_url,
            settings.langfuse_public_key,settings.langfuse_secret_key,timeout=2)
        self.exporter.require_registration=True
        self.client=Langfuse(public_key=settings.langfuse_public_key,
            secret_key=settings.langfuse_secret_key,base_url=settings.langfuse_base_url,
            tracer_provider=self.provider,span_exporter=self.exporter,
            timeout=2,flush_at=64,flush_interval=1,environment='development',
            should_export_span=lambda span:(span.attributes or {}).get('anita.export_allowed') is True and bool(span.instrumentation_scope and span.instrumentation_scope.name in ('livekit-agents','anita.observability')))
        set_tracer_provider(self.provider,allow_pii=False)
        atexit.register(self.exporter.expire_all)
        self.tracer=self.provider.get_tracer('anita.observability','1')
        self.active_projections=0
        self.max_projections=2
        self.configuration=(settings.langfuse_base_url,settings.langfuse_public_key,settings.langfuse_project_id)



def get_runtime(settings):
    global _runtime
    if not settings.observability_enabled:
        return None,'disabled'
    try: parsed=urlparse(settings.langfuse_base_url)
    except (ValueError,TypeError): return None,'configuration_invalid'
    if (not settings.langfuse_public_key or not settings.langfuse_secret_key or
        parsed.scheme!='http' or parsed.hostname not in ('localhost','127.0.0.1') or
        parsed.username or parsed.password or parsed.query or parsed.fragment):
        return None,'configuration_invalid'
    try:
        with _lock:
            if _runtime is None:
                _runtime=Runtime(settings)
            elif _runtime.configuration!=(settings.langfuse_base_url,settings.langfuse_public_key,settings.langfuse_project_id):
                return None,'configuration_changed'
        return _runtime,None
    except Exception:
        return None,'initialization_failed'


class ConversationObservation:
    def __init__(self, conversation_id, settings, runtime=None, clock=None):
        self.conversation_id=conversation_id
        self.clock=clock or time.monotonic
        self.runtime,self.error=(runtime,None) if runtime else get_runtime(settings)
        self.project=settings.langfuse_project_id
        self.limit=128
        self.items={}
        self.tools={}
        self.dropped=0
        self.root=None
        self.closed=False
        self._close_task=None
        self.ended_spans=0
        self.projected_count=0
        self.close_timeout=5
        self.projection_timeout=3
        self.worker_command=(sys.executable,'-m','anita.observability.worker')
        _observations[conversation_id]=self
        self.diagnostic={'enabled':settings.observability_enabled,'session_id':conversation_id,
            'policy_version':'1','export':'disabled' if not settings.observability_enabled else 'unverified',
            'content':'pending' if self.runtime else 'omitted','codes':[]}
        if self.error and self.error!='disabled':
            self.diagnostic.update(export='degraded',codes=[self.error])
        if self.runtime:
            self.runtime.exporter.register(conversation_id)
            token=CURRENT.set(self)
            try:
                revision=os.getenv('ANITA_CODE_REVISION','')
                revision=revision if re.fullmatch(r'[a-f0-9]{7,40}',revision) else 'unknown'
                self.root=self.runtime.tracer.start_span('anita.conversation',context=context.Context(),attributes={
                    'langfuse.trace.metadata.conversation_id':conversation_id,
                    'langfuse.trace.metadata.policy_version':'1',
                    'langfuse.trace.metadata.code_revision':revision,
                    'langfuse.environment':'development','langfuse.trace.name':'anita.conversation'})
            finally: CURRENT.reset(token)
            _roots[self.root.get_span_context().trace_id]=self
            self.diagnostic['trace_id']=trace.format_trace_id(self.root.get_span_context().trace_id)
            if self.project: self.diagnostic['project_id']=self.project

    def activate(self):
        token=CURRENT.set(self)
        otel=context.attach(trace.set_span_in_context(self.root,context.Context())) if self.root else None
        return token,otel

    def deactivate(self, tokens):
        token,otel=tokens
        if otel is not None: context.detach(otel)
        CURRENT.reset(token)

    def capture(self,kind,payload):
        if not self.runtime or self.closed: return
        if kind=='tool':
            key=payload.get('tool_call_id')
            if not key: return
            if key not in self.tools and len(self.items)+len(self.tools)>=self.limit:
                self.dropped+=1;return
            target=self.tools.setdefault(key,{'tool':'unknown','status':'running','business_outcome':'unknown'})
            phases=target.setdefault('phases',[])
            phase={k:payload[k] for k in ('status','started_at','ended_at') if k in payload}
            if phase and phase not in phases:
                if len(phases)<8: phases.append(phase)
                else: self.dropped+=1
            if 'arguments' not in target:
                target['status']=payload.get('status',target['status'])
            for field in ('started_at','ended_at'):
                if isinstance(payload.get(field),(float,int)): target[field]=payload[field]
            return
        if kind!='turn' or not payload.get('item_id'): return
        key=payload['item_id']
        if key not in self.items and len(self.items)+len(self.tools)>=self.limit:
            self.dropped+=1;return
        try:
            encoded=json.dumps(payload,ensure_ascii=False)
            if len(encoded)>40000: self.dropped+=1;return
            self.items[key]=json.loads(encoded)
            self.items[key]['revision']=hashlib.sha256(encoded.encode()).hexdigest()[:16]
        except Exception: self.dropped+=1

    def tool(self, call_id, method, arguments, result, status, outcome):
        if not self.runtime or self.closed or not isinstance(call_id,str): return
        if call_id not in self.tools and len(self.items)+len(self.tools)>=self.limit:
            self.dropped+=1;return
        payload={'tool':method,'arguments':arguments,'result':result,
            'status':status,'business_outcome':outcome}
        encoded=json.dumps(payload,ensure_ascii=False)
        if len(encoded)>40000: self.dropped+=1;return
        self.tools[call_id]={**self.tools.get(call_id,{}),**json.loads(encoded)}

    async def _project(self, deadline):
        import sys
        items=list(self.items.items())
        tools=list(self.tools.items())
        snapshot=items+tools
        raw=json.dumps([p for _,p in snapshot],ensure_ascii=False).encode()
        if len(raw)>6*1024*1024: raise ValueError('projection_limit')
        process=await asyncio.create_subprocess_exec(*self.worker_command,
            stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
        try:
            output,_=await asyncio.wait_for(process.communicate(raw),max(.01,deadline-self.clock()))
            if process.returncode or len(output)>6*1024*1024: raise ValueError('redactor_failed')
            result=json.loads(output)
            if len(result['values'])!=len(snapshot): raise ValueError('redactor_protocol')
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        for (identifier,payload),clean in zip(snapshot,result['values']):
            if self.clock() >= deadline: raise TimeoutError('projection_deadline')
            is_tool='tool' in payload
            attributes={'anita.conversation_id':self.conversation_id,
                'langfuse.session.id':self.conversation_id,'anita.source':'redacted_projection',
                'anita.policy_version':'1',
                'anita.call_id' if is_tool else 'anita.item_id':identifier,
                'langfuse.observation.type':'span',
                'langfuse.observation.output':json.dumps(clean,ensure_ascii=False)}
            for key in ('role','status','business_outcome','playback','tool'):
                if key in payload: attributes['anita.'+key]=payload[key]
            # Projection is a data copy, not another business invocation/generation.
            # Tools use observed lifecycle seconds; message copies are instantaneous.
            occurred=payload.get('started_at') if is_tool else payload.get('occurred_at')
            ended=payload.get('ended_at') if is_tool else occurred
            now=int(time.time()*1e9)
            started=int(occurred*1e9) if isinstance(occurred,(float,int)) and occurred>0 else now
            finished=max(started,int(ended*1e9)) if isinstance(ended,(float,int)) and ended>0 else started
            identity=hashlib.sha256((self.conversation_id+identifier+json.dumps(clean,sort_keys=True)).encode()).hexdigest()
            span_id=PROJECTION_ID.set(int(identity[:16],16) or 1)
            try:
                span=self.runtime.tracer.start_span('anita.tool_projection' if is_tool else 'anita.dialogue_item',
                    context=trace.set_span_in_context(self.root,context.Context()),
                    attributes=attributes,start_time=started)
                span.end(end_time=finished)
                self.projected_count+=1
            finally: PROJECTION_ID.reset(span_id)
        return result['omitted']

    def set_capture(self, final):
        if not final: return
        capture=final.get('capture','unknown')
        self.diagnostic['capture']=capture
        self.diagnostic['capture_reasons']=list(final.get('reasons',[]))
        if self.root:
            self.root.set_attributes({'anita.capture':capture,'langfuse.trace.metadata.capture':capture})

    async def close(self, repository):
        if self._close_task is None:
            self.closed=True
            self._close_task=asyncio.create_task(self._close_impl(repository))
        try: return await asyncio.shield(self._close_task)
        except asyncio.CancelledError:
            await asyncio.shield(self._close_task)
            raise

    async def _close_impl(self, repository):
        deadline=self.clock()+self.close_timeout
        if self.runtime:
            for payload in self.tools.values():
                if payload.get('status') not in ('done','error','cancelled','incomplete'):
                    payload.update(status='incomplete',business_outcome='unknown')
            with _lock:
                saturated=self.runtime.active_projections>=self.runtime.max_projections
                if not saturated: self.runtime.active_projections+=1
            if saturated:
                self.diagnostic['codes'].append('projection_saturated')
                self.diagnostic['content']='omitted'
            else:
                try:
                    omitted=await self._project(min(deadline,self.clock()+self.projection_timeout))
                    self.diagnostic['content']='redacted' if not omitted else 'partial'
                    if omitted: self.diagnostic['codes'].append('content_withheld')
                except (Exception,asyncio.CancelledError):
                    self.diagnostic['content']='partial' if self.projected_count else 'omitted'
                    self.diagnostic['codes'].append('projection_failed_or_timeout')
                finally:
                    self.runtime.active_projections-=1
            self.root.end()
            # Do not call SDK force_flush: this installed OTel drains all batches
            # regardless of timeout. BSP exports normally; wait only on this CID.
            self.runtime.exporter.closing(self.conversation_id,time.monotonic()+max(0,deadline-self.clock()))
            while self.clock()<deadline:
                counts=self.runtime.exporter.counts(self.conversation_id)
                if sum(counts.values())>=self.ended_spans: break
                await asyncio.sleep(min(.02,max(0,deadline-self.clock())))
            self.runtime.exporter.expire(self.conversation_id)
            self.diagnostic['projections_emitted']=self.projected_count
            self.diagnostic['dropped']=self.dropped
            if self.dropped: self.diagnostic['codes'].append('projection_limit')
            counts=self.runtime.exporter.counts(self.conversation_id)
            self.diagnostic['spans_ended']=self.ended_spans
            self.diagnostic['spans_http_accepted']=counts.get('accepted',0)
            self.diagnostic['spans_http_failed']=counts.get('failed',0)
            self.diagnostic['spans_suppressed']=counts.get('suppressed',0)
            unverified=max(0,self.ended_spans-sum(counts.values()))
            self.diagnostic['spans_unverified']=unverified
            if unverified: self.diagnostic['codes'].append('spans_unverified')
            if counts.get('failed'): self.diagnostic['codes'].append('export_failed')
            if counts.get('suppressed'): self.diagnostic['codes'].append('export_suppressed')
            self.diagnostic['export']='degraded' if self.diagnostic['codes'] else 'unverified'
            self.runtime.exporter.forget(self.conversation_id)
        try:
            await asyncio.wait_for(repository.update_observability(self.conversation_id,self.diagnostic),
                max(.01,deadline-self.clock()))
        except (Exception,asyncio.CancelledError):
            self.diagnostic['codes'].append('metadata_unverified')
            logger.warning('observability_metadata_unverified conversation_id=%s',self.conversation_id)
        self.items.clear();self.tools.clear()
        _observations.pop(self.conversation_id,None)
        if self.root: _roots.pop(self.root.get_span_context().trace_id,None)
        return self.diagnostic


def observe_tool(context,method,arguments,result,status,outcome):
    """Observer must never change the tool result or retry a business operation."""
    try:
        observer=resolve_observation()
        if observer:
            observer.tool(context.function_call.call_id,method,arguments,result,status,outcome)
    except Exception: pass
