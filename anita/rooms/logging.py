"""Process-output minimization for SIP-enabled AgentServer, including child IPC.

Preserve severity, event class, traceback location and exception type; never emit
job protobufs, URLs, caller identities, arbitrary log arguments or transcripts.
"""
import hashlib
import logging
import os
import re

STANDARD=frozenset(logging.makeLogRecord({}).__dict__)
MESSAGES=frozenset(['received job request','initializing process','process initialized','starting worker',
 'registered worker','worker shutting down','shutting down worker','job process exited',
 'unhandled exception while running the job task','job failed','process exiting',
 'worker closed','draining worker','initializing job runner','job runner initialized'])


REASONS=frozenset(('sip_draining','sip_disabled','sip_allowlist_missing','sip_room_mismatch',
 'sip_participant_ambiguous','sip_transport_unauthorized','sip_participant_absent',
 'sip_dispatch_mismatch','sip_room_absent','sip_duplicate_job','sip_identity_changed'))


SQL_CONSTRAINTS=frozenset(('web_calls_pkey','web_calls_room_name_key',
 'web_calls_participant_identity_key','web_participant_identity_unique','web_calls_room_sid_key','web_calls_dispatch_id_key',
 'web_calls_job_id_key','web_calls_conversation_id_key','web_calls_recording_id_key',
 'web_calls_owner_intent_key','sip_transport_unique','sip_join_intents_pkey',
 'sip_join_intents_room_name_key','recording_jobs_pkey','recording_jobs_call_id_key',
 'recording_jobs_egress_id_key','recording_jobs_object_key_key','livekit_events_pkey'))
SQL_STATES=frozenset(('23505','23503','23514','23502','40001','40P01'))


class SIPLogFilter(logging.Filter):
    def filter(self,record):
        if os.getenv('ANITA_SIP_ENABLED','false').lower()!='true':return True
        if record.exc_info:
            kind,error,_=record.exc_info
            record.sip_error_type=kind.__name__ if re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,79}',kind.__name__) else 'Exception'
            if type(error).__module__.startswith('psycopg'):
                state=getattr(error,'sqlstate',None)
                constraint=getattr(getattr(error,'diag',None),'constraint_name',None)
                if state in SQL_STATES:record.sip_sqlstate=state
                if constraint in SQL_CONSTRAINTS:record.sip_sqlconstraint=constraint
            if type(error).__module__ in ('anita.rooms.sip','builtins') and str(error) in REASONS:
                record.sip_reason_code=str(error)
        original=record.msg if isinstance(record.msg,str) else ''
        record.msg=original if original in MESSAGES else 'sip_runtime_event'
        record.args=()
        for key in tuple(record.__dict__):
            if key in STANDARD:continue
            value=record.__dict__[key]
            if key=='sip_sqlstate' and value in SQL_STATES:continue
            if key=='sip_sqlconstraint' and value in SQL_CONSTRAINTS:continue
            if key=='sip_error_type' and isinstance(value,str) and re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]{0,79}',value):continue
            if key=='sip_reason_code' and value in REASONS:continue
            if key in ('pid','duration','elapsed') and isinstance(value,(int,float)):continue
            if key in ('job_id','worker_id') and isinstance(value,str) and re.fullmatch(r'(?:AJ|AW)_[A-Za-z0-9_-]{1,100}',value):continue
            if key in ('room','room_name','participant','participant_identity') and isinstance(value,str):
                record.__dict__[key]='sip-'+hashlib.sha256(value.encode()).hexdigest()
            else:record.__dict__.pop(key,None)
        if record.exc_info:
            kind,error,tb=record.exc_info
            # Tracebacks retain file/function/line evidence; exception messages
            # often contain signed URLs, SDP or payloads and are not emitted.
            label=str(error) if kind is RuntimeError and re.fullmatch(r'sip_runtime_error:[A-Za-z_]{1,100}',str(error)) else 'sip_runtime_error:'+kind.__name__
            record.exc_info=(RuntimeError,RuntimeError(label),tb)
        if getattr(record,'sip_error_type',None):
            record.msg='sip_runtime_error:'+record.sip_error_type
            if getattr(record,'sip_reason_code',None):record.msg+=':'+record.sip_reason_code
            if getattr(record,'sip_sqlstate',None):record.msg+=':sqlstate='+record.sip_sqlstate
            if getattr(record,'sip_sqlconstraint',None):record.msg+=':constraint='+record.sip_sqlconstraint
        record.exc_text=None;record.stack_info=None
        if not re.fullmatch(r'[A-Za-z_.]{1,100}',record.name):record.name='anita.sip.runtime'
        return True


_filter=SIPLogFilter()
_installed=False


def install():
    """Install before CLI setup so newly created output/IPC handlers are covered."""
    global _installed
    if _installed:return
    _installed=True
    original=logging.Logger.addHandler
    def add_handler(logger,handler):
        if _filter not in handler.filters:handler.addFilter(_filter)
        return original(logger,handler)
    logging.Logger.addHandler=add_handler
    for logger in (logging.getLogger(),*(x for x in logging.Logger.manager.loggerDict.values() if isinstance(x,logging.Logger))):
        for handler in logger.handlers:
            if _filter not in handler.filters:handler.addFilter(_filter)


def setup_job_process(proc):
    """Public AgentServer setup hook, executed in every spawned job process."""
    install()
