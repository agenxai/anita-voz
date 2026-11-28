"""Reglas del CRM y contrato interno; conserva el comportamiento anterior."""

import asyncio
from ipaddress import IPv6Address
import re
from decimal import Decimal
from typing import Any, Literal, Protocol
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

import phonenumbers
from iso4217 import Currency

Stage = Literal["NEW", "CONTACTED", "PROPOSAL_SENT", "NEGOTIATION", "WON", "LOST"]
STAGES = ("NEW", "CONTACTED", "PROPOSAL_SENT", "NEGOTIATION", "WON", "LOST")


class CRMError(Exception):
    def __init__(self, message: str, *, outcome_unknown: bool = False) -> None:
        super().__init__(message)
        self.outcome_unknown = outcome_unknown


def text(value: str, label: str, *, required: bool = True, maximum: int = 200) -> str:
    value = " ".join(value.split())
    if (required and not value) or len(value) > maximum:
        raise CRMError(f"Revise {label}: debe contener entre 1 y {maximum} caracteres.")
    return value


def identifier(value: str) -> str:
    try:
        return str(UUID(value))
    except (ValueError, AttributeError, TypeError):
        raise CRMError("Use un ID real devuelto por una herramienta del CRM.") from None


def email_address(value: str) -> str:
    value = value.strip().lower()
    if value and (len(value) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", value)):
        raise CRMError("El correo no es válido; confirme su escritura con la persona.")
    return value


def phone_data(value: str) -> dict[str, str]:
    if not value:
        return {}
    if not value.strip().startswith("+"):
        raise CRMError("Confirme el teléfono con indicativo internacional, por ejemplo +57.")
    try:
        number = phonenumbers.parse(value, None)
        if not phonenumbers.is_valid_number(number):
            raise ValueError()
    except (phonenumbers.NumberParseException, ValueError):
        raise CRMError("El teléfono no tiene un formato internacional válido.") from None
    if number.extension:
        raise CRMError("Esta integración no guarda extensiones; confirme un teléfono directo.")
    international = phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)
    return {
        "primaryPhoneNumber": international[len(str(number.country_code)) + 1:],
        "primaryPhoneCallingCode": f"+{number.country_code}",
        "primaryPhoneCountryCode": phonenumbers.region_code_for_number(number) or "",
    }


def money_data(amount: str, currency: str) -> dict[str, Any]:
    amount, currency = amount.strip(), currency.strip().upper()
    if not amount and not currency:
        return {}
    if not re.fullmatch(r"\d+(?:\.\d{1,6})?", amount) or not re.fullmatch(r"[A-Z]{3}", currency):
        raise CRMError("Confirme monto y moneda: use un número sin separadores de miles y moneda ISO, como COP.")
    try:
        Currency(currency)
    except ValueError:
        raise CRMError("La moneda no existe en el catálogo ISO 4217 de esta integración.") from None
    micros = int(Decimal(amount) * 1_000_000)
    if micros > 9_007_199_254_740_991:
        raise CRMError("El monto supera el rango admitido por esta integración.")
    return {"amountMicros": micros, "currencyCode": currency}


def website_address(value: str) -> str:
    value = value.strip()
    if "://" not in value:
        value = "https://" + value
    try:
        url = urlsplit(value)
        host = url.hostname or ""
        url.port  # Acceder valida puertos no numéricos o fuera de rango.
        if ":" in host:
            IPv6Address(host)
        elif host:
            labels = host.rstrip(".").encode("idna").decode("ascii").split(".")
            if any(not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label) for label in labels):
                raise ValueError()
    except (ValueError, UnicodeError):
        raise CRMError("El sitio web de la empresa no es una URL válida.") from None
    if len(value) > 2048 or re.search(r"\s", value) or url.scheme not in {"https", "http"} or not host or url.username or url.password:
        raise CRMError("El sitio web de la empresa no es una URL válida.")
    return urlunsplit((url.scheme.lower(), url.netloc.lower(), url.path.rstrip("/"), url.query, ""))


def same_text(left: str, right: str) -> bool:
    return " ".join(left.split()).casefold() == " ".join(right.split()).casefold()


class CRMOperations(Protocol):
    """Operaciones de negocio que consumen las herramientas, incluido un servicio simulado."""

    async def search_companies(self, name: str) -> dict[str, Any]: ...
    async def search_people(self, email: str) -> dict[str, Any]: ...
    async def create_company(self, name: str, website: str = "") -> dict[str, Any]: ...
    async def create_person(self, first_name: str, last_name: str, company_id: str, email: str = "", phone: str = "") -> dict[str, Any]: ...
    async def create_opportunity(self, name: str, company_id: str, person_id: str = "", requirement: str = "", amount: str = "", currency: str = "", stage: str = "NEW") -> dict[str, Any]: ...
    async def update_company(self, company_id: str, name: str | None = None, website: str | None = None) -> dict[str, Any]: ...
    async def update_person(self, person_id: str, first_name: str | None = None, last_name: str | None = None, email: str | None = None, phone: str | None = None) -> dict[str, Any]: ...
    async def update_opportunity(self, opportunity_id: str, name: str | None = None, requirement: str | None = None, amount: str | None = None, currency: str | None = None, stage: str | None = None, person_id: str | None = None) -> dict[str, Any]: ...


class CRMRepository(Protocol):
    """Lectura/escritura de registros; el adaptador resuelve filtros y payloads del proveedor.

    Los registros usan el contrato de campos actual (id, name, companyId, etc.).
    No abre ni cierra la sesión HTTP que recibe de la aplicación.
    """

    async def find_companies(self, name: str, *, partial: bool = False) -> list[dict[str, Any]]: ...
    async def find_companies_by_website(self, website: str) -> list[dict[str, Any]]: ...
    async def find_people_by_email(self, email: str) -> list[dict[str, Any]]: ...
    async def find_people_by_phone(self, phones: dict[str, str]) -> list[dict[str, Any]]: ...
    async def find_people_by_name(self, first: str, last: str, company_id: str) -> list[dict[str, Any]]: ...
    async def find_opportunities(self, name: str, company_id: str) -> list[dict[str, Any]]: ...
    async def get_company(self, record_id: str) -> dict[str, Any]: ...
    async def get_person(self, record_id: str) -> dict[str, Any]: ...
    async def get_opportunity(self, record_id: str) -> dict[str, Any]: ...
    async def insert_company(self, name: str, website: str) -> dict[str, Any]: ...
    async def insert_person(self, first: str, last: str, company_id: str, email: str, phones: dict[str, str]) -> dict[str, Any]: ...
    async def insert_opportunity(self, name: str, company_id: str, person_id: str, requirement: str, amount: dict[str, Any], stage: str) -> dict[str, Any]: ...
    async def update_company(self, record_id: str, payload: dict[str, Any]) -> dict[str, Any]: ...
    async def update_person(self, record_id: str, payload: dict[str, Any]) -> dict[str, Any]: ...
    async def update_opportunity(self, record_id: str, payload: dict[str, Any]) -> dict[str, Any]: ...


def record_result(kind: str, record: dict[str, Any], status: str) -> dict[str, Any]:
    selected = {"id": record["id"], "nombre": record.get("name")}
    if kind == "person":
        name = record.get("name") or {}
        selected.update(nombre=" ".join(filter(None, [name.get("firstName"), name.get("lastName")])), correo=(record.get("emails") or {}).get("primaryEmail"), empresa_id=record.get("companyId"))
    if kind == "opportunity":
        selected.update(empresa_id=record.get("companyId"), persona_id=record.get("pointOfContactId"), etapa=record.get("stage"), monto=record.get("amount"))
    if status in {"actualizado", "sin_cambios"}:
        if kind == "person":
            selected["telefonos"] = record.get("phones")
        elif kind == "company":
            selected["sitio_web"] = (record.get("domainName") or {}).get("primaryLinkUrl")
        elif kind == "opportunity":
            selected["necesidad"] = record.get("requirement")
    details = {"creado": "Registro creado.", "actualizado": "Actualización verificada en Twenty.", "sin_cambios": "Los datos ya coinciden; no fue necesario escribir."}
    return {"estado": status, "tipo": kind, "registro": selected, "detalle": details.get(status, "El registro ya existía; no se modificaron sus campos.")}


class CRMService:
    """Validación, relaciones y reuso de registros; sin dependencia de LiveKit ni HTTP."""

    def __init__(self, repository: CRMRepository) -> None:
        self._repository = repository
        self._lock = asyncio.Lock()

    async def search_companies(self, name: str) -> dict[str, Any]:
        name = text(name, "nombre de empresa")
        if len(name) < 2:
            raise CRMError("Use al menos dos caracteres para buscar una empresa.")
        records = await self._repository.find_companies(name, partial=True)
        return {"coincidencias": [record_result("company", row, "existente")["registro"] for row in records], "limite": 10}

    async def search_people(self, email: str) -> dict[str, Any]:
        email = email_address(email)
        if not email:
            raise CRMError("Indique el correo de la persona que desea buscar.")
        records = await self._repository.find_people_by_email(email)
        return {"coincidencias": [record_result("person", row, "existente")["registro"] for row in records], "limite": 10}

    async def create_company(self, name: str, website: str = "") -> dict[str, Any]:
        name = text(name, "nombre de empresa")
        if website:
            website = website_address(website)
        async with self._lock:
            matches = await self._repository.find_companies(name)
            if website:
                matches += await self._repository.find_companies_by_website(website)
            matches = list({row["id"]: row for row in matches}.values())
            if len(matches) > 1:
                raise CRMError("Hay varias empresas coincidentes. Busque y aclare cuál corresponde; no se creó otra.")
            if matches:
                previous = matches[0]
                previous_website = (previous.get("domainName") or {}).get("primaryLinkUrl") or ""
                if not same_text(previous.get("name") or "", name) or (
                    website and (not previous_website or website_address(previous_website) != website)
                ):
                    raise CRMError("Ya hay una empresa coincidente con otro nombre o sitio web. Aclare cuál corresponde; no se modificó ni creó otra.")
                return record_result("company", previous, "existente")
            return record_result("company", await self._repository.insert_company(name, website), "creado")

    async def create_person(self, first_name: str, last_name: str, company_id: str, email: str = "", phone: str = "") -> dict[str, Any]:
        company_id = identifier(company_id)
        first_name = text(first_name, "nombres")
        last_name = text(last_name, "apellidos", required=False)
        email, phones = email_address(email), phone_data(phone)
        async with self._lock:
            await self._repository.get_company(company_id)
            matches = []
            if email:
                matches += await self._repository.find_people_by_email(email)
            if phones:
                matches += await self._repository.find_people_by_phone(phones)
            if not email and not phones:
                matches = await self._repository.find_people_by_name(first_name, last_name, company_id)
                if matches:
                    raise CRMError("Ya hay una persona con ese nombre en la empresa. Confirme correo o teléfono para distinguirla.")
            matches = list({row["id"]: row for row in matches}.values())
            if len(matches) > 1:
                raise CRMError("El correo y teléfono coinciden con varias personas. Aclare la identidad antes de crear.")
            if matches:
                if matches[0].get("companyId") != company_id:
                    raise CRMError("Esa persona ya existe sin esa asociación de empresa. No se duplicó ni se cambió su relación.")
                previous = matches[0]
                previous_name = previous.get("name") or {}
                previous_email = (previous.get("emails") or {}).get("primaryEmail") or ""
                previous_phones = previous.get("phones") or {}
                if (
                    not same_text(previous_name.get("firstName") or "", first_name)
                    or (last_name and not same_text(previous_name.get("lastName") or "", last_name))
                    or (email and previous_email.casefold() != email.casefold())
                    or any(str(previous_phones.get(key) or "") != value for key, value in phones.items() if key != "primaryPhoneCountryCode")
                ):
                    raise CRMError("El correo o teléfono coincide con una persona cuyos datos son diferentes. Confirme la identidad; no se duplicó ni actualizó.")
                return record_result("person", matches[0], "existente")
            return record_result("person", await self._repository.insert_person(first_name, last_name, company_id, email, phones), "creado")

    async def create_opportunity(self, name: str, company_id: str, person_id: str = "", requirement: str = "", amount: str = "", currency: str = "", stage: str = "NEW") -> dict[str, Any]:
        company_id = identifier(company_id)
        person_id = identifier(person_id) if person_id else ""
        name, requirement = text(name, "nombre de oportunidad"), text(requirement, "necesidad", required=False, maximum=4000)
        if stage not in STAGES:
            raise CRMError("La etapa no existe en esta integración: " + ", ".join(STAGES))
        amount_data = money_data(amount, currency)
        payload: dict[str, Any] = {"stage": stage}
        if person_id:
            payload["pointOfContactId"] = person_id
        if requirement:
            payload["requirement"] = requirement
        if amount_data:
            payload["amount"] = amount_data
        async with self._lock:
            await self._repository.get_company(company_id)
            if person_id:
                person = await self._repository.get_person(person_id)
                if person.get("companyId") != company_id:
                    raise CRMError("La persona no está asociada a esa empresa. No se creó la oportunidad.")
            matches = await self._repository.find_opportunities(name, company_id)
            if len(matches) > 1:
                raise CRMError("Hay varias oportunidades con ese nombre en la empresa. Aclare cuál corresponde.")
            if matches:
                previous = matches[0]
                for field in ("stage", "pointOfContactId", "amount", "requirement"):
                    if field in payload and previous.get(field) != payload[field]:
                        raise CRMError("Ya hay una oportunidad con ese nombre y otros datos. No se duplicó ni actualizó; aclare el caso.")
                return record_result("opportunity", previous, "existente")
            return record_result("opportunity", await self._repository.insert_opportunity(name, company_id, person_id, requirement, amount_data, stage), "creado")

    async def _apply_update(self, kind: str, record: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        if not payload:
            raise CRMError("Indique al menos un dato concreto para actualizar. No se borran campos.")
        changes = {key: value for key, value in payload.items() if record.get(key) != value}
        if not changes:
            return record_result(kind, record, "sin_cambios")
        updated = await getattr(self._repository, "update_" + kind)(record["id"], changes)
        result = record_result(kind, updated, "actualizado")
        result["campos_actualizados"] = list(changes)
        return result

    @staticmethod
    def _reject_other_matches(records: list[dict[str, Any]], record_id: str) -> None:
        if any(row["id"] != record_id for row in records):
            raise CRMError("El dato coincide con otro registro. Aclare la identidad; no se actualizó ni fusionó.")

    async def update_company(self, company_id: str, name: str | None = None, website: str | None = None) -> dict[str, Any]:
        company_id = identifier(company_id)
        name = text(name, "nombre de empresa") if name is not None else None
        website = website_address(website) if website is not None else None
        async with self._lock:
            previous = await self._repository.get_company(company_id)
            payload = {}
            if name is not None:
                if name != previous.get("name"):
                    self._reject_other_matches(await self._repository.find_companies(name), company_id)
                payload["name"] = name
            if website is not None:
                if website != (previous.get("domainName") or {}).get("primaryLinkUrl"):
                    self._reject_other_matches(await self._repository.find_companies_by_website(website), company_id)
                payload["domainName"] = {**(previous.get("domainName") or {}), "primaryLinkUrl": website}
            return await self._apply_update("company", previous, payload)

    async def update_person(self, person_id: str, first_name: str | None = None, last_name: str | None = None, email: str | None = None, phone: str | None = None) -> dict[str, Any]:
        person_id = identifier(person_id)
        first_name = text(first_name, "nombres") if first_name is not None else None
        last_name = text(last_name, "apellidos") if last_name is not None else None
        if email is not None:
            email = email_address(email)
            if not email:
                raise CRMError("El correo no puede estar vacío; esta herramienta no borra datos.")
        phones = phone_data(phone) if phone is not None else None
        if phones == {}:
            raise CRMError("El teléfono no puede estar vacío; esta herramienta no borra datos.")
        async with self._lock:
            previous = await self._repository.get_person(person_id)
            payload = {}
            if first_name is not None or last_name is not None:
                name = dict(previous.get("name") or {})
                if first_name is not None:
                    name["firstName"] = first_name
                if last_name is not None:
                    name["lastName"] = last_name
                payload["name"] = name
            if email is not None:
                if email != (previous.get("emails") or {}).get("primaryEmail"):
                    self._reject_other_matches(await self._repository.find_people_by_email(email), person_id)
                payload["emails"] = {**(previous.get("emails") or {}), "primaryEmail": email}
            if phones is not None:
                if any((previous.get("phones") or {}).get(key) != value for key, value in phones.items()):
                    self._reject_other_matches(await self._repository.find_people_by_phone(phones), person_id)
                payload["phones"] = {**(previous.get("phones") or {}), **phones}
            return await self._apply_update("person", previous, payload)

    async def update_opportunity(self, opportunity_id: str, name: str | None = None, requirement: str | None = None, amount: str | None = None, currency: str | None = None, stage: str | None = None, person_id: str | None = None) -> dict[str, Any]:
        opportunity_id = identifier(opportunity_id)
        payload: dict[str, Any] = {}
        if name is not None:
            payload["name"] = text(name, "nombre de oportunidad")
        if requirement is not None:
            payload["requirement"] = text(requirement, "necesidad", maximum=4000)
        if stage is not None:
            if stage not in STAGES:
                raise CRMError("La etapa no existe en esta integración: " + ", ".join(STAGES))
            payload["stage"] = stage
        if amount is not None or currency is not None:
            if amount is None or currency is None or not amount.strip() or not currency.strip():
                raise CRMError("Para actualizar el valor indique monto y moneda; no se borra el monto existente.")
            payload["amount"] = money_data(amount, currency)
        if person_id is not None:
            payload["pointOfContactId"] = identifier(person_id)
        async with self._lock:
            previous = await self._repository.get_opportunity(opportunity_id)
            company_id = identifier(previous.get("companyId"))
            await self._repository.get_company(company_id)
            contact_id = payload.get("pointOfContactId", previous.get("pointOfContactId"))
            if contact_id:
                person = await self._repository.get_person(identifier(contact_id))
                if person.get("companyId") != company_id:
                    raise CRMError("La persona no está asociada a la empresa de la oportunidad. No se actualizó.")
            if name is not None and payload["name"] != previous.get("name"):
                self._reject_other_matches(await self._repository.find_opportunities(payload["name"], company_id), opportunity_id)
            if "amount" in payload:
                payload["amount"] = {**(previous.get("amount") or {}), **payload["amount"]}
            return await self._apply_update("opportunity", previous, payload)
