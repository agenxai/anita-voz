"""Entrada CLI: uv run agent.py console."""

import sys
import os

from livekit import agents
from livekit.agents import AgentServer
from anita.rooms.logging import setup_job_process

from anita.assistant import entrypoint, on_session_end
from anita.config import load_environment, validate_config


def main() -> None:
    os.umask(0o077)
    load_environment()
    if os.getenv('ANITA_ROOMS_ENABLED','false').lower()=='true':
        from dotenv import load_dotenv
        load_dotenv('.env.rooms.local',override=True)
    if os.getenv('ANITA_SIP_ENABLED','false').lower()=='true':
        from anita.rooms.logging import install
        install()
    # Ayuda y listado de dispositivos no requieren credenciales ni inferencia.
    if len(sys.argv) > 1 and sys.argv[1] in {"console", "dev", "start", "connect"}:
        if not any(arg in sys.argv for arg in ("--help", "-h", "--list-devices")):
            validate_config()
            if sys.argv[1] == 'console':
                # Native --record has an unbounded encoder queue in SDK 1.8.13.
                # Keep its familiar CLI flag, but use Anita's public bounded IO adapter.
                if '--record' in sys.argv:
                    sys.argv.remove('--record')
                    os.environ['ANITA_RECORDING_ENABLED']='true'
                enabled=os.getenv('ANITA_RECORDING_ENABLED','false').lower() in ('true','1')
                print('Grabación privada ORIGINAL activada; se conservará audio de ambos lados.' if enabled
                      else 'Grabación de audio desactivada.',flush=True)
    server = AgentServer(host='127.0.0.1', setup_fnc=setup_job_process, session_end_timeout=30, shutdown_process_timeout=30)
    server.rtc_session(agent_name="anita-voz", on_session_end=on_session_end)(entrypoint)
    agents.cli.run_app(server)


if __name__ == "__main__":
    main()
