"""Entorno de la aplicación y rutas compartidas; importar no carga credenciales."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_DIR = Path(__file__).resolve().parents[1]
VERIFICATIONS_DIR = PROJECT_DIR / "verificaciones"


def load_environment() -> None:
    load_dotenv(PROJECT_DIR / ".env.local")


@dataclass(frozen=True)
class Settings:
    openai_model: str
    openai_voice: str
    openai_api_key: str = field(repr=False)
    twenty_base_url: str
    twenty_api_key: str = field(repr=False)
    history_database_url: str = field(default="", repr=False)
    history_directory: str = str(PROJECT_DIR / "history-data")
    transcription_model: str = "gpt-4o-transcribe"
    history_queue_limit: int = 1000
    history_max_bytes: int = 100 * 1024 * 1024
    history_drain_timeout: float = 10.0
    langfuse_sip_user_tracking: bool = False
    observability_enabled: bool = False
    langfuse_base_url: str = 'http://127.0.0.1:3000'
    langfuse_public_key: str = field(default='', repr=False)
    langfuse_secret_key: str = field(default='', repr=False)
    langfuse_project_id: str = ''
    voice_provider: str = "openai"
    eleven_api_key: str = field(default="", repr=False)
    eleven_voice_id: str = ""
    eleven_voice_id_alternative: str = ""
    eleven_model: str = "eleven_flash_v2_5"
    recording_enabled: bool = False
    recording_directory: str = str(PROJECT_DIR / 'recordings')
    recording_max_seconds: float = 1800
    recording_max_bytes: int = 100 * 1024**2
    recording_spool_bytes: int = 1024**3
    recording_min_free_bytes: int = 512 * 1024**2


def get_settings() -> Settings:
    return Settings(
        openai_model=os.getenv("OPENAI_REALTIME_MODEL", "").strip() or "gpt-realtime-2.1",
        openai_voice=os.getenv("OPENAI_REALTIME_VOICE", "").strip() or "marin",
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
        twenty_base_url=os.getenv("TWENTY_BASE_URL", ""),
        twenty_api_key=os.getenv("TWENTY_API_KEY", ""),
        history_database_url=os.getenv("HISTORY_DATABASE_URL", "").strip(),
        history_directory=str((PROJECT_DIR / (os.getenv("HISTORY_DIRECTORY", "").strip() or "history-data")).resolve()),
        transcription_model=os.getenv("OPENAI_TRANSCRIPTION_MODEL", "").strip() or "gpt-4o-transcribe",
        history_queue_limit=int(os.getenv("HISTORY_QUEUE_LIMIT", "1000")),
        history_max_bytes=int(os.getenv("HISTORY_MAX_BYTES", str(100*1024*1024))),
        history_drain_timeout=float(os.getenv("HISTORY_DRAIN_TIMEOUT", "10")),
        langfuse_sip_user_tracking=os.getenv('ANITA_LANGFUSE_SIP_USER_TRACKING','false').lower() in ('true','1'),
        observability_enabled=os.getenv('ANITA_OBSERVABILITY_ENABLED','false').lower() in ('true','1'),
        langfuse_base_url=os.getenv('LANGFUSE_BASE_URL','http://127.0.0.1:3000'),
        langfuse_public_key=os.getenv('LANGFUSE_PUBLIC_KEY',''),
        langfuse_secret_key=os.getenv('LANGFUSE_SECRET_KEY',''),
        langfuse_project_id=os.getenv('LANGFUSE_PROJECT_ID',''),
        voice_provider=os.getenv('ANITA_VOICE_PROVIDER','openai').strip(),
        eleven_api_key=os.getenv('ELEVEN_API_KEY','').strip(),
        eleven_voice_id=os.getenv('ELEVENLABS_VOICE_ID','').strip(),
        eleven_voice_id_alternative=os.getenv('ELEVENLABS_VOICE_ID_ALTERNATIVA','').strip(),
        eleven_model=os.getenv('ELEVENLABS_MODEL','eleven_flash_v2_5').strip(),
        recording_enabled=os.getenv('ANITA_RECORDING_ENABLED','false').lower() in ('true','1'),
        recording_directory=str((PROJECT_DIR / (os.getenv('ANITA_RECORDING_DIRECTORY','').strip() or 'recordings')).absolute()),
        recording_max_seconds=float(os.getenv('ANITA_RECORDING_MAX_SECONDS','1800')),
        recording_max_bytes=int(os.getenv('ANITA_RECORDING_MAX_BYTES',str(100*1024**2))),
        recording_spool_bytes=int(os.getenv('ANITA_RECORDING_SPOOL_BYTES',str(1024**3))),
        recording_min_free_bytes=int(os.getenv('ANITA_RECORDING_MIN_FREE_BYTES',str(512*1024**2))),
    )


def validate_config() -> None:
    if not os.getenv("OPENAI_API_KEY", "").strip():
        raise SystemExit(
            "Falta OPENAI_API_KEY. Copia .env.example como .env.local "
            "y configura tu clave de OpenAI antes de iniciar la conversación."
        )
    if "OPENAI_API_VERSION" in os.environ:
        raise SystemExit(
            "Esta versión usa OpenAI directo. Retira OPENAI_API_VERSION del "
            "entorno de este proceso: el SDK la interpreta como configuración Azure.")

    from anita.voice import select_voice
    try: select_voice(get_settings())
    except ValueError as error: raise SystemExit(str(error)) from None
