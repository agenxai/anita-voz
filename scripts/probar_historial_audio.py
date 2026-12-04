"""Verificación de audio sintético: OpenAI real, CRM en memoria, sin dispositivos.

Recibe dos WAV mono PCM16 a 24 kHz: una solicitud comercial y un teléfono tardío.
Consume OpenAI. No abre micrófono/bocinas, no graba audio ni escribe en Twenty.
"""

import argparse
import asyncio
import json
import logging
import os
from pathlib import Path
import time
import wave

from livekit import rtc
from livekit.agents.utils import http_context
from livekit.agents.voice import io

from anita.assistant import Anita, create_session
from anita.config import VERIFICATIONS_DIR
from anita.history.capture import SessionCapture
from anita.integrations.history_postgres import HistoryPostgres
from anita.services.history import HistoryRecorder
from scripts.probar_flujo_comercial import MemoryCRM, PERSON


class SyntheticInput(io.AudioInput):
    def __init__(self):
        super().__init__(label="Synthetic WAV input")
        self.frames = asyncio.Queue()
        self.consumed = 0
        self.next_frame_at = None

    async def __anext__(self):
        # Un micrófono sigue enviando silencio entre frases. Mantener ese reloj
        # permite al VAD del proveedor cerrar el turno incluso si se demora.
        # Pace like a hardware sample clock. Sleeping .02+processing overhead
        # accumulated ~100ms every2s and made the recorder correctly insert gaps
        # in an otherwise synthetic fixture, defeating whole-window matching.
        loop=asyncio.get_running_loop()
        if self.next_frame_at is None: self.next_frame_at=loop.time()
        self.next_frame_at+=.02
        await asyncio.sleep(max(0,self.next_frame_at-loop.time()))
        try:
            frame = self.frames.get_nowait()
            self.frames.task_done()
        except asyncio.QueueEmpty:
            frame = rtc.AudioFrame(bytes(960), 24000, 1, 480)
        self.consumed += 1
        return frame

    async def feed(self, path):
        with wave.open(str(path)) as audio:
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, 24000):
                raise ValueError("Se necesita WAV mono PCM16 a 24 kHz")
            while data := audio.readframes(480):
                await self.frames.put(rtc.AudioFrame(data, 24000, 1, len(data) // 2))
        # El silencio permite que el VAD del proveedor cierre el turno.
        for _ in range(75):
            await self.frames.put(rtc.AudioFrame(bytes(960), 24000, 1, 480))
        await self.frames.join()


class SilentOutput(io.AudioOutput):
    """Simula consumo en tiempo real sin enviar audio a un dispositivo."""

    def __init__(self):
        super().__init__(label="Silent timed sink", capabilities=io.AudioOutputCapabilities(pause=False))
        self.segment_duration = 0.0
        self.total_duration = 0.0

    async def capture_frame(self, frame):
        await super().capture_frame(frame)
        self.segment_duration += frame.duration
        self.total_duration += frame.duration
        await asyncio.sleep(frame.duration)

    def flush(self):
        super().flush()
        if self.segment_duration:
            self.on_playback_finished(playback_position=self.segment_duration, interrupted=False)
            self.segment_duration = 0.0

    def clear_buffer(self):
        if self.segment_duration:
            self.on_playback_finished(playback_position=self.segment_duration, interrupted=True)
            self.segment_duration = 0.0


class SyntheticCRM(MemoryCRM):
    async def create_company(self, name, website=""):
        # Aceptar la ortografía que el ASR observó de la finca ficticia.
        self.expected = (name, *self.expected[1:])
        return await super().create_company(name, website)


async def wait_until(predicate, timeout=45):
    deadline = time.monotonic() + timeout
    while not predicate():
        if time.monotonic() >= deadline:
            raise TimeoutError("No se completó el escenario de prueba")
        await asyncio.sleep(0.2)


async def run(args):
    dsn = os.environ.get("HISTORY_TEST_DATABASE_URL", "")
    if not dsn:
        raise SystemExit("Falta HISTORY_TEST_DATABASE_URL de una base exclusiva de pruebas")
    repository = HistoryPostgres(dsn)
    await repository.open()
    await repository.migrate()
    recorder = HistoryRecorder(repository, args.journal)
    crm = SyntheticCRM(company="PRUEBA Finca Voz Historial", first="Ana", last="Prueba")
    capture = SessionCapture(recorder)
    output = SilentOutput()
    error = None
    final_history = []
    try:
        await recorder.start({"channel": "synthetic_audio", "purpose": "independent_verification"})
        async with http_context.open():
            session = create_session()
            source = SyntheticInput()
            session.input.audio = source
            session.output.audio = output
            capture.attach(session)
            try:
                await session.start(agent=Anita(crm=crm), record=False, session_host=False)
                await session.generate_reply(instructions="Salude brevemente a la persona y pregunte cómo puede ayudarla.")
                print("Saludo generado en sumidero silencioso; enviando solicitud ficticia.", flush=True)
                await source.feed(args.solicitud)
                print(f"Entrada sintética: {source.consumed} frames consumidos; cola={source.frames.qsize()}; audio={session.input.audio_enabled}.", flush=True)
                await wait_until(lambda: crm.opportunity is not None and session.agent_state == "listening")
                print("Empresa, persona y oportunidad observadas en CRM simulado; enviando teléfono tardío.", flush=True)
                await source.feed(args.telefono)
                await wait_until(lambda: any(call["method"] == "update_person" for call in crm.calls)
                                 and session.agent_state == "listening")
                # Permitir llegada del final ASR que puede ir detrás de la respuesta.
                await asyncio.sleep(2)
            except Exception as exc:
                error = type(exc).__name__
            finally:
                await session.aclose()
                capture.reconcile(session.history)
                final_history = [{"id": item.id, "role": item.role, "text": item.text_content,
                                  "interrupted": item.interrupted}
                                 for item in session.history.items if item.type == "message"]
                await recorder.close(reason="synthetic_test_finished", gaps=capture.gaps,
                                     report_available=False)
        row = await repository.get(recorder.conversation_id)
        turns = [turn["data"] for turn in row["turns"]]
        tools = [tool["data"] for tool in row["tools"]]
        checks = {
            "both_input_turns_transcribed": sum(turn.get("role") == "user" and bool(turn.get("text")) for turn in turns) >= 2,
            "assistant_text_persisted": any(turn.get("role") == "assistant" and bool(turn.get("text")) for turn in turns),
            "no_duplicate_turn_ids": len(turns) == len({turn["source_item_id"] for turn in row["turns"]}),
            "create_person_tool_persisted": any(tool.get("name") == "crear_persona" for tool in tools),
            "update_person_tool_persisted": any(tool.get("name") == "actualizar_persona" for tool in tools),
            "same_person_after_correction": bool(crm.person) and crm.person["id"] == PERSON,
            "late_phone_saved": bool(crm.person) and bool((crm.person.get("phones") or {}).get("primaryPhoneNumber")),
            "coverage_is_honest": row["capture"] in ("unknown", "partial"),
            "audio_output_generated": output.total_duration > 0,
            "scenario_finished": error is None,
        }
        result = {"conversation_id": recorder.conversation_id, "checks": checks, "error": error,
                  "capture": row["capture"], "final": row["final"], "history": final_history,
                  "tools": tools, "crm_calls": crm.calls, "output_audio_seconds": round(output.total_duration, 2),
                  "limits": ["audio sintético, no escucha humana", "sin sala LiveKit/SIP",
                             "CRM simulado; sin escrituras Twenty", "sin reporte JobContext en este harness"]}
        args.resultado.parent.mkdir(parents=True, exist_ok=True)
        args.resultado.write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str) + "\n")
        print(json.dumps({"conversation_id": recorder.conversation_id, "checks": checks, "error": error}, ensure_ascii=False))
        if not all(checks.values()):
            raise SystemExit(1)
    finally:
        if not recorder.closed and recorder.journal is not None:
            await recorder.close(reason="test_cleanup_failed", gaps=("test_failed",))
        await repository.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--solicitud", required=True, type=Path)
    parser.add_argument("--telefono", required=True, type=Path)
    parser.add_argument("--journal", type=Path, required=True)
    parser.add_argument("--resultado", type=Path, default=VERIFICATIONS_DIR / "historial-audio-independiente.json")
    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING)
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
