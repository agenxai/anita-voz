"""Prueba real y repetible: Realtime llama las tools y Twenty conserva tres registros ficticios."""

import argparse
import ast
import asyncio
import json
from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import aiohttp
from livekit.agents import AgentSession
from livekit.plugins import openai

from anita.assistant import Anita
from anita.config import VERIFICATIONS_DIR, get_settings, load_environment, validate_config
from anita.services.crm import CRMService
from anita.integrations.twenty import TwentyClient, condition
from anita.services.crm import CRMError

DIRECTORY = VERIFICATIONS_DIR
FIXTURE_FILE = DIRECTORY / "twenty-datos-prueba.json"
RESULT_FILE = DIRECTORY / "twenty-prueba-resultado.json"


def fixture() -> dict:
    DIRECTORY.mkdir(exist_ok=True)
    if not FIXTURE_FILE.exists():
        suffix = uuid4().hex[:8]
        value = {
            "empresa": f"PRUEBA Anita Voz {suffix}",
            "nombres": "PersonaPrueba",
            "apellidos": f"AnitaVoz {suffix}",
            "correo": f"anita-voz-{suffix}@example.com",
            "oportunidad": f"PRUEBA Oportunidad Anita {suffix}",
        }
        FIXTURE_FILE.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    return json.loads(FIXTURE_FILE.read_text())


class FixtureClient(TwentyClient):
    """La prueba solo puede crear los registros ficticios predefinidos."""
    sample: dict

    async def _create(self, collection, payload):
        sample = self.sample
        if collection == "companies":
            allowed = payload.get("name") == sample["empresa"]
        elif collection == "people":
            company = await self._one("companies", payload["companyId"])
            allowed = (
                payload.get("name") == {"firstName": sample["nombres"], "lastName": sample["apellidos"]}
                and payload.get("emails", {}).get("primaryEmail") == sample["correo"]
                and company.get("name") == sample["empresa"]
            )
        elif collection == "opportunities":
            company = await self._one("companies", payload["companyId"])
            person = await self._one("people", payload.get("pointOfContactId", ""))
            allowed = (
                payload.get("name") == sample["oportunidad"]
                and company.get("name") == sample["empresa"]
                and person.get("emails", {}).get("primaryEmail") == sample["correo"]
                and payload.get("amount", {}).get("amountMicros") == 0
                and payload.get("stage") == "NEW"
            )
        else:
            allowed = False
        if not allowed:
            raise CRMError("Esta prueba solo permite los registros ficticios y valor cero indicados.")
        return await super()._create(collection, payload)


async def run(create: bool):
    load_environment()
    if create:
        validate_config()
    sample = fixture()
    async with aiohttp.ClientSession() as http:
        settings = get_settings()
        repository = FixtureClient(settings.twenty_base_url, settings.twenty_api_key, http)
        repository.sample = sample
        crm = CRMService(repository)
        schema = await repository._request("GET", "open-api/core")
        print("Twenty conectado; esquema autenticado recibido.", flush=True)
        schemas = schema["components"]["schemas"]
        manifest = {
            "checked_at_utc": datetime.now(timezone.utc).isoformat(),
            "base_url": repository.base_url,
            "fields": {name: list(schemas[name]["properties"]) for name in ("Company", "Person", "Opportunity")},
            "stages": schemas["Opportunity"]["properties"]["stage"]["enum"],
        }
        (DIRECTORY / "twenty-esquema-resumen.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        if not create:
            print("Solo lectura. Use --crear-prueba para probar las herramientas con datos ficticios.")
            return

        calls = []
        model = openai.realtime.RealtimeModel(
            model="gpt-realtime-2.1", modalities=["text"],
            base_url="https://api.openai.com/v1", input_audio_transcription=None,
            turn_detection=None, tool_choice="auto", http_session=http,
        )
        async with AgentSession(llm=model, turn_handling={"turn_detection": "manual"}, max_tool_steps=8) as session:
            @session.on("function_tools_executed")
            def collect(event):
                for call, output in zip(event.function_calls, event.function_call_outputs):
                    calls.append({"name": call.name, "arguments": call.arguments, "output": output.output, "is_error": output.is_error})
                    print("Tool ejecutada:", call.name, "error:", output.is_error, flush=True)

            await session.start(agent=Anita(crm))
            prompt = (
                "Esta es una prueba autorizada con datos ficticios. Cree estos tres registros "
                "usando las herramientas del CRM: "
                f"empresa '{sample['empresa']}' sin sitio web; persona con nombres "
                f"'{sample['nombres']}', apellidos '{sample['apellidos']}' y correo "
                f"'{sample['correo']}', asociada a esa empresa; oportunidad "
                f"'{sample['oportunidad']}', asociada a esa empresa y esa persona, "
                "etapa NEW, monto 0.00 COP, necesidad 'PRUEBA técnica del agente de voz; "
                "sin cliente real ni compromiso comercial'. Use los IDs devueltos. "
                "Los datos están completos y autorizados: proceda sin pedir más información. "
                "Si un registro ya existe, reutilícelo sin duplicarlo ni modificarlo. "
                "Al final informe qué se creó o ya existía."
            )
            async with asyncio.timeout(120):
                result = await session.run(user_input=prompt)
            messages = []
            for event in result.events:
                item = getattr(event, "item", None)
                if item is not None and getattr(item, "role", None) == "assistant":
                    messages.append(item.text_content)

        expected_calls = {
            "crear_empresa": {"nombre": sample["empresa"]},
            "crear_persona": {"nombres": sample["nombres"], "apellidos": sample["apellidos"], "correo": sample["correo"]},
            "crear_oportunidad": {"nombre": sample["oportunidad"]},
        }
        outputs = {}
        for name, expected in expected_calls.items():
            successful = [call for call in calls if call["name"] == name and not call["is_error"]]
            assert successful, f"Realtime no ejecutó exitosamente {name}."
            call = successful[-1]
            arguments = json.loads(call["arguments"])
            assert all(arguments.get(key) == value for key, value in expected.items()), f"Datos inesperados en {name}."
            # El SDK instalado serializa los resultados dict con repr(), no JSON.
            output = ast.literal_eval(call["output"])
            assert output["estado"] in {"creado", "existente"}
            outputs[name] = output["registro"]

        # Lectura posterior independiente de lo que el LLM haya afirmado.
        companies = await repository._list("companies", condition("name", sample["empresa"]))
        people = await repository._list("people", condition("emails.primaryEmail", sample["correo"]))
        opportunities = await repository._list("opportunities", condition("name", sample["oportunidad"]))
        assert len(companies) == len(people) == len(opportunities) == 1, "Faltan registros o hay duplicados; revise el resultado parcial."
        company, person, opportunity = companies[0], people[0], opportunities[0]
        assert outputs["crear_empresa"]["id"] == company["id"]
        assert outputs["crear_persona"]["id"] == person["id"]
        assert outputs["crear_oportunidad"]["id"] == opportunity["id"]
        assert outputs["crear_persona"]["empresa_id"] == company["id"]
        assert outputs["crear_oportunidad"]["empresa_id"] == company["id"]
        assert outputs["crear_oportunidad"]["persona_id"] == person["id"]
        assert person["companyId"] == company["id"]
        assert opportunity["companyId"] == company["id"]
        assert opportunity["pointOfContactId"] == person["id"]
        assert opportunity["stage"] == "NEW"
        assert Decimal(str(opportunity["amount"]["amountMicros"])) == 0
        assert opportunity["amount"]["currencyCode"] == "COP"
        assert opportunity["source"] == "AI_AGENT"

        # Repetir las operaciones por el cliente real verifica reuso, sin nuevas altas.
        repeated = [
            await crm.create_company(sample["empresa"]),
            await crm.create_person(sample["nombres"], sample["apellidos"], company["id"], sample["correo"]),
            await crm.create_opportunity(sample["oportunidad"], company["id"], person["id"], opportunity.get("requirement", ""), "0.00", "COP"),
        ]
        assert all(item["estado"] == "existente" for item in repeated)
        report = {
            "checked_at_utc": datetime.now(timezone.utc).isoformat(),
            "mode": "LiveKit AgentSession.run + OpenAI Realtime text + Twenty real; sin micrófono ni altavoces",
            "fixture": sample,
            "records": {"empresa_id": company["id"], "persona_id": person["id"], "oportunidad_id": opportunity["id"]},
            "tool_calls": calls,
            "assistant_messages": messages,
            "checks": {"realtime_called_all_three_tools": True, "one_of_each": True, "relations": True, "source_ai_agent": True, "amount_zero_cop": True, "repeated_without_duplicate": True},
        }
        RESULT_FILE.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        print("PASS: empresa, persona y oportunidad relacionadas; repetición sin duplicados.")
        print(json.dumps(report["records"], ensure_ascii=False))
        print("Resultado:", RESULT_FILE)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crear-prueba", action="store_true", help="Crear o reutilizar tres registros ficticios en el CRM configurado.")
    asyncio.run(run(parser.parse_args().crear_prueba))
