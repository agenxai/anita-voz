"""Instrucciones editables; se cargan respecto al paquete, no al directorio actual."""

from pathlib import Path

PROMPTS_DIR = Path(__file__).resolve().parent
INSTRUCTIONS = (PROMPTS_DIR / "anita.md").read_text(encoding="utf-8").strip()
GREETING_INSTRUCTIONS = (PROMPTS_DIR / "saludo.md").read_text(encoding="utf-8").strip()
