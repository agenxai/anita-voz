"""Ensamblaje del agente, dependencias por conversación y sesión Realtime."""

import asyncio
import hashlib
import importlib.metadata
import os
import sys
from weakref import WeakKeyDictionary

from livekit.agents import Agent, AgentSession, JobContext, utils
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
    """El modelo escucha y genera audio; no se añaden STT/TTS separados."""
    load_environment()
    validate_config()
    settings = get_settings()
    return AgentSession(
        llm=openai.realtime.RealtimeModel(
            model=settings.openai_model,
            voice=settings.openai_voice,
            api_key=settings.openai_api_key,
            base_url="https://api.openai.com/v1",
            input_audio_transcription=AudioTranscription(model=settings.transcription_model, language="es"),
            tool_choice="auto",
        ),
        tools=[],
        max_tool_steps=8,
    )


_histories = WeakKeyDictionary()


async def prepare_history(ctx,session):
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
        observation=ConversationObservation(recorder.conversation_id,settings)
        await recorder.start({'channel':'console' if 'console' in sys.argv else 'livekit_room',
            'room':getattr(ctx.room,'name',None),'model':settings.openai_model,
            'voice':settings.openai_voice,'sdk_version':importlib.metadata.version('livekit-agents'),
            'prompt_sha256':hashlib.sha256(INSTRUCTIONS.encode()).hexdigest(),
            'code_revision':os.getenv('ANITA_CODE_REVISION','').strip() or 'unknown',
            'observability':dict(observation.diagnostic)})
        capture=SessionCapture(recorder,observation)
        capture.attach(session)
        _histories[ctx]=(session,recorder,capture,repository)
        return recorder
    except BaseException:
        try:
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
                'participants':[{'sid':p.sid,'identity':p.identity} for p in ctx.room.remote_participants.values()]})
            report_available=True
        except Exception:
            capture.gaps.add('final_report_unavailable')
            try:
                capture.reconcile(session.history)
            except Exception:
                capture.gaps.add('final_reconciliation_failed')
    finally:
        try:
            await recorder.close(reason=capture.reason,gaps=capture.gaps,report_available=report_available)
        finally:
            try:
                capture.detach()
                if capture.observation:
                    capture.observation.set_capture(recorder.finalized_capture)
                    await capture.observation.close(repository)
            finally:
                await repository.close()


async def entrypoint(ctx: JobContext) -> None:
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
