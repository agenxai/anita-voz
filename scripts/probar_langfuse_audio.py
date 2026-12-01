"""Audio sintético con ensamblaje/historial reales y CRM en memoria.

Consume OpenAI; no abre dispositivos, graba audio ni escribe en Twenty.
Requiere HISTORY_TEST_DATABASE_URL y dos WAV ficticios mono PCM16/24kHz.
"""

import argparse
import asyncio
import base64
import json
import logging
import os
from pathlib import Path
import time
from types import SimpleNamespace
import urllib.request
import urllib.parse
from datetime import datetime, timedelta, timezone

from livekit.agents.utils import http_context

from anita.assistant import Anita, create_session, prepare_history, on_session_end, _histories
from anita.config import get_settings
from anita.integrations.history_postgres import HistoryPostgres
from scripts.probar_historial_audio import SyntheticInput, SilentOutput, SyntheticCRM, wait_until, PERSON


class SyntheticJob:
    room = SimpleNamespace(name="synthetic-langfuse", remote_participants={})

    def make_session_report(self):
        raise RuntimeError("No JobContext report in synthetic audio harness")


def read_trace(settings, trace_id):
    now = datetime.now(timezone.utc)
    parameters = urllib.parse.urlencode({'traceId':trace_id,
        'fields':'core,basic,io,usage,model,metadata,metrics', 'limit':100,
        'fromStartTime':(now-timedelta(hours=1)).isoformat(),
        'toStartTime':(now+timedelta(minutes=1)).isoformat()})
    request = urllib.request.Request(settings.langfuse_base_url + "/api/public/v2/observations?" + parameters)
    encoded = base64.b64encode((settings.langfuse_public_key + ":" + settings.langfuse_secret_key).encode()).decode()
    request.add_header("Authorization", "Basic " + encoded)
    with urllib.request.urlopen(request, timeout=3) as response:
        data = json.load(response)
        observations = data.get('data', [])
        return {'id':trace_id, 'sessionId':next((o.get('sessionId') for o in observations if o.get('sessionId')),None),
                'observations':observations, 'meta':data.get('meta')}


async def run(args):
    dsn = os.environ.get("HISTORY_TEST_DATABASE_URL", "")
    if not dsn:
        raise SystemExit("Se requiere una base exclusiva de pruebas en HISTORY_TEST_DATABASE_URL")
    os.environ["HISTORY_DATABASE_URL"] = dsn
    os.environ["HISTORY_DIRECTORY"] = str(args.journal.resolve())
    crm = SyntheticCRM(company="PRUEBA Finca Voz Historial", first="Ana", last="Prueba")
    source, output, ctx = SyntheticInput(), SilentOutput(), SyntheticJob()
    error = None
    async with http_context.open():
        session = create_session()
        settings = get_settings()
        session.input.audio, session.output.audio = source, output
        recorder = await prepare_history(ctx, session)
        observation = _histories[ctx][2].observation
        tokens = observation.activate()
        try:
            await session.start(agent=Anita(crm=crm), record=False, session_host=False)
            await session.generate_reply(instructions="Salude brevemente y pregunte cómo puede ayudar.")
            print("Enviando solicitud ficticia por audio; salida silenciosa.", flush=True)
            await source.feed(args.solicitud)
            await wait_until(lambda: crm.opportunity is not None and session.agent_state == "listening", timeout=75)
            print("Alta observada; enviando contacto tardío ficticio.", flush=True)
            await source.feed(args.telefono)
            await wait_until(lambda: any(call["method"] == "update_person" for call in crm.calls)
                             and session.agent_state == "listening", timeout=75)
            await asyncio.sleep(2)
        except Exception as exc:
            error = type(exc).__name__
        finally:
            await session.aclose()
            closed_at = time.monotonic()
            await on_session_end(ctx)
            close_seconds = time.monotonic() - closed_at
            observation.deactivate(tokens)

    repository = HistoryPostgres(dsn)
    await repository.open()
    try:
        row = await repository.get(recorder.conversation_id)
    finally:
        await repository.close()
    trace_data, ingestion_error = None, None
    if not args.offline and observation.diagnostic.get("trace_id"):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            try:
                candidate = await asyncio.to_thread(read_trace, settings, observation.diagnostic["trace_id"])
                if any(item.get("name") == "anita.dialogue_item" for item in candidate.get("observations", [])):
                    trace_data = candidate
                    break
            except Exception as exc:
                ingestion_error = type(exc).__name__
            await asyncio.sleep(2)
    turns = [turn["data"] for turn in row["turns"]]
    tools = [tool["data"] for tool in row["tools"]]
    observations = (trace_data or {}).get("observations", [])
    checks = {
        "scenario_finished": error is None,
        "two_user_turns": sum(t.get("role") == "user" and bool(t.get("text")) for t in turns) >= 2,
        "history_closed": row["lifecycle"] == "closed",
        "history_synced": row["storage"] == "synced",
        "create_and_update_tools_in_history": {"crear_persona", "actualizar_persona"}.issubset({t.get("name") for t in tools}),
        "same_person": bool(crm.person) and crm.person["id"] == PERSON,
        "audio_generated": output.total_duration > 0,
        "close_bounded": close_seconds < 7,
    }
    if not args.offline:
        checks.update(langfuse_ingested=trace_data is not None,
            native_realtime=any(o.get("name") == "realtime_inference" for o in observations),
            session_correlated=(trace_data or {}).get("sessionId") == recorder.conversation_id,
            tool_projection=any(o.get("name") == "anita.tool_projection" for o in observations))
        generations=[o for o in observations if o.get('name')=='realtime_inference']
        checks['no_token_double_count']=bool(generations) and all(
            o.get('inputUsage') == o.get('metadata',{}).get('attributes.gen_ai.usage.input_tokens')
            and o.get('outputUsage') == o.get('metadata',{}).get('attributes.gen_ai.usage.output_tokens')
            for o in generations)
        checks['realtime_first_audio_time_available']=any(o.get('timeToFirstToken') is not None for o in generations)
        dialogue=[o for o in observations if o.get('name')=='anita.dialogue_item']
        checks['useful_redacted_dialogue']=any(
            '[CONTENIDO OMITIDO]' not in str(o.get('output') or '') and bool(o.get('output')) for o in dialogue)
        projections=[o for o in observations if o.get('name')=='anita.tool_projection']
        native_calls={o.get('metadata',{}).get('attributes.gen_ai.tool.call.id') for o in observations
            if o.get('metadata',{}).get('attributes.gen_ai.operation.name')=='execute_tool'}-{None}
        projected_calls={o.get('metadata',{}).get('attributes.anita.call_id') for o in projections}-{None}
        checks['native_tools_correlated']=bool(projected_calls) and projected_calls.issubset(native_calls)
    else:
        checks["telemetry_degraded"] = observation.diagnostic["export"] == "degraded"
    result = {"conversation_id": recorder.conversation_id, "checks": checks, "error": error,
        "close_seconds": round(close_seconds, 3), "observability": observation.diagnostic,
        "ingestion_error": ingestion_error if trace_data is None else None,
        "langfuse_trace": trace_data, "history": row, "crm_calls": crm.calls,
        "limits": ["Audio sintético sin escucha humana", "Sin sala LiveKit/SIP ni reporte JobContext", "CRM simulado"]}
    args.resultado.parent.mkdir(parents=True, exist_ok=True)
    args.resultado.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n")
    args.resultado.chmod(0o600)
    print(json.dumps({"conversation_id": recorder.conversation_id, "checks": checks, "error": error,
        "close_seconds": round(close_seconds, 3)}, ensure_ascii=False))
    if not all(checks.values()):
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--solicitud", type=Path, required=True)
    parser.add_argument("--telefono", type=Path, required=True)
    parser.add_argument("--journal", type=Path, required=True)
    parser.add_argument("--resultado", type=Path, required=True)
    parser.add_argument("--offline", action="store_true", help="Exige degradación; configure destino local no disponible")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
