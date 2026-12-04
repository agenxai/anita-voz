"""Adaptación de APIs públicas LiveKit 1.8.13, probada sin abrir audio."""
from anita.history.models import json_value, revision_key


class SessionCapture:
    def __init__(self, recorder, observation=None):
        self.recorder = recorder
        self.observation = observation
        self.session = None
        self._listeners=[]
        self.gaps = set()
        self.reason = 'session_ended'

    def attach(self, session):
        self.session = session
        for name, callback in [('conversation_item_added', self.on_item),
                ('user_input_transcribed', self.on_transcript),
                ('tool_execution_updated', self.on_tool),
                ('function_tools_executed', self.on_tools),
                ('user_state_changed', self.on_state),
                ('agent_state_changed', self.on_state),
                ('user_transcription_timeout', self.on_timeout),
                ('error', self.on_error), ('close', self.on_close)]:
            session.on(name, callback)
            self._listeners.append((name,callback))

    def detach(self):
        if self.session:
            for name,callback in self._listeners:
                try: self.session.off(name,callback)
                except Exception: pass
        self._listeners.clear()
        self.session=None

    def emit(self, kind, payload, prefix=None):
        self.recorder.emit(kind, payload, revision_key(prefix, payload) if prefix else None)
        if self.observation:
            try: self.observation.capture(kind,payload)
            except Exception: pass

    def item(self, item):
        if getattr(item, 'type', None) != 'message' or item.role not in ('user','assistant'):
            return
        p = {'item_id':item.id, 'role':item.role, 'text':item.text_content or '',
             'interrupted':bool(item.interrupted), 'source':'conversation_item_added',
             'occurred_at':getattr(item,'created_at',None),
             'time_source':'sdk_speech' if item.metrics.get('started_speaking_at') is not None else 'sdk_item',
             'started_speaking_at':item.metrics.get('started_speaking_at'),
             'stopped_speaking_at':item.metrics.get('stopped_speaking_at'),
             'playback':'uncertain' if item.role=='assistant' else 'not_applicable'}
        self.emit('turn',p,f'turn:{item.id}')
        if self.observation:
            try: self.observation.message_requests(item.id,item.metrics.get('provider_request_ids',[]))
            except Exception: pass

    def on_item(self, event):
        self.item(event.item)

    def on_transcript(self, event):
        payload = {'item_id':event.item_id, 'role':'user', 'text':event.transcript,
                   'is_final':event.is_final, 'source':'user_input_transcribed',
                   'occurred_at':event.created_at,'time_source':'sdk_event'}
        if event.item_id and event.is_final:
            self.emit('turn',payload,f'turn:{event.item_id}:transcript')
        else:
            self.emit('transcript',payload)
            if event.is_final and not event.item_id:
                self.gaps.add('transcript_without_item_id')

    def on_tool(self, event):
        update = event.update
        if update.type == 'tool_call_started':
            call = update.function_call
            payload = {'tool_call_id':call.call_id,'name':call.name,
                       'arguments':json_value(call.arguments),'status':'running',
                       'business_outcome':'unknown','started_at':event.created_at}
            self.emit('tool',payload,f'tool:{call.call_id}:started')
        elif update.type == 'tool_call_ended':
            payload = {'tool_call_id':update.call_id,'status':update.status,
                       'result':json_value(update.message),'ended_at':event.created_at,
                       'business_outcome':'unknown'}
            self.emit('tool',payload,f'tool:{update.call_id}:ended')

    def on_tools(self, event):
        for call, result in event.zipped():
            output = json_value(result.output)
            text = str(output).lower()
            uncertain = any(x in text for x in ('resultado incierto','outcome_unknown','escritura puede haberse'))
            p = {'tool_call_id':call.call_id,'name':call.name,'arguments':json_value(call.arguments),
                 'result':output,'status':'error' if result.is_error else 'done',
                 'business_outcome':'unknown' if uncertain or result.is_error else 'observed_result',
                 'ended_at':event.created_at}
            self.emit('tool',p,f'tool:{call.call_id}:batch')

    def on_state(self, event):
        self.emit('state',{'type':event.type,'state':event.new_state,'occurred_at':event.created_at})

    def on_timeout(self, event):
        self.gaps.add('transcription_timeout')
        self.emit('gap',{'reason':'transcription_timeout','occurred_at':event.created_at})

    def on_error(self, event):
        self.gaps.add('sdk_error')
        # Exceptions can contain headers and raw provider requests: deliberately omit.
        self.emit('gap',{'reason':'sdk_error','source':getattr(getattr(event,'error',None),'type','unknown') if getattr(getattr(event,'error',None),'type',None) in ('tts_error','stt_error','llm_error','realtime_model_error') else 'unknown'})

    def on_close(self, event):
        self.reason = str(getattr(event,'reason','session_ended'))
        self.emit('sdk_close',{'reason':self.reason})

    def reconcile(self, history):
        calls = {}
        for item in history.items:
            self.item(item)
            if getattr(item,'type',None)=='function_call':
                calls[item.call_id]=item
            elif getattr(item,'type',None)=='function_call_output' and item.call_id in calls:
                call=calls[item.call_id]
                output=json_value(item.output)
                uncertain=any(x in str(output).lower() for x in ('resultado incierto','outcome_unknown','escritura puede haberse'))
                payload={'tool_call_id':call.call_id,'name':call.name,
                    'arguments':json_value(call.arguments),'result':output,
                    'status':'error' if item.is_error else 'done',
                    'business_outcome':'unknown' if item.is_error or uncertain else 'observed_result',
                    'ended_at':getattr(item,'created_at',None)}
                self.emit('tool',payload,f'tool:{call.call_id}:report')
