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


def get_settings() -> Settings:
    return Settings(
        openai_model=os.getenv("OPENAI_REALTIME_MODEL", "").strip() or "gpt-realtime-2.1",
        openai_voice=os.getenv("OPENAI_REALTIME_VOICE", "").strip() or "marin",
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
        twenty_base_url=os.getenv("TWENTY_BASE_URL", ""),
        twenty_api_key=os.getenv("TWENTY_API_KEY", ""),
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
