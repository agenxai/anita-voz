"""Regresiones de la separación de módulos, sin usar APIs ni dispositivos de audio."""

import hashlib
import importlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from livekit.agents.llm.utils import build_legacy_openai_schema

from anita.assistant import Anita, create_session, entrypoint
from anita.config import PROJECT_DIR, Settings, get_settings
from anita.integrations.twenty import TwentyClient
from anita.prompts import GREETING_INSTRUCTIONS, INSTRUCTIONS
from anita.services.crm import CRMService

COMPANY = "11111111-1111-4111-8111-111111111111"
PERSON = "22222222-2222-4222-8222-222222222222"
OPPORTUNITY = "33333333-3333-4333-8333-333333333333"


def tool(agent, name):
    return next(t for t in agent.tools if t.info.name == name)


class AssemblyTests(unittest.TestCase):
    def test_legacy_tools_and_greeting_keep_their_contract(self):
        baseline = json.loads((Path(__file__).parent / "fixtures" / "agent_contract.json").read_text())
        actual = {
            "greeting_sha256": hashlib.sha256(GREETING_INSTRUCTIONS.encode()).hexdigest(),
            "tools": [build_legacy_openai_schema(t) for t in Anita().tools if not t.info.name.startswith("actualizar_")],
        }
        self.assertEqual(actual, {key: value for key, value in baseline.items() if key != "prompt_sha256"})

    def test_update_tools_require_only_the_target_id_and_do_not_reassign_company(self):
        expected = {"actualizar_empresa": "empresa_id", "actualizar_persona": "persona_id", "actualizar_oportunidad": "oportunidad_id"}
        self.assertEqual(len(Anita().tools), 8)
        for name, target_id in expected.items():
            schema = build_legacy_openai_schema(tool(Anita(), name))["function"]["parameters"]
            self.assertEqual(schema["required"], [target_id])
            if name != "actualizar_empresa":
                self.assertNotIn("empresa_id", schema["properties"])

    def test_settings_keep_defaults_and_hide_keys(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "openai-test-secret", "TWENTY_API_KEY": "twenty-test-secret"}, clear=True):
            settings = get_settings()
        self.assertEqual(settings.openai_model, "gpt-realtime-2.1")
        self.assertEqual(settings.openai_voice, "marin")
        self.assertNotIn("openai-test-secret", repr(settings))
        self.assertNotIn("twenty-test-secret", repr(settings))

    def test_session_preserves_voice_model_and_direct_endpoint(self):
        with patch("anita.assistant.load_environment"), patch.dict(os.environ, {"OPENAI_API_KEY": "test-key"}, clear=True), patch("anita.assistant.openai.realtime.RealtimeModel") as model, patch("anita.assistant.AgentSession") as session:
            create_session()
        options = model.call_args.kwargs
        self.assertEqual(options["model"], "gpt-realtime-2.1")
        self.assertEqual(options["voice"], "marin")
        self.assertEqual(options["base_url"], "https://api.openai.com/v1")
        self.assertEqual(options["tool_choice"], "auto")
        self.assertEqual(options["input_audio_transcription"].model, "gpt-4o-transcribe")
        self.assertEqual(options["input_audio_transcription"].language, "es")
        self.assertEqual(session.call_args.kwargs["max_tool_steps"], 8)

    def test_lazy_dependencies_are_scoped_to_each_agent(self):
        settings = Settings("model", "voice", "fake-openai-key", "https://crm.example.com", "fake-crm-key")
        with patch("anita.assistant.get_settings", return_value=settings), patch("anita.assistant.utils.http_context.http_session") as http, patch("anita.assistant.TwentyClient", side_effect=[object(), object()]) as adapter:
            first, second = Anita(), Anita()
            adapter.assert_not_called()
            service = first._get_crm()
            self.assertIs(service, first._get_crm())
            self.assertIsNot(service, second._get_crm())
            self.assertIsNot(service._repository, second._get_crm()._repository)
            self.assertEqual(adapter.call_count, 2)
            self.assertEqual(http.call_count, 2)

    def test_cli_help_works_from_other_directory_without_credentials(self):
        env = {key: value for key, value in os.environ.items() if not key.startswith(("OPENAI_", "TWENTY_"))}
        env.update(OPENAI_API_KEY="", OPENAI_API_VERSION="help-should-not-use-azure")
        with tempfile.TemporaryDirectory() as directory:
            app = Path(directory) / "app"
            app.mkdir()
            shutil.copy2(PROJECT_DIR / "agent.py", app / "agent.py")
            shutil.copytree(PROJECT_DIR / "anita", app / "anita", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            elsewhere = Path(directory) / "elsewhere"
            elsewhere.mkdir()
            result = subprocess.run([sys.executable, str(app / "agent.py"), "console", "--help"], cwd=elsewhere, env=env, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--input-device", result.stdout)
        self.assertIn("--output-device", result.stdout)

    def test_cli_registers_importable_callback(self):
        import agent
        with patch.object(sys, "argv", ["agent.py", "console"]), patch.object(agent, "load_environment"), patch.object(agent, "validate_config"), patch.object(agent, "AgentServer") as server, patch.object(agent.agents.cli, "run_app") as run:
            agent.main()
        server.return_value.rtc_session.assert_called_once_with(agent_name="anita-voz", on_session_end=agent.on_session_end)
        callback = server.return_value.rtc_session.return_value.call_args.args[0]
        self.assertIs(callback, entrypoint)
        self.assertIs(getattr(importlib.import_module(callback.__module__), callback.__name__), callback)
        run.assert_called_once_with(server.return_value)

    def test_scripts_import_and_help_do_not_load_credentials_or_open_clients(self):
        with patch("dotenv.load_dotenv", side_effect=AssertionError("Import no debe cargar dotenv")), patch("aiohttp.ClientSession", side_effect=AssertionError("Import no debe abrir HTTP")):
            for name in ("scripts.probar_twenty", "scripts.probar_flujo_comercial", "scripts.probar_actualizaciones"):
                module = importlib.import_module(name)
                importlib.reload(module)
        for module_name in ("scripts.probar_twenty", "scripts.probar_flujo_comercial", "scripts.probar_actualizaciones"):
            result = subprocess.run([sys.executable, "-m", module_name, "--help"], cwd=PROJECT_DIR, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("usage:", result.stdout)

    def test_moved_scripts_keep_artifacts_at_project_root(self):
        from anita.config import VERIFICATIONS_DIR
        from scripts import probar_flujo_comercial, probar_twenty
        self.assertEqual(VERIFICATIONS_DIR, PROJECT_DIR / "verificaciones")
        self.assertEqual(probar_twenty.DIRECTORY, VERIFICATIONS_DIR)
        self.assertEqual(probar_flujo_comercial.RESULT.parent, VERIFICATIONS_DIR)


class ToolAssemblyTests(unittest.IsolatedAsyncioTestCase):
    async def test_entrypoint_preserves_audio_sequence_and_room(self):
        for fail in (False, True):
            events = []
            session = SimpleNamespace(input=SimpleNamespace(set_audio_enabled=lambda enabled: events.append(("audio", enabled))))

            async def start(**kwargs):
                self.assertIs(kwargs["room"], room)
                self.assertIsInstance(kwargs["agent"], Anita)
                events.append(("start",))

            async def greet(**kwargs):
                self.assertEqual(kwargs["instructions"], GREETING_INSTRUCTIONS)
                events.append(("greet",))
                if fail:
                    raise RuntimeError("simulated generation error")

            session.start, session.generate_reply, session.aclose = start, greet, AsyncMock()
            room = object()
            with self.subTest(fail=fail), patch("anita.assistant.create_session", return_value=session), patch("anita.assistant.prepare_history", new=AsyncMock()), patch("anita.assistant.on_session_end", new=AsyncMock()):
                if fail:
                    with self.assertRaisesRegex(RuntimeError, "simulated generation"):
                        await entrypoint(type("Context", (), {"room":room})())
                else:
                    await entrypoint(type("Context", (), {"room":room})())
            self.assertEqual(events, [("audio", False), ("start",), ("greet",)] + ([] if fail else [("audio", True)]))

    async def test_default_tool_dependency_uses_shared_http_without_closing_it(self):
        calls = []

        class Response:
            status = 200
            async def __aenter__(self): return self
            async def __aexit__(self, *args): return None
            async def json(self): return {"data": {"companies": []}}

        http = SimpleNamespace(request=lambda *args, **kwargs: (calls.append((args, kwargs)) or Response()), close=AsyncMock())
        settings = Settings("model", "voice", "fake-openai-key", "https://crm.example.com/rest", "fake-crm-key")
        with patch("anita.assistant.get_settings", return_value=settings), patch("anita.assistant.utils.http_context.http_session", return_value=http) as shared_http:
            agent = Anita()
            for _ in range(2):
                await tool(agent, "buscar_empresa")(context=SimpleNamespace(), nombre="Finca")
        shared_http.assert_called_once()
        self.assertEqual(len(calls), 2)
        for args, kwargs in calls:
            self.assertEqual(args, ("GET", "https://crm.example.com/rest/companies"))
            self.assertEqual(kwargs["headers"], {"Authorization": "Bearer fake-crm-key"})
        http.close.assert_not_awaited()

    async def test_registered_tools_use_their_own_injected_service(self):
        first_service = SimpleNamespace(search_companies=AsyncMock(return_value={"coincidencias": ["primero"]}))
        second_service = SimpleNamespace(search_companies=AsyncMock(return_value={"coincidencias": ["segundo"]}))
        first, second = Anita(first_service), Anita(second_service)
        first_result = await tool(first, "buscar_empresa")(context=SimpleNamespace(), nombre="Finca A")
        second_result = await tool(second, "buscar_empresa")(context=SimpleNamespace(), nombre="Finca B")
        self.assertEqual(first_result["coincidencias"], ["primero"])
        self.assertEqual(second_result["coincidencias"], ["segundo"])
        first_service.search_companies.assert_awaited_once_with(name="Finca A")
        second_service.search_companies.assert_awaited_once_with(name="Finca B")

    async def test_full_chain_preserves_twenty_payloads_and_links(self):
        repository = TwentyClient("https://crm.example.com", "test-key", SimpleNamespace())
        records = {"companies": [], "people": [], "opportunities": []}
        post_names = {"companies": "createCompany", "people": "createPerson", "opportunities": "createOpportunity"}
        ids = {"companies": COMPANY, "people": PERSON, "opportunities": OPPORTUNITY}

        async def rest(method, path, **kwargs):
            collection, _, record_id = path.partition("/")
            if method == "POST":
                record = {"id": ids[collection], **kwargs["json"]}
                records[collection].append(record)
                return {"data": {post_names[collection]: record}}
            if record_id:
                key = {"companies": "company", "people": "person"}[collection]
                return {"data": {key: next(r for r in records[collection] if r["id"] == record_id)}}
            return {"data": {collection: records[collection].copy()}}

        repository._request = AsyncMock(side_effect=rest)
        agent = Anita(CRMService(repository))
        context = SimpleNamespace(disallow_interruptions=Mock())
        company = await tool(agent, "crear_empresa")(context=context, nombre="PRUEBA Finca", sitio_web="finca.example.com")
        person = await tool(agent, "crear_persona")(context=context, nombres="Ana", apellidos="Prueba", empresa_id=company["registro"]["id"], correo="ANA@EXAMPLE.COM", telefono="+57 300 555 0100")
        opportunity = await tool(agent, "crear_oportunidad")(context=context, nombre="Cotización de alimento", empresa_id=company["registro"]["id"], persona_id=person["registro"]["id"], necesidad="Alimento para 500 gallinas de postura", monto="1500000.50", moneda="COP")
        self.assertEqual(opportunity["estado"], "creado")
        self.assertEqual(context.disallow_interruptions.call_count, 3)
        self.assertEqual(records["companies"][0]["domainName"], {"primaryLinkUrl": "https://finca.example.com"})
        self.assertEqual(records["people"][0]["emails"], {"primaryEmail": "ana@example.com"})
        self.assertEqual(records["people"][0]["phones"]["primaryPhoneNumber"], "3005550100")
        self.assertEqual(records["opportunities"][0], {
            "id": OPPORTUNITY, "name": "Cotización de alimento", "companyId": COMPANY,
            "pointOfContactId": PERSON, "requirement": "Alimento para 500 gallinas de postura",
            "amount": {"amountMicros": 1500000500000, "currencyCode": "COP"},
            "stage": "NEW", "source": "AI_AGENT",
        })


if __name__ == "__main__":
    unittest.main()
