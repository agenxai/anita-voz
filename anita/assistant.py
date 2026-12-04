"""Ensamblaje del agente, dependencias por conversación y sesión Realtime."""

import asyncio
import hashlib
import importlib.metadata
import os
import sys
from weakref import WeakKeyDictionary

from livekit.agents import Agent, AgentSession, JobContext, utils
from livekit.agents.voice.agent_session import SessionConnectOptions
from anita.voice import select_voice, create_tts, close_on_tts_error, TTS_CONNECTION
from livekit.plugins import openai
from openai.types.realtime import AudioTranscription

from anita.config import get_settings, load_environment, validate_config
from anita.integrations.twenty import TwentyClient
from anita.prompts import GREETING_INSTRUCTIONS, INSTRUCTIONS
from anita.services.crm import CRMOperations, CRMService
from anita.tools.crm import CRMTools


class Anita(Agent):
    def __init__(self, crm: CRMOperations | None = None) -> None:
        self._crm = crm
        self._crm_tools = CRMTools(self._get_crm)
        super().__init__(instructions=INSTRUCTIONS, tools=self._crm_tools.tools)

    def _get_crm(self) -> CRMOperations:
        if self._crm is None:
            settings = get_settings()
            repository = TwentyClient(settings.twenty_base_url, settings.twenty_api_key,
                                      utils.http_context.http_session())
            self._crm = CRMService(repository)
        return self._crm


def create_session() -> AgentSession:
    """Realtime input; explicit optional ElevenLabs speech output."""
    load_environment()
    validate_config()
    settings = get_settings()
    selection = select_voice(settings)
    voice_options = {}
    model_options = {}
    if selection.provider == 'elevenlabs':
        model_options['modalities'] = ['text']
        voice_options = dict(tts=create_tts(settings), use_tts_aligned_transcript=True,
            conn_options=SessionConnectOptions(tts_conn_options=TTS_CONNECTION))
    session = AgentSession(
        llm=openai.realtime.RealtimeModel(
            model=settings.openai_model,
            voice=settings.openai_voice,
            api_key=settings.openai_api_key,
            base_url="https://api.openai.com/v1",
            input_audio_transcription=AudioTranscription(model=settings.transcription_model, language="es"),
            tool_choice="auto",
            **model_options,
        ),
        tools=[],
        max_tool_steps=8,
        **voice_options,
    )
    if selection.provider == "elevenlabs": close_on_tts_error(session)
    return session


_histories = WeakKeyDictionary()
_recordings = WeakKeyDictionary()
_sip_contexts = WeakKeyDictionary()


async def prepare_history(ctx,session,*,recording_source=None,room_call=None,sip_caller_id=None):
    from anita.history.capture import SessionCapture
    from anita.integrations.history_postgres import HistoryPostgres,HistoryMigrationError,connectivity_error
    from anita.services.history import HistoryRecorder
    settings=get_settings()
    if not settings.history_database_url:
        raise RuntimeError('history_database_url_missing')
    repository=HistoryPostgres(settings.history_database_url)
    recorder=None
    observation=None
    capture=None
    try:
        try:
            await repository.open()
            await repository.initialize()
        except Exception as error:
            if not connectivity_error(error):
                raise RuntimeError('history_migration_failed' if isinstance(error,HistoryMigrationError) else 'history_initialization_failed') from None
        recorder=HistoryRecorder(repository,settings.history_directory,
            queue_limit=settings.history_queue_limit,max_bytes=settings.history_max_bytes,
            drain_timeout=settings.history_drain_timeout,
            on_failure=lambda: asyncio.create_task(session.aclose()))
        from anita.observability.runtime import ConversationObservation
        observation=ConversationObservation(recorder.conversation_id,settings,
            user_id=sip_caller_id if room_call and room_call.get('origin')=='sip' and settings.langfuse_sip_user_tracking else None)
        recording_metadata={}
        if room_call:
            from anita.recordings.store import Store,RoomManifest,private_directory
            from uuid import uuid4
            if not observation.root: raise RuntimeError('room_requires_observation')
            identity=observation.root.get_span_context();rid=str(uuid4())
            store=Store(settings.recording_directory)
            private_directory(store.directory(rid))
            sip_call=room_call.get('origin')=='sip'
            if sip_call:
                from anita.rooms.sip import opaque
                _sip_contexts[ctx]=True
            manifest=RoomManifest(rid,recorder.conversation_id,format(identity.trace_id,'032x'),
                format(identity.span_id,'016x'),uuid4().hex[:16],call_id=str(room_call['call_id']),
                room_name=opaque(room_call['room_name']) if sip_call else room_call['room_name'],
                user_identity=opaque(room_call['participant_identity']) if sip_call else room_call['participant_identity'],
                agent_identity=opaque(ctx.room.local_participant.identity) if sip_call else ctx.room.local_participant.identity,
                object_key='rooms/'+str(room_call['call_id'])+'/'+rid+'/original.ogg').validate()
            store.save(manifest)
            await room_call['control'].bind(str(room_call['call_id']),str(room_call['claim_token']),manifest,ctx.room.local_participant.identity)
            recording_metadata={'recording':manifest.identity}
        elif settings.recording_enabled:
            if ('console' not in sys.argv and recording_source!='synthetic') or not observation.root:
                raise RuntimeError('recording_requires_console_history_and_trace')
            from anita.recordings.capture import RecordingCapture
            identity=observation.root.get_span_context()
            recording=RecordingCapture(settings.recording_directory,recorder.conversation_id,
                format(identity.trace_id,'032x'),format(identity.span_id,'016x'),
                source=recording_source or 'console',
                max_duration=settings.recording_max_seconds,max_bytes=settings.recording_max_bytes,
                max_spool=settings.recording_spool_bytes,min_free=settings.recording_min_free_bytes)
            _recordings[ctx]=recording
            recording_metadata={'recording':recording.reference}
        await recorder.start({'channel':'console' if 'console' in sys.argv else 'livekit_room',
            'room':('sip-'+str(room_call['call_id']) if room_call and room_call.get('origin')=='sip' else getattr(ctx.room,'name',None)),
            'model':settings.openai_model,
            **select_voice(settings).metadata,'sdk_version':importlib.metadata.version('livekit-agents'),
            'prompt_sha256':hashlib.sha256(INSTRUCTIONS.encode()).hexdigest(),
            'code_revision':os.getenv('ANITA_CODE_REVISION','').strip() or 'unknown',
            'observability':dict(observation.diagnostic),**recording_metadata})
        capture=SessionCapture(recorder,observation)
        capture.attach(session)
        _histories[ctx]=(session,recorder,capture,repository)
        return recorder
    except BaseException:
        try:
            recording=_recordings.pop(ctx,None)
            if recording: await recording.close(normal=False)
            if recorder and recorder.journal and not recorder.journal.file.closed:
                await recorder.close(reason='history_preparation_failed',gaps={'history_preparation_failed'})
        finally:
            try:
                if capture: capture.detach()
                if observation:
                    if recorder: observation.set_capture(recorder.finalized_capture)
                    await observation.close(repository)
            finally: await repository.close()
        raise


async def on_session_end(ctx: JobContext) -> None:
    state=_histories.pop(ctx,None)
    if state is None:
        return
    session,recorder,capture,repository=state
    report_available=False
    try:
        try:
            report=ctx.make_session_report()
            capture.reconcile(report.chat_history)
            recorder.emit('report',{'job_id':report.job_id,'room_id':report.room_id,
                'duration':report.duration,'sdk_version':report.sdk_version,
                'participants':([] if _sip_contexts.get(ctx) else [{'sid':p.sid,'identity':p.identity} for p in ctx.room.remote_participants.values()])})
            report_available=True
        except Exception:
            capture.gaps.add('final_report_unavailable')
            try:
                capture.reconcile(session.history)
            except Exception:
                capture.gaps.add('final_reconciliation_failed')
    finally:
        try:
            recording=_recordings.pop(ctx,None)
            if recording:
                try:
                    result=await recording.close(normal=report_available)
                    recorder.emit('recording',{'recording_id':result.recording_id,'capture':result.capture,
                        'delivery':result.delivery,'cause':result.cause,'duration':result.duration,'size':result.size})
                except Exception:
                    recorder.emit('recording',{'capture':'unknown','cause':'recording_close_failed'})
            await recorder.close(reason=capture.reason,gaps=capture.gaps,report_available=report_available)
        finally:
            try:
                capture.detach()
                if capture.observation:
                    capture.observation.set_capture(recorder.finalized_capture)
                    await capture.observation.close(repository)
            finally:
                _sip_contexts.pop(ctx,None)
                await repository.close()


async def entrypoint(ctx: JobContext) -> None:
    if os.getenv('ANITA_ROOMS_ENABLED','false').lower()=='true' and 'console' not in sys.argv:
        from anita.rooms.session import room_entrypoint
        return await room_entrypoint(ctx)
    session=create_session()
    stage='history_preparation_failed'
    observation=None
    tokens=None
    try:
        await prepare_history(ctx,session)
        state=_histories.get(ctx)
        observation=state[2].observation if state else None
        if observation: tokens=observation.activate()
        session.input.set_audio_enabled(False)
        stage='session_startup_failed'
        await session.start(agent=Anita(),room=ctx.room,record=False)
        recording=_recordings.get(ctx)
        if recording:
            recording.attach(session,on_limit=session.aclose)
        stage='greeting_failed'
        await session.generate_reply(instructions=GREETING_INSTRUCTIONS)
        session.input.set_audio_enabled(True)
    except BaseException:
        state=_histories.get(ctx)
        if state:
            state[2].reason=stage
            state[2].gaps.add(stage)
        try:
            await session.aclose()
        finally:
            if state:
                state[2].reason=stage
            await on_session_end(ctx)
        raise
    finally:
        if observation and tokens:
            observation.deactivate(tokens)
