"""Public OTel snapshots and redacted observed-conversation I/O.

The observed transcript is not the provider's Realtime context. Native identities,
parents, timestamps and usage are retained; no extra model/tool execution is made.
"""
import hashlib
import json
import time
from opentelemetry import context, trace
from anita.integrations.langfuse import TECHNICAL, NUMERIC, USAGE_DETAILS, allowed_string

TOOL_NAMES=dict(zip(
    ('search_companies','search_people','create_company','create_person','create_opportunity','update_company','update_person','update_opportunity'),
    ('buscar_empresa','buscar_persona','crear_empresa','crear_persona','crear_oportunidad','actualizar_empresa','actualizar_persona','actualizar_oportunidad')))


class NativeObservations:
    """Bounded detached public metadata, never native arguments/content."""
    def __init__(self, limit):
        self.limit=limit
        self.spans={}
        self.emitted=set()
        self.dropped=0
        self.ambiguous=0
        self.active={}
        self.tool_generations={}

    def start(self, span):
        parent=span.parent.span_id if span.parent else None
        if span.name=='realtime_inference':
            if sum(len(active) for active in self.active.values())<self.limit:
                self.active.setdefault(parent,set()).add(span.context.span_id)
            else: self.dropped+=1
        elif span.name=='function_tool':
            active=self.active.get(parent,set())
            if len(active)==1 and len(self.tool_generations)<self.limit:
                self.tool_generations[span.context.span_id]=next(iter(active))
            elif len(active)>1: self.ambiguous+=1
            elif len(self.tool_generations)>=self.limit: self.dropped+=1

    def add(self, span):
        if span.name=='realtime_inference':
            parent=span.parent.span_id if span.parent else None
            active=self.active.get(parent,set())
            active.discard(span.context.span_id)
            if not active: self.active.pop(parent,None)
        if len(self.spans)>=self.limit:
            self.dropped+=1
            return
        attrs={key:value for key,value in (span.attributes or {}).items()
               if key in TECHNICAL or key in NUMERIC or key in USAGE_DETAILS or key=='gen_ai.response.id'}
        self.spans[span.context.span_id]={
            'name':span.name,'context':span.context,'parent':span.parent,
            'start':span.start_time,'end':span.end_time,'status':span.status,
            'attributes':attrs}

    def clear(self):
        self.spans.clear();self.emitted.clear();self.active.clear();self.tool_generations.clear()


def _emit(observation, name, attributes, started, ended, span_id, parent, identity_token, status=None):
    token=identity_token.set(span_id)
    try:
        span=observation.runtime.tracer.start_span(name,
            context=trace.set_span_in_context(trace.NonRecordingSpan(parent),context.Context()),
            attributes=attributes,start_time=started)
        if status is not None:
            span.set_status(trace.Status(status.status_code))
        span.end(end_time=ended)
        observation.projected_count+=1
    finally:
        identity_token.reset(token)


def _base(observation):
    return {**({'user.id':observation._user_id} if observation._user_id else {}),
            'anita.conversation_id':observation.conversation_id,
            'langfuse.session.id':observation.conversation_id,
            'anita.source':'redacted_projection','anita.policy_version':'2'}


def _json(value):
    return json.dumps(value,ensure_ascii=False,separators=(',',':'))


def _message(payload):
    return {'role':payload['role'],'content':payload.get('text','')}


def _seconds(payload):
    value=payload.get('occurred_at',payload.get('started_at',0))
    return value if isinstance(value,(float,int)) else 0


def _timeline(observation, clean_items, clean_tools):
    events=[(_seconds(payload),0,identifier,_message(payload)) for identifier,payload in clean_items]
    native_calls={record['attributes'].get('gen_ai.tool.call.id'):record for record in observation.native.spans.values() if record['name']=='function_tool'}
    for identifier,payload in clean_tools.items():
        if not allowed_string('anita.call_id',identifier): continue
        record=native_calls.get(identifier,{})
        started=payload.get('started_at') or record.get('start',0)/1e9
        ended=payload.get('ended_at') or record.get('end',0)/1e9 or started
        name=TOOL_NAMES.get(payload.get('tool'),'unknown')
        call={'role':'assistant','content':None,'tool_calls':[{'id':identifier,'type':'function',
              'function':{'name':name,'arguments':_json(payload.get('arguments'))}}]}
        events.append((started,1,identifier,call))
        if payload.get('status')!='running':
            events.append((ended,2,identifier,
                           {'role':'tool','tool_call_id':identifier,'name':name,'content':_json(payload.get('result'))}))
    return sorted(events,key=lambda event:event[:3])


def emit_pending_native(observation, identity_token, clean_items=(), clean_tools=None, deadline=None):
    """Replace deferred native spans exactly once, optionally with sanitized I/O."""
    clean_tools=clean_tools or {}
    native=observation.native
    spans=sorted(native.spans.items(),key=lambda pair:pair[1]['start'])
    for span_id,record in spans:
        if span_id in native.emitted: continue
        if deadline is not None and observation.clock()>=deadline: raise TimeoutError('projection_deadline')
        attributes={**record['attributes'],**_base(observation)}
        parent=record['parent'] or observation.root.get_span_context()
        if record['name']=='function_tool':
            call_id=attributes.get('gen_ai.tool.call.id')
            payload=clean_tools.get(call_id)
            attributes['langfuse.observation.type']='tool'
            if payload is not None:
                attributes.update({'anita.call_id':call_id,'anita.tool':payload['tool'],
                    'anita.status':payload['status'],'anita.business_outcome':payload['business_outcome'],
                    'langfuse.observation.input':_json(payload.get('arguments')),
                    'langfuse.observation.output':_json(payload.get('result'))})
        else:
            attributes['langfuse.observation.type']='generation'
            response_id=record['attributes'].get('gen_ai.response.id')
            mapped_items={identifier for identifier,_ in clean_items
                          if response_id and response_id in observation.request_ids.get(identifier,())}
            mapped_calls={tool['attributes'].get('gen_ai.tool.call.id')
                          for tool_id,tool in native.spans.items()
                          if tool['name']=='function_tool' and native.tool_generations.get(tool_id)==span_id}
            # Same role-labeled event sequence is used by outputs and later inputs,
            # so Langfuse can recognize continuation rather than open false branches.
            output=[message for _,order,identifier,message in _timeline(observation,clean_items,clean_tools)
                    if order==0 and identifier in mapped_items or order==1 and identifier in mapped_calls]
            if clean_items or clean_tools:
                # This is a timestamped observation window, not a reconstructed
                # request: server audio/context/instructions are not available.
                observed=[message for timestamp,_,_,message in _timeline(observation,clean_items,clean_tools)
                          if timestamp*1e9<=record['start']]
                attributes.update({'langfuse.observation.input':_json(observed),
                    'langfuse.observation.output':_json(output),
                    'anita.io.source':'observed_conversation',
                    'anita.io.limitation':'realtime_provider_context_not_captured'})
        _emit(observation,record['name'],attributes,record['start'],record['end'],
              span_id,parent,identity_token,record['status'])
        native.emitted.add(span_id)


def project_content(observation, snapshot, values, deadline, identity_token):
    clean_items=[];clean_tools={}
    for (identifier,payload),clean in zip(snapshot,values):
        if 'tool' in payload: clean_tools[identifier]=clean
        else: clean_items.append((identifier,clean))
    invalid_calls=[identifier for identifier in clean_tools if not allowed_string('anita.call_id',identifier)]
    for identifier in invalid_calls: clean_tools.pop(identifier)
    if invalid_calls:
        observation.dropped+=len(invalid_calls)
        observation.diagnostic['codes'].append('invalid_call_reference')
    clean_items.sort(key=lambda pair:_seconds(pair[1]))
    generation_ids={record['attributes'].get('gen_ai.response.id') for record in observation.native.spans.values() if record['name']=='realtime_inference'}
    orphan_messages=sum(payload.get('role')=='assistant' and not generation_ids.intersection(observation.request_ids.get(identifier,())) for identifier,payload in clean_items)
    mapped_calls={record['attributes'].get('gen_ai.tool.call.id') for span_id,record in observation.native.spans.items()
                  if record['name']=='function_tool' and observation.native.tool_generations.get(span_id) in observation.native.spans}
    orphan_tools=sum(identifier not in mapped_calls for identifier in clean_tools)
    observation.diagnostic.update(orphan_assistant_messages=orphan_messages,orphan_tools=orphan_tools)
    if orphan_messages or orphan_tools:
        observation.diagnostic['codes'].append('native_association_missing')

    # Root holds the complete observed conversation, including messages that have
    # no reliable native response association. It never claims provider context.
    conversation=[message for _,_,_,message in _timeline(observation,clean_items,clean_tools)]
    observation.root.set_attributes({'langfuse.observation.input':_json({
        'source':'observed_conversation','scope':'reconciled_snapshot'}),
        'langfuse.observation.output':_json(conversation),
        'anita.source':'redacted_projection','langfuse.observation.type':'agent',
        'anita.io.source':'observed_conversation',
        'anita.io.limitation':'realtime_provider_context_not_captured'})
    emit_pending_native(observation,identity_token,clean_items,clean_tools,deadline)
    # Preserve individual event copies for IDs/interruption metadata and tools
    # without native execution (e.g. isolated observer/validation tests).
    native_calls={record['attributes'].get('gen_ai.tool.call.id') for record in observation.native.spans.values() if record['name']=='function_tool'}
    for (identifier,payload),clean in zip(snapshot,values):
        if observation.clock()>=deadline: raise TimeoutError('projection_deadline')
        is_tool='tool' in payload
        if is_tool and identifier in native_calls: continue
        attributes={**_base(observation),
            'anita.call_id' if is_tool else 'anita.item_id':identifier,
            'langfuse.observation.type':'span',
            'langfuse.observation.output':_json(clean)}
        for key in ('role','status','business_outcome','playback','tool'):
            if key in payload: attributes['anita.'+key]=payload[key]
        occurred=payload.get('started_at') if is_tool else payload.get('occurred_at')
        ended=payload.get('ended_at') if is_tool else occurred
        started=int(occurred*1e9) if isinstance(occurred,(float,int)) and occurred>0 else int(time.time()*1e9)
        finished=max(started,int(ended*1e9)) if isinstance(ended,(float,int)) and ended>0 else started
        identity=hashlib.sha256((observation.conversation_id+identifier+_json(clean)).encode()).hexdigest()
        _emit(observation,'anita.tool_projection' if is_tool else 'anita.dialogue_item',attributes,
              started,finished,int(identity[:16],16) or 1,observation.root.get_span_context(),identity_token)

    return len(invalid_calls)
