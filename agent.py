"""Entrada CLI: uv run agent.py console."""

import sys

from livekit import agents
from livekit.agents import AgentServer

from anita.assistant import entrypoint, on_session_end
from anita.config import load_environment, validate_config


def main() -> None:
    load_environment()
    # Ayuda y listado de dispositivos no requieren credenciales ni inferencia.
    if len(sys.argv) > 1 and sys.argv[1] in {"console", "dev", "start", "connect"}:
        if not any(arg in sys.argv for arg in ("--help", "-h", "--list-devices")):
            validate_config()
    server = AgentServer(session_end_timeout=30, shutdown_process_timeout=30)
    server.rtc_session(agent_name="anita-voz", on_session_end=on_session_end)(entrypoint)
    agents.cli.run_app(server)


if __name__ == "__main__":
    main()
