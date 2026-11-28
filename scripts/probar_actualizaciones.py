"""Realtime por texto prueba correcciones tardías. --twenty escribe solo registros ficticios nuevos."""

import argparse
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
import json
from uuid import uuid4

import aiohttp
from livekit.agents import AgentSession
from livekit.plugins import openai

from anita.assistant import Anita
from anita.config import VERIFICATIONS_DIR, get_settings, load_environment, validate_config
from anita.integrations.twenty import TwentyClient
from anita.services.crm import CRMError, CRMService


class FixtureClient(TwentyClient):
    """Restringe todas las escrituras a tres altas ficticias creadas en esta ejecución."""

    def __init__(self, base_url, api_key, http, sample, real=False):
        super().__init__(base_url, api_key, http)
        self.sample, self.real = sample, real
        self.targets, self.requests = {}, []
        self.records = {"companies": [], "people": [], "opportunities": []}
        self.checkpoint = None

    def save_checkpoint(self):
        if self.checkpoint is not None:
            self.checkpoint.parent.mkdir(exist_ok=True)
            self.checkpoint.write_text(json.dumps({"status": "avance parcial; consultar el informe final para conocer el resultado", "sample": self.sample, "targets": self.targets, "requests": self.requests}, ensure_ascii=False, indent=2) + "\n")

    async def _request(self, method, path, **kwargs):
        self.requests.append({"method": method, "path": path, **kwargs})
        self.save_checkpoint()
        if self.real:
            return await super()._request(method, path, **kwargs)
        collection, _, record_id = path.partition("/")
        singular = {"companies": "company", "people": "person", "opportunities": "opportunity"}[collection]
        if method == "GET":
            rows = self.records[collection]
            if record_id:
                return {"data": {singular: deepcopy(next(row for row in rows if row["id"] == record_id))}}
            return {"data": {collection: deepcopy(rows)}}
        if method == "POST":
            record = {"id": str(uuid4()), **deepcopy(kwargs["json"])}
            self.records[collection].append(record)
            return {"data": {"create" + singular.title(): deepcopy(record)}}
        if method == "PATCH":
            record = next(row for row in self.records[collection] if row["id"] == record_id)
            record.update(deepcopy(kwargs["json"]))
            return {"data": {"update" + singular.title(): deepcopy(record)}}
        raise CRMError("Método no permitido en esta prueba.")

    async def _create(self, collection, payload):
        if collection in self.targets:
            raise CRMError("No duplique registros: aplique la corrección con actualizar_*.")
        if collection == "companies":
            allowed = payload.get("name") == self.sample["company"]
        elif collection == "people":
            name = payload.get("name") or {}
            full_name = " ".join((str(name.get("firstName") or "") + " " + str(name.get("lastName") or "")).split())
            allowed = bool(self.targets.get("companies")) and full_name == "Ana Prueba" and payload.get("companyId") == self.targets["companies"]
        elif collection == "opportunities":
            allowed = bool(self.targets.get("companies") and self.targets.get("people")) and payload.get("companyId") == self.targets["companies"] and payload.get("pointOfContactId") == self.targets["people"]
        else:
            allowed = False
        if not allowed:
            raise CRMError("Solo se permiten las identidades ficticias de esta prueba.")
        result = await super()._create(collection, payload)
        self.targets[collection] = result["id"]
        self.save_checkpoint()
        return result

    async def _update(self, collection, record_id, payload):
        if record_id != self.targets.get(collection):
            raise CRMError("Esta prueba no puede modificar registros preexistentes.")
        return await super()._update(collection, record_id, payload)


async def verify_composites(client):
    """Poblar secundarios ficticios y verificar conservación con el servicio real."""
    company_id, person_id = client.targets["companies"], client.targets["people"]
    company, person = await client.get_company(company_id), await client.get_person(person_id)
    suffix = company_id[:8]
    domain = {**(company.get("domainName") or {}), "primaryLinkLabel": "Sitio de prueba", "secondaryLinks": [{"url": f"https://anita-{suffix}.example.com/catalogo", "label": "Catálogo de prueba"}]}
    emails = {"primaryEmail": f"ana-{suffix}@example.com", "additionalEmails": [f"extra-{suffix}@example.com"]}
    phones = {**(person.get("phones") or {}), "additionalPhones": [{"number": "2025550143", "callingCode": "+1", "countryCode": "US"}]}
    name = {"firstName": "Ana", "lastName": "Prueba"}
    await client.update_company(company_id, {"domainName": domain})
    await client.update_person(person_id, {"name": name, "emails": emails, "phones": phones})
    seeded = await client.get_person(person_id)
    service = CRMService(client)
    await service.update_company(company_id, website=domain["primaryLinkUrl"] + "/contacto")
    await service.update_person(person_id, first_name="Ana María", email=f"ana-corregida-{suffix}@example.com", phone="+12025550144")
    edited_company, edited_person = await client.get_company(company_id), await client.get_person(person_id)
    preserved = {
        "enlaces secundarios": edited_company["domainName"]["secondaryLinks"] == domain["secondaryLinks"],
        "etiqueta web": edited_company["domainName"]["primaryLinkLabel"] == domain["primaryLinkLabel"],
        "correos secundarios": edited_person["emails"]["additionalEmails"] == seeded["emails"]["additionalEmails"],
        "teléfonos secundarios": edited_person["phones"]["additionalPhones"] == seeded["phones"]["additionalPhones"],
        "apellido": edited_person["name"]["lastName"] == seeded["name"]["lastName"],
        "empresa del contacto": edited_person["companyId"] == seeded["companyId"],
    }
    # Dejar los primarios que terminó usando la conversación; conservar secundarios.
    await service.update_company(company_id, website=domain["primaryLinkUrl"])
    original_phone = phones["primaryPhoneCallingCode"] + phones["primaryPhoneNumber"]
    await service.update_person(person_id, first_name="Ana", email=emails["primaryEmail"], phone=original_phone)
    return {"checks": preserved, "company_after_edit": edited_company, "person_after_edit": edited_person}


async def run(real=False):
    load_environment()
    validate_config()
    settings = get_settings()
    suffix = uuid4().hex[:8]
    sample = {"company": f"PRUEBA Finca Actualizacion {suffix}", "corrected_company": f"PRUEBA Finca Corregida {suffix}", "website": f"https://anita-{suffix}.example.com", "phone": "+12025550142"}
    turns = [
        f"Soy Ana Prueba de {sample['company']}. Quiero cotizar alimento para 450 gallinas de postura. Por ahora no deseo dar correo ni teléfono; registre mi solicitud con lo que le conté.",
        f"Ahora sí le puedo dar mi teléfono: {sample['phone']}. Ese es el número de contacto para la solicitud que acaba de registrar.",
        f"Una corrección: el nombre correcto de mi finca es {sample['corrected_company']} y su web es {sample['website']}. Es la misma finca que le dije antes.",
        "Y corríjame la cantidad: son 500 gallinas de postura, no 450. Es la misma solicitud.",
        "El monto de esa oportunidad es 1500000.50 COP y quiero que cambie su etapa a NEGOTIATION.",
        "Una última precisión: son 550 gallinas de postura, no 500. Eso es todo.",
    ]
    calls, dialogue, problems = [], [], []
    async with aiohttp.ClientSession() as http:
        client = FixtureClient(settings.twenty_base_url if real else "https://crm.example.com", settings.twenty_api_key if real else "test-key", http, sample, real)
        if real:
            client.checkpoint = VERIFICATIONS_DIR / "actualizaciones-twenty-parcial.json"
            client.save_checkpoint()
        model = openai.realtime.RealtimeModel(model=settings.openai_model, api_key=settings.openai_api_key, base_url="https://api.openai.com/v1", modalities=["text"], input_audio_transcription=None, turn_detection=None, tool_choice="auto", http_session=http)
        async with AgentSession(llm=model, turn_handling={"turn_detection": "manual"}, max_tool_steps=8) as session:
            @session.on("function_tools_executed")
            def collect(event):
                for call, output in zip(event.function_calls, event.function_call_outputs):
                    calls.append({"name": call.name, "arguments": call.arguments, "output": output.output, "is_error": output.is_error})

            await session.start(agent=Anita(CRMService(client)))
            for index, user in enumerate(turns):
                before = len(calls)
                async with asyncio.timeout(100):
                    result = await session.run(user_input=user)
                messages = [event.item.text_content for event in result.events if getattr(event, "item", None) is not None and getattr(event.item, "role", None) == "assistant" and event.item.text_content]
                dialogue.append({"user": user, "assistant": messages, "tools": calls[before:]})
                if index == 0:
                    if set(client.targets) != {"companies", "people", "opportunities"}:
                        problems.append("No creó los tres registros antes de la corrección.")
                        break
                    initial = await client.get_person(client.targets["people"])
                    if (initial.get("phones") or {}).get("primaryPhoneNumber"):
                        problems.append("Inventó un teléfono durante el alta.")
                print(f"Turno {index + 1}: " + ", ".join(call["name"] for call in calls[before:]), flush=True)

        composites = await verify_composites(client) if real and len(client.targets) == 3 else None
        if composites:
            problems += ["No conservó " + label for label, passed in composites["checks"].items() if not passed]
        final = {}
        for collection, record_id in client.targets.items():
            final[collection] = await client._one(collection, record_id)

    if len(final) == 3:
        company, person, opportunity = (final[name] for name in ("companies", "people", "opportunities"))
        checks = {
            "empresa corregida": company["name"] == sample["corrected_company"],
            "web corregida": (company.get("domainName") or {}).get("primaryLinkUrl") == sample["website"],
            "teléfono tardío": (person.get("phones") or {}).get("primaryPhoneNumber") == "2025550142" and (person.get("phones") or {}).get("primaryPhoneCallingCode") == "+1",
            "cantidad corregida": "550" in (opportunity.get("requirement") or "") and "postura" in (opportunity.get("requirement") or "").casefold(),
            "etapa conservada": opportunity.get("stage") == "NEGOTIATION",
            "monto conservado": opportunity.get("amount") == {"amountMicros": 1500000500000, "currencyCode": "COP"},
            "relaciones conservadas": person.get("companyId") == company["id"] == opportunity.get("companyId") and opportunity.get("pointOfContactId") == person["id"],
            "sin duplicar altas": sum(request["method"] == "POST" for request in client.requests) == 3,
            "tres tools de edición": {"actualizar_empresa", "actualizar_persona", "actualizar_oportunidad"}.issubset({call["name"] for call in calls if not call["is_error"]}),
        }
        problems += [label for label, passed in checks.items() if not passed]
    if any(call["is_error"] for call in calls):
        problems.append("Hubo errores de herramientas; revisar el diálogo.")
    report = {"checked_at_utc": datetime.now(timezone.utc).isoformat(), "mode": "Realtime texto + Twenty real; solo tres registros ficticios nuevos" if real else "Realtime texto + REST simulado; sin escrituras a Twenty", "sample": sample, "dialogue": dialogue, "requests": client.requests, "records": final, "composites": composites, "problems": problems, "limitations": "No prueba audio, memoria entre llamadas, autorización por productor ni concurrencia entre procesos."}
    output = VERIFICATIONS_DIR / ("actualizaciones-twenty.json" if real else "actualizaciones-realtime.json")
    output.parent.mkdir(exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print("PASS" if not problems else "FAIL: " + "; ".join(problems), output, flush=True)
    if problems:
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--twenty", action="store_true", help="Escribe tres registros ficticios nuevos en Twenty y los conserva para revisión.")
    asyncio.run(run(parser.parse_args().twenty))
