"""Verifica la ruta de solo lectura del guion movido sin entorno ni servicios reales."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from anita.config import Settings
from scripts import probar_twenty


class ScriptTests(unittest.IsolatedAsyncioTestCase):
    async def test_read_only_twenty_saves_schema_without_openai_configuration(self):
        schema = {"components": {"schemas": {
            "Company": {"properties": {"name": {}}},
            "Person": {"properties": {"name": {}}},
            "Opportunity": {"properties": {"stage": {"enum": ["NEW"]}}},
        }}}
        repository = SimpleNamespace(base_url="https://crm.example.com", _request=AsyncMock(return_value=schema))

        class HTTP:
            async def __aenter__(self): return self
            async def __aexit__(self, *args): return None

        settings = Settings("unused-model", "unused-voice", "", "https://crm.example.com", "fake-crm-key")
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "verificaciones"
            with (
                patch.object(probar_twenty, "DIRECTORY", output),
                patch.object(probar_twenty, "FIXTURE_FILE", output / "twenty-datos-prueba.json"),
                patch.object(probar_twenty, "load_environment"),
                patch.object(probar_twenty, "get_settings", return_value=settings),
                patch.object(probar_twenty, "validate_config", side_effect=AssertionError("Solo lectura no usa OpenAI")),
                patch.object(probar_twenty, "FixtureClient", return_value=repository) as factory,
                patch.object(probar_twenty.aiohttp, "ClientSession", return_value=HTTP()),
                patch("builtins.print"),
            ):
                await probar_twenty.run(False)
            manifest = json.loads((output / "twenty-esquema-resumen.json").read_text())
            self.assertEqual(manifest["stages"], ["NEW"])
            self.assertEqual(manifest["base_url"], "https://crm.example.com")
            self.assertFalse((output / "twenty-prueba-resultado.json").exists())
            self.assertEqual(factory.call_args.args[:2], ("https://crm.example.com", "fake-crm-key"))
        repository._request.assert_awaited_once_with("GET", "open-api/core")
