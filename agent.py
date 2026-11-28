"""Entrada CLI: uv run agent.py console."""

import sys

from livekit import agents
from livekit.agents import AgentServer

from anita.assistant import entrypoint
from anita.config import load_environment, validate_config


def main() -> None:
    load_environment()
    # Ayuda y listado de dispositivos no requieren credenciales ni inferencia.
    if len(sys.argv) > 1 and sys.argv[1] in {"console", "dev", "start", "connect"}:
        if not any(arg in sys.argv for arg in ("--help", "-h", "--list-devices")):
            validate_config()
    server = AgentServer()
    server.rtc_session(agent_name="anita-voz")(entrypoint)
    agents.cli.run_app(server)


if __name__ == "__main__":
    main()
