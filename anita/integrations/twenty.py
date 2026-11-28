"""Adaptador REST de Twenty: autenticación, filtros, payloads y respuestas HTTP."""

import asyncio
from copy import deepcopy
import hashlib
import json
from typing import Any
from urllib.parse import urlsplit, urlunsplit

import aiohttp

from anita.services.crm import CRMError, identifier


def condition(field: str, value: str, *, partial: bool = False) -> str:
    # El valor se serializa como literal; nunca se recibe una expresión del modelo.
    value = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    if partial:
        value = f"%{value}%"
    return f"{field}[ilike]:{json.dumps(value, ensure_ascii=False)}"


def contains_values(record: dict[str, Any], expected: dict[str, Any]) -> bool:
    """Twenty puede añadir subcampos por defecto; verificar todos los enviados."""
    return all(
        isinstance(record.get(key), dict) and contains_values(record[key], value)
        if isinstance(value, dict) else record.get(key) == value
        for key, value in expected.items()
    )


class TwentyClient:
    """Recibe una sesión HTTP administrada por el llamador."""
    
    def __init__(self, base_url: str, api_key: str, session: aiohttp.ClientSession) -> None:
        url = urlsplit(base_url.strip().rstrip("/"))
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise CRMError("TWENTY_BASE_URL debe ser una URL HTTPS sin credenciales ni parámetros.")
        path = url.path.rstrip("/")
        if path.endswith("/rest"):
            path = path[:-5]
        self.base_url = urlunsplit((url.scheme, url.netloc, path, "", ""))
        self._api_key = api_key.strip()
        if not self._api_key:
            raise CRMError("Falta TWENTY_API_KEY en .env.local.")
        self._session = session
        self._uncertain: set[str] = set()
        self._pending_updates: dict[str, dict[str, Any]] = {}

    async def _request(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        writing = method in {"POST", "PATCH"}
        try:
            async with self._session.request(
                method,
                self.base_url + "/rest/" + path,
                headers={"Authorization": "Bearer " + self._api_key},
                timeout=aiohttp.ClientTimeout(total=20),
                allow_redirects=False,
                **kwargs,
            ) as response:
                if response.status >= 300:
                    messages = {
                        400: "Twenty rechazó los datos. Revise los campos y sus valores.",
                        401: "Twenty rechazó la API key; revise su vigencia.",
                        403: "La API key no tiene permiso para esta operación en Twenty.",
                        404: "El registro o la ruta solicitada no existe en Twenty.",
                        409: "Twenty detectó un conflicto con un registro existente.",
                        429: "Twenty alcanzó su límite de solicitudes; espere antes de continuar.",
                    }
                    raise CRMError(
                        messages.get(response.status, "Twenty no pudo completar la operación."),
                        outcome_unknown=writing and (response.status >= 500 or response.status < 400),
                    )
                result = await response.json()
                if not isinstance(result, dict):
                    raise ValueError()
                return result
        except CRMError:
            raise
        except (asyncio.TimeoutError, aiohttp.ClientError, ValueError):
            raise CRMError(
                "No fue posible confirmar la respuesta de Twenty."
                + (" La escritura puede haberse completado; busque el registro antes de reintentar." if writing else " Intente de nuevo la consulta."),
                outcome_unknown=writing,
            ) from None

    async def _list(self, collection: str, expression: str) -> list[dict[str, Any]]:
        result = await self._request("GET", collection, params={"filter": expression, "limit": 10, "depth": 0})
        data = result.get("data")
        records = data.get(collection) if isinstance(data, dict) else None
        if not isinstance(records, list) or any(not isinstance(row, dict) or not row.get("id") for row in records):
            raise CRMError("Twenty devolvió una lista inesperada; revise el esquema de la API.")
        return records

    async def _one(self, collection: str, record_id: str) -> dict[str, Any]:
        record_id = identifier(record_id)
        key = {"companies": "company", "people": "person", "opportunities": "opportunity"}[collection]
        result = await self._request("GET", f"{collection}/{record_id}", params={"depth": 0})
        data = result.get("data")
        record = data.get(key) if isinstance(data, dict) else None
        if not isinstance(record, dict) or record.get("id") != record_id:
            raise CRMError("No se pudo verificar el registro relacionado en Twenty.")
        target = f"PATCH:{collection}/{record_id}"
        pending = self._pending_updates.get(target)
        if pending is not None and contains_values(record, pending):
            # Esta lectura prueba que la edición incierta sí quedó aplicada.
            self._pending_updates.pop(target)
            self._uncertain.discard(target)
        return record

    async def _create(self, collection: str, payload: dict[str, Any]) -> dict[str, Any]:
        fingerprint = hashlib.sha256((collection + json.dumps(payload, sort_keys=True)).encode()).hexdigest()
        if fingerprint in self._uncertain:
            raise CRMError("Hay una escritura anterior con resultado incierto. Revísela en Twenty antes de repetirla.", outcome_unknown=True)
        key = {"companies": "createCompany", "people": "createPerson", "opportunities": "createOpportunity"}[collection]
        try:
            response = await self._request("POST", collection, json=payload)
            data = response.get("data")
            record = data.get(key) if isinstance(data, dict) else None
            if not isinstance(record, dict) or not record.get("id"):
                raise CRMError("Twenty pudo guardar el registro, pero su respuesta no permite confirmarlo.", outcome_unknown=True)
            return record
        except CRMError as exc:
            if exc.outcome_unknown:
                self._uncertain.add(fingerprint)
            raise

    async def _update(self, collection: str, record_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        record_id = identifier(record_id)
        target = f"PATCH:{collection}/{record_id}"
        if target in self._uncertain:
            raise CRMError("Hay una actualización anterior con resultado incierto sobre este registro. Revísela en Twenty antes de continuar.", outcome_unknown=True)
        key = {"companies": "updateCompany", "people": "updatePerson", "opportunities": "updateOpportunity"}[collection]
        submitted = False
        try:
            response = await self._request("PATCH", f"{collection}/{record_id}", json=payload)
            submitted = True
            data = response.get("data")
            record = data.get(key) if isinstance(data, dict) else None
            if not isinstance(record, dict) or record.get("id") != record_id:
                raise CRMError("Twenty pudo actualizar el registro, pero su respuesta no permite confirmarlo.", outcome_unknown=True)
            # No confirmar una edición solo porque el servidor respondió HTTP 200.
            verified = await self._one(collection, record_id)
            if not contains_values(verified, payload):
                raise CRMError("No se pudieron verificar todos los campos de la actualización.", outcome_unknown=True)
            return verified
        except asyncio.CancelledError:
            # Cancelar la espera no revierte una escritura ya recibida por Twenty.
            self._uncertain.add(target)
            self._pending_updates[target] = deepcopy(payload)
            raise
        except CRMError as exc:
            # Una lectura fallida después del PATCH tampoco prueba que no se escribió.
            if exc.outcome_unknown or submitted:
                self._uncertain.add(target)
                self._pending_updates[target] = deepcopy(payload)
                raise CRMError(str(exc), outcome_unknown=True) from None
            raise

    async def find_companies(self, name: str, *, partial: bool = False) -> list[dict[str, Any]]:
        return await self._list("companies", condition("name", name, partial=partial))

    async def find_companies_by_website(self, website: str) -> list[dict[str, Any]]:
        return await self._list("companies", condition("domainName.primaryLinkUrl", website))

    async def find_people_by_email(self, email: str) -> list[dict[str, Any]]:
        return await self._list("people", condition("emails.primaryEmail", email))

    async def find_people_by_phone(self, phones: dict[str, str]) -> list[dict[str, Any]]:
        return await self._list("people", f'and({condition("phones.primaryPhoneNumber", phones["primaryPhoneNumber"])},{condition("phones.primaryPhoneCallingCode", phones["primaryPhoneCallingCode"])})')

    async def find_people_by_name(self, first: str, last: str, company_id: str) -> list[dict[str, Any]]:
        return await self._list("people", f'and({condition("name.firstName", first)},{condition("name.lastName", last)},companyId[eq]:{json.dumps(company_id)})')

    async def find_opportunities(self, name: str, company_id: str) -> list[dict[str, Any]]:
        return await self._list("opportunities", f'and({condition("name", name)},companyId[eq]:{json.dumps(company_id)})')

    async def get_company(self, record_id: str) -> dict[str, Any]:
        return await self._one("companies", record_id)

    async def get_person(self, record_id: str) -> dict[str, Any]:
        return await self._one("people", record_id)

    async def get_opportunity(self, record_id: str) -> dict[str, Any]:
        return await self._one("opportunities", record_id)

    async def update_company(self, record_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._update("companies", record_id, payload)

    async def update_person(self, record_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._update("people", record_id, payload)

    async def update_opportunity(self, record_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        return await self._update("opportunities", record_id, payload)

    async def insert_company(self, name: str, website: str) -> dict[str, Any]:
        payload: dict[str, Any] = {"name": name}
        if website:
            payload["domainName"] = {"primaryLinkUrl": website}
        return await self._create("companies", payload)

    async def insert_person(self, first: str, last: str, company_id: str, email: str, phones: dict[str, str]) -> dict[str, Any]:
        payload: dict[str, Any] = {"name": {"firstName": first, "lastName": last}, "companyId": company_id}
        if email:
            payload["emails"] = {"primaryEmail": email}
        if phones:
            payload["phones"] = phones
        return await self._create("people", payload)

    async def insert_opportunity(self, name: str, company_id: str, person_id: str, requirement: str, amount: dict[str, Any], stage: str) -> dict[str, Any]:
        payload: dict[str, Any] = {"name": name, "companyId": company_id, "stage": stage, "source": "AI_AGENT"}
        if person_id:
            payload["pointOfContactId"] = person_id
        if requirement:
            payload["requirement"] = requirement
        if amount:
            payload["amount"] = amount
        return await self._create("opportunities", payload)
