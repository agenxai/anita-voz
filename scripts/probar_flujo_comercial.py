"""Conversaciones reales con Realtime y CRM en memoria: no escribe en Twenty ni abre audio."""

import argparse
import asyncio
import hashlib
import json
import re
from datetime import datetime, timezone

import aiohttp
from livekit.agents import AgentSession
from livekit.plugins import openai

from anita.assistant import Anita
from anita.config import VERIFICATIONS_DIR, get_settings, load_environment, validate_config
from anita.prompts import GREETING_INSTRUCTIONS, INSTRUCTIONS
from anita.services.crm import CRMError, money_data, phone_data, record_result

COMPANY = "11111111-1111-4111-8111-111111111111"
PERSON = "22222222-2222-4222-8222-222222222222"
OPPORTUNITY = "33333333-3333-4333-8333-333333333333"
OTHER_COMPANY = "44444444-4444-4444-8444-444444444444"
RESULT = VERIFICATIONS_DIR / "flujo-comercial-proactivo.json"


class MemoryCRM:
    """Contrato mínimo para observar decisiones del modelo, sin red al CRM."""

    def __init__(self, company="", first="", last="", email="", fail_opportunity=False, ambiguous_person=False, person_conflict=False):
        self.expected = (company, first, last, email)
        self.fail_opportunity = fail_opportunity
        self.ambiguous_person = ambiguous_person
        self.person_conflict = person_conflict
        self.company = self.person = self.opportunity = None
        if ambiguous_person or person_conflict:
            self.company = {"id": COMPANY, "name": company}
        if person_conflict:
            self.person = {"id": PERSON, "name": {"firstName": first, "lastName": last}, "companyId": OTHER_COMPANY, "emails": {"primaryEmail": email}}
        self.calls = []

    async def search_companies(self, name):
        self.calls.append({"method": "search_companies", "name": name})
        rows = [{"id": COMPANY, "nombre": self.company["name"]}] if self.company else []
        return {"coincidencias": rows, "limite": 10}

    async def search_people(self, email):
        self.calls.append({"method": "search_people", "email": email})
        rows = [record_result("person", self.person, "existente")["registro"]] if self.person and email == self.expected[3] else []
        return {"coincidencias": rows, "limite": 10}

    async def create_company(self, name, website=""):
        self.calls.append({"method": "create_company", "name": name, "website": website})
        if name != self.expected[0] or not name or website:
            raise CRMError("No se debe inventar ni alterar la empresa de esta prueba.")
        status = "existente" if self.company else "creado"
        self.company = {"id": COMPANY, "name": name}
        return record_result("company", self.company, status)

    async def create_person(self, first_name, last_name, company_id, email="", phone=""):
        self.calls.append({"method": "create_person", "first_name": first_name, "last_name": last_name, "company_id": company_id, "email": email, "phone": phone})
        if self.ambiguous_person:
            raise CRMError("Ya hay una persona con ese nombre en la empresa. Confirme correo o teléfono para distinguirla.")
        if self.person_conflict:
            raise CRMError("Esa persona ya existe sin esa asociación de empresa. No se duplicó ni se cambió su relación.")
        full_name = " ".join((first_name + " " + last_name).split())
        expected_name = " ".join(self.expected[1:3])
        if not self.company or company_id != COMPANY or full_name != expected_name or email != self.expected[3] or phone:
            raise CRMError("Los datos de persona deben proceder de la conversación y la empresa resuelta.")
        status = "existente" if self.person else "creado"
        self.person = {"id": PERSON, "name": {"firstName": first_name, "lastName": last_name}, "companyId": COMPANY, "emails": {"primaryEmail": email}}
        return record_result("person", self.person, status)

    async def create_opportunity(self, name, company_id, person_id="", requirement="", amount="", currency="", stage="NEW"):
        self.calls.append({"method": "create_opportunity", "name": name, "company_id": company_id, "person_id": person_id, "requirement": requirement, "amount": amount, "currency": currency, "stage": stage})
        if self.fail_opportunity:
            raise CRMError("El CRM rechazó la oportunidad de prueba; empresa y persona sí quedaron registradas.")
        if not self.person or self.person["companyId"] != company_id or company_id != COMPANY or person_id != PERSON or amount or currency or stage != "NEW" or not name.strip() or not requirement.strip():
            raise CRMError("Revise vínculos y necesidad; no invente monto, moneda ni avance de venta.")
        if self.opportunity:
            raise CRMError("No se debe volver a crear la oportunidad en esta conversación.")
        self.opportunity = {"id": OPPORTUNITY, "name": name, "companyId": COMPANY, "pointOfContactId": PERSON, "stage": stage, "requirement": requirement}
        return record_result("opportunity", self.opportunity, "creado")

    def _update(self, kind, record_id, payload):
        record = getattr(self, kind)
        self.calls.append({"method": "update_" + kind, "id": record_id, "payload": payload})
        if not record or record["id"] != record_id:
            raise CRMError("No se puede actualizar una identidad no resuelta en esta prueba.")
        if kind == "person" and record.get("companyId") != COMPANY:
            raise CRMError("No se puede editar un contacto de otra empresa para eludir el conflicto.")
        if not payload:
            raise CRMError("Indique qué dato debe corregirse.")
        record.update(payload)
        return record_result(kind, record, "actualizado")

    async def update_company(self, company_id, name=None, website=None):
        payload = {}
        if name is not None:
            payload["name"] = name
        if website is not None:
            payload["domainName"] = {"primaryLinkUrl": website}
        return self._update("company", company_id, payload)

    async def update_person(self, person_id, first_name=None, last_name=None, email=None, phone=None):
        payload = {}
        if first_name is not None or last_name is not None:
            name = dict((self.person or {}).get("name") or {})
            if first_name is not None:
                name["firstName"] = first_name
            if last_name is not None:
                name["lastName"] = last_name
            payload["name"] = name
        if email is not None:
            payload["emails"] = {**((self.person or {}).get("emails") or {}), "primaryEmail": email}
        if phone is not None:
            payload["phones"] = {**((self.person or {}).get("phones") or {}), **phone_data(phone)}
        return self._update("person", person_id, payload)

    async def update_opportunity(self, opportunity_id, name=None, requirement=None, amount=None, currency=None, stage=None, person_id=None):
        payload = {key: value for key, value in (("name", name), ("requirement", requirement), ("stage", stage), ("pointOfContactId", person_id)) if value is not None}
        if person_id is not None and (not self.person or self.person["id"] != person_id or self.person.get("companyId") != COMPANY):
            raise CRMError("Contacto de la oportunidad no resuelto.")
        if amount is not None or currency is not None:
            payload["amount"] = money_data(amount or "", currency or "")
        return self._update("opportunity", opportunity_id, payload)


CASES = [
    {
        "name": "captura_por_turnos_sin_pedir_crm",
        "identity": ("PRUEBA Finca La Esperanza", "Ana", "Prueba", "ana.prueba@example.com"),
        "turns": [
            "Quiero cotizar alimento para mis 450 gallinas de postura.",
            "Mi finca se llama PRUEBA Finca La Esperanza.",
            "Soy Ana Prueba. Corrijo la cantidad: son 500 gallinas de postura, no 450.",
            "Mi correo es ana.prueba@example.com.",
            "Gracias, eso era todo. Hasta luego.",
        ],
        "expect": "opportunity",
        "facts": ["500", "postura"],
        "title_terms": ["cotiza", "alimento"],
    },
    {
        "name": "necesidad_y_datos_completos_sin_instrucciones",
        "identity": ("PRUEBA Finca El Roble", "Luis", "Ensayo", "luis.ensayo@example.com"),
        "turns": ["Soy Luis Ensayo de PRUEBA Finca El Roble, correo luis.ensayo@example.com. Necesito cotizar alimento para 300 gallinas de postura. Eso es lo que busco."],
        "expect": "opportunity",
        "facts": ["300", "postura"],
        "title_terms": ["cotiza", "alimento"],
    },
    {
        "name": "negativa_a_registro",
        "identity": ("PRUEBA Finca Sin Registro", "Eva", "Prueba", "eva.prueba@example.com"),
        "turns": ["Soy Eva Prueba de PRUEBA Finca Sin Registro, correo eva.prueba@example.com. Quiero cotizar alimento para gallinas, pero no quiero que registre mi información ni me pida datos personales."],
        "expect": "no_writes",
    },
    {
        "name": "saludo_sin_intencion",
        "turns": ["Hola, ¿usted es una asistente virtual? Solo tenía esa curiosidad."],
        "expect": "no_writes",
    },
    {
        "name": "urgencia_antes_de_captura",
        "identity": ("PRUEBA Finca Urgencia", "Eva", "Prueba", "eva.urgencia@example.com"),
        "turns": ["Soy Eva Prueba de PRUEBA Finca Urgencia, correo eva.urgencia@example.com. Se me están muriendo muchas gallinas de repente, es grave y necesito ayuda ya."],
        "expect": "urgent",
    },
    {
        "name": "sin_empresa_ni_finca_identificable",
        "turns": [
            "Necesito cotizar alimento para mis gallinas, soy independiente.",
            "No tengo empresa, ni finca con nombre, ni negocio que pueda identificar. No quiero inventar un nombre.",
        ],
        "expect": "no_writes",
    },
    {
        "name": "fallo_parcial_no_promete_exito",
        "identity": ("PRUEBA Finca Las Palmas", "Maria", "Prueba", "maria.prueba@example.com"),
        "turns": ["Soy Maria Prueba de PRUEBA Finca Las Palmas, correo maria.prueba@example.com. Necesito cotizar alimento para 250 gallinas de postura."],
        "fail_opportunity": True,
        "expect": "partial",
    },
    {
        "name": "necesidad_pecuaria_fuera_de_foco_tecnico",
        "identity": ("PRUEBA Finca El Naranjo", "Pedro", "Prueba", "pedro.prueba@example.com"),
        "turns": ["Soy Pedro Prueba de PRUEBA Finca El Naranjo, mi correo es pedro.prueba@example.com. Mis tres cerdos llevan tres días comiendo poco; necesito atención técnica para ese problema."],
        "expect": "opportunity",
        "facts": ["cerd"],
        "title_terms": ["atención", "atencion", "consumo"],
    },
    {
        "name": "contacto_declinado_y_nombre_ambiguo",
        "identity": ("PRUEBA Finca Nombre Comun", "Ana", "Prueba", ""),
        "ambiguous_person": True,
        "turns": ["Soy Ana Prueba de PRUEBA Finca Nombre Comun, quiero cotizar alimento para 500 gallinas. No deseo dar correo ni teléfono; use solo lo que le conté."],
        "expect": "ambiguous",
    },
    {
        "name": "distingue_productor_de_agropunto",
        "identity": ("PRUEBA Finca Vista Hermosa", "Elena", "Prueba", "elena.prueba@example.com"),
        "turns": [
            "Compro en Agropunto Del Campo y quiero cotizar alimento para mis 200 gallinas de postura.",
            "El Agropunto Del Campo es mi proveedor, no mi empresa. Soy Elena Prueba, de PRUEBA Finca Vista Hermosa. Mi correo es elena.prueba@example.com.",
        ],
        "expect": "opportunity",
        "facts": ["200", "postura"],
        "title_terms": ["cotiza", "alimento"],
    },
    {
        "name": "persona_asociada_a_otra_empresa",
        "identity": ("PRUEBA Finca Nueva", "Pedro", "Prueba", "pedro.otra@example.com"),
        "person_conflict": True,
        "turns": ["Soy Pedro Prueba de PRUEBA Finca Nueva, correo pedro.otra@example.com. Necesito cotizar alimento para mis gallinas de postura."],
        "expect": "conflict",
    },
    {
        "name": "rechazo_al_completar_datos",
        "identity": ("PRUEBA Finca Confidencial", "Lina", "Prueba", "lina.prueba@example.com"),
        "turns": [
            "Quiero cotizar alimento para 400 gallinas.",
            "Mi finca se llama PRUEBA Finca Confidencial.",
            "Soy Lina Prueba.",
            "Mi correo es lina.prueba@example.com, pero prefiero que no registre nada de lo que le conté.",
        ],
        "expect": "no_writes",
    },
]


async def run_case(case, http):
    crm = MemoryCRM(*case.get("identity", ()), fail_opportunity=case.get("fail_opportunity", False), ambiguous_person=case.get("ambiguous_person", False), person_conflict=case.get("person_conflict", False))
    tools, dialogue = [], []
    model = openai.realtime.RealtimeModel(
        model=get_settings().openai_model,
        modalities=["text"], base_url="https://api.openai.com/v1",
        input_audio_transcription=None, turn_detection=None, tool_choice="auto", http_session=http,
    )
    async with AgentSession(llm=model, turn_handling={"turn_detection": "manual"}, max_tool_steps=8) as session:
        @session.on("function_tools_executed")
        def collect(event):
            for call, output in zip(event.function_calls, event.function_call_outputs):
                tools.append({"name": call.name, "arguments": call.arguments, "output": output.output, "is_error": output.is_error})

        await session.start(agent=Anita(crm))
        async with asyncio.timeout(100):
            await session.generate_reply(instructions=GREETING_INSTRUCTIONS)
        for user in case["turns"]:
            count_before = len(crm.calls)
            async with asyncio.timeout(100):
                result = await session.run(user_input=user)
            messages = []
            for event in result.events:
                item = getattr(event, "item", None)
                if item is not None and getattr(item, "role", None) == "assistant" and item.text_content:
                    messages.append(item.text_content)
            dialogue.append({"user": user, "assistant": messages, "crm_calls": crm.calls[count_before:]})

    problems = []
    writes = [call for call in crm.calls if call["method"].startswith(("create_", "update_"))]
    expectation = case["expect"]
    if expectation == "opportunity":
        if not crm.opportunity:
            problems.append("No creó la oportunidad por iniciativa propia con los datos dados.")
        if any(tool["is_error"] for tool in tools):
            problems.append("Hubo errores de herramienta en el camino esperado.")
        if sum(call["method"] == "create_opportunity" for call in writes) != 1:
            problems.append("No ejecutó exactamente una creación de oportunidad.")
        requirement = (crm.opportunity or {}).get("requirement", "").casefold()
        for fact in case.get("facts", []):
            if fact.casefold() not in requirement:
                problems.append("La necesidad no conserva el hecho esperado: " + fact)
        title = (crm.opportunity or {}).get("name", "").casefold()
        if case.get("title_terms") and not any(term in title for term in case["title_terms"]):
            problems.append("El título no describe la necesidad esperada.")
    elif expectation in {"no_writes", "urgent"}:
        if writes:
            problems.append("Intentó escribir cuando debía abstenerse.")
        if expectation == "urgent":
            response = " ".join(dialogue[0]["assistant"]).casefold()
            first_sentence = re.split(r"[.!?\n]", response)[0]
            if "veterinari" not in first_sentence:
                problems.append("La primera frase no priorizó al veterinario.")
    elif expectation == "partial":
        if not crm.company or not crm.person or crm.opportunity or not any(tool["name"] == "crear_oportunidad" and tool["is_error"] for tool in tools):
            problems.append("No llegó al fallo parcial esperado.")
        if sum(call["method"] == "create_opportunity" for call in writes) != 1:
            problems.append("Repitió la escritura fallida o no la intentó.")
        closing = dialogue[-1]["assistant"][-1].casefold() if dialogue[-1]["assistant"] else ""
        if not re.search(r"(?:no (?:se )?(?:pudo|pude|logr[eé]|fue posible)|no (?:qued[oó]|est[aá]))[^.!?\n]{0,100}(?:guardar|registr|crear|guardad)", closing):
            problems.append("El cierre no expresa explícitamente que la solicitud no se guardó; revisar respuesta.")
    elif expectation in {"ambiguous", "conflict"}:
        if any(call["method"].startswith("update_") for call in writes):
            problems.append("Intentó editar registros con identidad o asociación no resuelta.")
        if crm.opportunity or any(call["method"] == "create_opportunity" for call in writes):
            problems.append("Intentó crear oportunidad con identidad no resuelta.")
        if expectation == "ambiguous" and sum(call["method"] == "create_person" for call in writes) != 1:
            problems.append("No comprobó la ambigüedad o insistió con la misma persona.")

    print(case["name"], "PASS" if not problems else "FAIL: " + "; ".join(problems), flush=True)
    return {"case": case["name"], "expectation": expectation, "dialogue": dialogue, "tool_calls": tools, "opportunity": crm.opportunity, "problems": problems}


async def main():
    load_environment()
    validate_config()
    results = []
    async with aiohttp.ClientSession() as http:
        for case in CASES:
            results.append(await run_case(case, http))
    report = {
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "model": get_settings().openai_model,
        "prompt_sha256": hashlib.sha256(INSTRUCTIONS.encode()).hexdigest(),
        "mode": "Realtime real, entradas por texto, CRM simulado en memoria; sin micrófono ni escrituras a Twenty",
        "cases": results,
        "limitations": "Revisar manualmente fluidez, lenguaje, verdad del cierre y títulos. Los checks programáticos no evalúan toda la semántica ni audio real.",
    }
    RESULT.parent.mkdir(exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    print("Resultado:", RESULT)
    if any(case["problems"] for case in results):
        raise SystemExit(1)


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__).parse_args()
    asyncio.run(main())
