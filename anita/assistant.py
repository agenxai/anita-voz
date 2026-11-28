"""Ensamblaje del agente, dependencias por conversación y sesión Realtime."""

from livekit.agents import Agent, AgentSession, JobContext, utils
from livekit.plugins import openai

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
            input_audio_transcription=None,
            tool_choice="auto",
        ),
        tools=[],
        max_tool_steps=8,
    )


async def entrypoint(ctx: JobContext) -> None:
    session = create_session()
    # Evitar que ruido de entrada cancele el saludo antes de reproducirse.
    session.input.set_audio_enabled(False)
    await session.start(agent=Anita(), room=ctx.room)
    try:
        await session.generate_reply(
            instructions=GREETING_INSTRUCTIONS,
        )
    finally:
        session.input.set_audio_enabled(True)
