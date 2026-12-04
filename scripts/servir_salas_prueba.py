"""Fixture agent: real Realtime/RoomIO, strictly memory CRM and isolated history."""
import os
from dotenv import load_dotenv
from livekit import agents
from livekit.agents import AgentServer
from anita.rooms.logging import setup_job_process
from anita import assistant
from anita.config import load_environment
from scripts.salas_fixture import fixture_entrypoint


def fixture_load(server):
    return len(server.active_jobs)/3


def fixture_capacity_options():
    value=os.getenv('ANITA_FIXTURE_CAPACITY')
    if value is None:return {}
    if value!='3':raise ValueError('fixture_capacity_must_be_three')
    return {'load_fnc':fixture_load,'load_threshold':1.0,'num_idle_processes':3}


def main():
    if os.getenv('ANITA_ALLOW_SYNTHETIC_OPENAI')!='true':raise SystemExit('Requires explicit ANITA_ALLOW_SYNTHETIC_OPENAI=true')
    os.umask(0o077);load_environment();load_dotenv('.env.rooms.local',override=True);load_dotenv('.env.rooms-test.local',override=True)
    if not os.getenv('HISTORY_TEST_DATABASE_URL') or os.environ['HISTORY_DATABASE_URL']!=os.environ['HISTORY_TEST_DATABASE_URL']:raise SystemExit('isolated history required')
    os.environ['ANITA_ROOMS_ENABLED']='true'
    if os.getenv('ANITA_SIP_ENABLED','false').lower()=='true':
        from anita.rooms.logging import install
        install()
    capacity=fixture_capacity_options()
    if capacity:print('fixture admission=active_job_count capacity=3 cpu_based=false production_benchmark=false',flush=True)
    server=AgentServer(host='127.0.0.1', **capacity, setup_fnc=setup_job_process, session_end_timeout=30,
        shutdown_process_timeout=30,log_level='WARN',port=18081)
    server.rtc_session(agent_name='anita-voz',on_session_end=assistant.on_session_end)(fixture_entrypoint)
    agents.cli.run_app(server)

if __name__=='__main__':main()
