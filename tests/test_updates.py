"""Ediciones parciales, relaciones y resultados inciertos sin APIs externas."""

import asyncio
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import AsyncMock, Mock

import aiohttp

from anita.assistant import Anita
from anita.integrations.twenty import TwentyClient
from anita.services.crm import CRMError, CRMService, phone_data
from tests.test_crm import COMPANY, OTHER_COMPANY, PERSON, OPPORTUNITY

OTHER = "55555555-5555-4555-8555-555555555555"


class UpdateTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.records = {
            "company": {"id": COMPANY, "name": "Finca Uno", "domainName": {"primaryLinkUrl": "https://old.example.com", "primaryLinkLabel": "Web", "secondaryLinks": [{"url": "https://extra.example.com", "label": "Catálogo"}]}},
            "person": {"id": PERSON, "name": {"firstName": "Ana", "lastName": "Prueba"}, "companyId": COMPANY, "emails": {"primaryEmail": "ana@example.com", "additionalEmails": ["extra@example.com"]}, "phones": {"additionalPhones": [{"number": "3005550101", "callingCode": "+57", "countryCode": "CO"}]}},
            "opportunity": {"id": OPPORTUNITY, "name": "Cotización", "requirement": "Alimento para 450 gallinas de postura", "companyId": COMPANY, "pointOfContactId": PERSON, "stage": "NEGOTIATION", "amount": {"amountMicros": 1500000000000, "currencyCode": "COP"}, "source": "AI_AGENT"},
        }
        self.repository = SimpleNamespace()
        for kind in self.records:
            async def get(record_id, kind=kind):
                return deepcopy(self.records[kind])
            async def update(record_id, payload, kind=kind):
                self.assertEqual(record_id, self.records[kind]["id"])
                self.records[kind].update(deepcopy(payload))
                return deepcopy(self.records[kind])
            setattr(self.repository, "get_" + kind, AsyncMock(side_effect=get))
            setattr(self.repository, "update_" + kind, AsyncMock(side_effect=update))
        for method in ("find_companies", "find_companies_by_website", "find_people_by_email", "find_people_by_phone", "find_opportunities"):
            setattr(self.repository, method, AsyncMock(return_value=[]))
        self.crm = CRMService(self.repository)

    def assert_no_writes(self):
        for kind in self.records:
            getattr(self.repository, "update_" + kind).assert_not_awaited()

    async def test_add_late_phone_keeps_same_person_and_secondary_numbers(self):
        before = deepcopy(self.records["person"])
        result = await self.crm.update_person(PERSON, phone="+57 300 555 0100")
        self.assertEqual(result["estado"], "actualizado")
        self.assertEqual(result["registro"]["id"], PERSON)
        record_id, payload = self.repository.update_person.call_args.args
        self.assertEqual(record_id, PERSON)
        self.assertEqual(payload, {"phones": {**before["phones"], **phone_data("+573005550100")}})
        for field in ("id", "name", "emails", "companyId"):
            self.assertEqual(self.records["person"][field], before[field])

    async def test_partial_person_name_and_email_keep_other_subfields(self):
        await self.crm.update_person(PERSON, first_name="Ana María", email="NUEVO@EXAMPLE.COM")
        self.assertEqual(self.records["person"]["name"], {"firstName": "Ana María", "lastName": "Prueba"})
        self.assertEqual(self.records["person"]["emails"], {"primaryEmail": "nuevo@example.com", "additionalEmails": ["extra@example.com"]})
        self.assertEqual(set(self.repository.update_person.call_args.args[1]), {"name", "emails"})

    async def test_company_web_preserves_label_and_secondary_links(self):
        previous = deepcopy(self.records["company"]["domainName"])
        await self.crm.update_company(COMPANY, website="new.example.com")
        self.assertEqual(self.records["company"]["domainName"], {**previous, "primaryLinkUrl": "https://new.example.com"})
        self.assertEqual(set(self.repository.update_company.call_args.args[1]), {"domainName"})

    async def test_company_name_is_an_edit_of_the_same_id(self):
        await self.crm.update_company(COMPANY, name="Finca Dos")
        self.repository.update_company.assert_awaited_once_with(COMPANY, {"name": "Finca Dos"})

    async def test_invalid_website_is_a_controlled_error_without_writes(self):
        for website in ("https://[broken", "https://example.com:abc", "https://example.com:65536", "https://example com", "https://-bad.example.com"):
            with self.subTest(website=website), self.assertRaisesRegex(CRMError, "URL válida"):
                await self.crm.update_company(COMPANY, website=website)
        self.assert_no_writes()

    async def test_requirement_correction_keeps_stage_amount_contact_and_source(self):
        previous = deepcopy(self.records["opportunity"])
        await self.crm.update_opportunity(OPPORTUNITY, requirement="Alimento para 500 gallinas de postura")
        self.repository.update_opportunity.assert_awaited_once_with(OPPORTUNITY, {"requirement": "Alimento para 500 gallinas de postura"})
        for field in ("id", "companyId", "pointOfContactId", "stage", "amount", "source", "name"):
            self.assertEqual(self.records["opportunity"][field], previous[field])

    async def test_explicit_opportunity_fields_are_validated_and_applied(self):
        await self.crm.update_opportunity(OPPORTUNITY, name="Cotización corregida", amount="2000000.50", currency="COP", stage="PROPOSAL_SENT", person_id=PERSON)
        self.assertEqual(self.records["opportunity"]["amount"], {"amountMicros": 2000000500000, "currencyCode": "COP"})
        self.assertEqual(self.records["opportunity"]["stage"], "PROPOSAL_SENT")
        self.assertNotIn("companyId", self.repository.update_opportunity.call_args.args[1])

    async def test_same_values_are_noop_for_all_entities(self):
        results = [await self.crm.update_person(PERSON, email="ana@example.com"), await self.crm.update_company(COMPANY, name="Finca Uno"), await self.crm.update_opportunity(OPPORTUNITY, stage="NEGOTIATION")]
        self.assertEqual({r["estado"] for r in results}, {"sin_cambios"})
        self.assert_no_writes()

    async def test_noop_does_not_fail_on_preexisting_duplicates(self):
        self.records["person"]["phones"].update(phone_data("+573005550100"))
        finders = ("find_companies", "find_companies_by_website", "find_people_by_email", "find_people_by_phone", "find_opportunities")
        for finder in finders:
            getattr(self.repository, finder).return_value = [{"id": OTHER}]
        results = [await self.crm.update_company(COMPANY, name="Finca Uno", website="https://old.example.com"), await self.crm.update_person(PERSON, email="ana@example.com", phone="+573005550100"), await self.crm.update_opportunity(OPPORTUNITY, name="Cotización")]
        self.assertEqual({result["estado"] for result in results}, {"sin_cambios"})
        for finder in finders:
            getattr(self.repository, finder).assert_not_awaited()
        self.assert_no_writes()

    async def test_no_fields_and_empty_fields_never_erase_data(self):
        cases = [("update_person", (PERSON,), {}), ("update_company", (COMPANY,), {}), ("update_opportunity", (OPPORTUNITY,), {}), ("update_person", (PERSON,), {"phone": ""}), ("update_person", (PERSON,), {"email": " "}), ("update_person", (PERSON,), {"last_name": ""}), ("update_company", (COMPANY,), {"name": ""}), ("update_company", (COMPANY,), {"website": ""}), ("update_opportunity", (OPPORTUNITY,), {"requirement": ""}), ("update_opportunity", (OPPORTUNITY,), {"amount": "", "currency": ""})]
        for method, args, kwargs in cases:
            with self.subTest(method=method, kwargs=kwargs), self.assertRaises(CRMError):
                await getattr(self.crm, method)(*args, **kwargs)
        self.assert_no_writes()

    async def test_invalid_inputs_never_write(self):
        cases = [("update_person", ("../people",), {"phone": "+573005550100"}), ("update_person", (PERSON,), {"phone": "3005550100"}), ("update_person", (PERSON,), {"email": "bad"}), ("update_opportunity", (OPPORTUNITY,), {"stage": "UNKNOWN"}), ("update_opportunity", (OPPORTUNITY,), {"amount": "10"}), ("update_opportunity", (OPPORTUNITY,), {"currency": "COP"}), ("update_opportunity", (OPPORTUNITY,), {"amount": "10", "currency": "XYZ"}), ("update_opportunity", (OPPORTUNITY,), {"person_id": ""})]
        for method, args, kwargs in cases:
            with self.subTest(method=method, kwargs=kwargs), self.assertRaises(CRMError):
                await getattr(self.crm, method)(*args, **kwargs)
        self.assert_no_writes()

    async def test_identifier_conflicts_never_merge_another_record(self):
        cases = [("find_companies", "update_company", COMPANY, {"name": "Otra"}), ("find_companies_by_website", "update_company", COMPANY, {"website": "other.example.com"}), ("find_people_by_email", "update_person", PERSON, {"email": "other@example.com"}), ("find_people_by_phone", "update_person", PERSON, {"phone": "+573005550100"}), ("find_opportunities", "update_opportunity", OPPORTUNITY, {"name": "Otra"})]
        for finder, method, record_id, kwargs in cases:
            mock = getattr(self.repository, finder)
            mock.return_value = [{"id": OTHER}]
            with self.subTest(method=method, kwargs=kwargs), self.assertRaisesRegex(CRMError, "otro registro"):
                await getattr(self.crm, method)(record_id, **kwargs)
            mock.return_value = []
        self.assert_no_writes()

    async def test_contact_from_other_company_is_rejected(self):
        self.records["person"]["companyId"] = OTHER_COMPANY
        with self.assertRaisesRegex(CRMError, "no está asociada"):
            await self.crm.update_opportunity(OPPORTUNITY, person_id=PERSON)
        self.assert_no_writes()

    async def test_opportunity_without_company_fails_as_a_tool_error(self):
        self.records["opportunity"]["companyId"] = None
        with self.assertRaisesRegex(CRMError, "ID real"):
            await self.crm.update_opportunity(OPPORTUNITY, requirement="500 gallinas")
        self.assert_no_writes()

    async def test_tools_route_to_updates_and_disable_interruptions(self):
        agent = Anita(self.crm)
        context = SimpleNamespace(disallow_interruptions=Mock())
        for name, arguments in [("actualizar_persona", {"persona_id": PERSON, "telefono": "+573005550100"}), ("actualizar_empresa", {"empresa_id": COMPANY, "nombre": "Finca Dos"}), ("actualizar_oportunidad", {"oportunidad_id": OPPORTUNITY, "necesidad": "Alimento para 500 gallinas"})]:
            tool = next(t for t in agent.tools if t.info.name == name)
            result = await tool(context=context, **arguments)
            self.assertEqual(result["estado"], "actualizado")
        self.assertEqual(context.disallow_interruptions.call_count, 3)


class PatchRepositoryTests(unittest.IsolatedAsyncioTestCase):
    async def test_patch_uses_expected_route_and_reads_back_before_confirming(self):
        for collection, singular, key, record_id in [("companies", "company", "updateCompany", COMPANY), ("people", "person", "updatePerson", PERSON), ("opportunities", "opportunity", "updateOpportunity", OPPORTUNITY)]:
            client = TwentyClient("https://crm.example.com", "test-key", object())
            payload = {"name": "Corregido"}
            record = {"id": record_id, **payload}
            client._request = AsyncMock(side_effect=[{"data": {key: record}}, {"data": {singular: record}}])
            result = await client._update(collection, record_id, payload)
            self.assertEqual(result, record)
            self.assertEqual(client._request.call_args_list[0].args, ("PATCH", f"{collection}/{record_id}"))
            self.assertEqual(client._request.call_args_list[0].kwargs, {"json": payload})
            self.assertEqual(client._request.call_args_list[1].args, ("GET", f"{collection}/{record_id}"))

    async def test_readback_accepts_server_default_subfields(self):
        client = TwentyClient("https://crm.example.com", "test-key", object())
        phones = phone_data("+573005550100")
        record = {"id": PERSON, "phones": {**phones, "additionalPhones": []}}
        client._request = AsyncMock(side_effect=[{"data": {"updatePerson": record}}, {"data": {"person": record}}])
        self.assertEqual((await client.update_person(PERSON, {"phones": phones}))["id"], PERSON)

    async def test_invalid_patch_response_and_failed_verification_block_repeat(self):
        faults = [None, {"id": OTHER}, {"id": PERSON}]
        for response in faults:
            client = TwentyClient("https://crm.example.com", "test-key", object())
            client._request = AsyncMock(side_effect=[{"data": {"updatePerson": response}}, {"data": {"person": {"id": PERSON, "phones": {}}}}])
            with self.subTest(response=response), self.assertRaises(CRMError) as error:
                await client.update_person(PERSON, {"phones": phone_data("+573005550100")})
            self.assertTrue(error.exception.outcome_unknown)
            with self.assertRaises(CRMError):
                await client.update_person(PERSON, {"phones": phone_data("+573005550101")})
            self.assertEqual(sum(c.args[0] == "PATCH" for c in client._request.await_args_list), 1)

    async def test_failed_read_after_successful_patch_is_uncertain(self):
        client = TwentyClient("https://crm.example.com", "test-key", object())
        client._request = AsyncMock(side_effect=[{"data": {"updatePerson": {"id": PERSON}}}, CRMError("Lectura fallida")])
        with self.assertRaises(CRMError) as error:
            await client.update_person(PERSON, {"phones": phone_data("+573005550100")})
        self.assertTrue(error.exception.outcome_unknown)

    async def test_cancelled_patch_blocks_blind_resend(self):
        for after_patch in (False, True):
            client = TwentyClient("https://crm.example.com", "test-key", object())
            responses = [{"data": {"updateCompany": {"id": COMPANY}}}] if after_patch else []
            client._request = AsyncMock(side_effect=[*responses, asyncio.CancelledError()])
            with self.subTest(after_patch=after_patch), self.assertRaises(asyncio.CancelledError):
                await client.update_company(COMPANY, {"name": "Corregido"})
            with self.assertRaises(CRMError) as error:
                await client.update_company(COMPANY, {"name": "Otro"})
            self.assertTrue(error.exception.outcome_unknown)
            self.assertEqual(client._request.await_count, 2 if after_patch else 1)

    async def test_read_reconciles_applied_unknown_update_before_next_edit(self):
        client = TwentyClient("https://crm.example.com", "test-key", object())
        client._request = AsyncMock(side_effect=CRMError("Timeout", outcome_unknown=True))
        with self.assertRaises(CRMError):
            await client.update_company(COMPANY, {"name": "Nombre corregido"})
        first = {"id": COMPANY, "name": "Nombre corregido"}
        second = {**first, "domainName": {"primaryLinkUrl": "https://finca.example.com"}}
        client._request = AsyncMock(side_effect=[{"data": {"company": first}}, {"data": {"updateCompany": second}}, {"data": {"company": second}}])
        await client.get_company(COMPANY)
        await client.update_company(COMPANY, {"domainName": second["domainName"]})
        self.assertFalse(client._pending_updates)
        self.assertFalse(client._uncertain)
        self.assertEqual(sum(c.args[0] == "PATCH" for c in client._request.await_args_list), 1)

    async def test_read_does_not_unblock_an_unverified_update(self):
        client = TwentyClient("https://crm.example.com", "test-key", object())
        client._request = AsyncMock(side_effect=CRMError("Timeout", outcome_unknown=True))
        with self.assertRaises(CRMError):
            await client.update_company(COMPANY, {"name": "Nombre corregido"})
        client._request = AsyncMock(return_value={"data": {"company": {"id": COMPANY, "name": "Nombre anterior"}}})
        await client.get_company(COMPANY)
        with self.assertRaises(CRMError):
            await client.update_company(COMPANY, {"name": "Otra corrección"})
        self.assertTrue(client._pending_updates)
        self.assertTrue(all(c.args[0] == "GET" for c in client._request.await_args_list))

    async def test_patch_network_errors_are_uncertain_and_not_retried(self):
        class Response:
            def __init__(self, fault): self.status = {"5xx": 500, "redirect": 302}.get(fault, 200)
            async def __aenter__(self): return self
            async def __aexit__(self, *args): return None
            async def json(self): raise ValueError("invalid JSON")
        class HTTP:
            def __init__(self, fault): self.fault, self.calls = fault, 0
            def request(self, *args, **kwargs):
                self.calls += 1
                if self.fault == "timeout": raise asyncio.TimeoutError()
                if self.fault == "disconnect": raise aiohttp.ServerDisconnectedError()
                return Response(self.fault)
        for fault in ("timeout", "disconnect", "invalid_json", "5xx", "redirect"):
            http = HTTP(fault)
            client = TwentyClient("https://crm.example.com", "test-key", http)
            for _ in range(2):
                with self.subTest(fault=fault), self.assertRaises(CRMError) as error:
                    await client.update_company(COMPANY, {"name": "Corregido"})
                self.assertTrue(error.exception.outcome_unknown)
            self.assertEqual(http.calls, 1)


class FixtureBoundaryTests(unittest.IsolatedAsyncioTestCase):
    def make_client(self):
        from scripts.probar_actualizaciones import FixtureClient
        return FixtureClient("https://crm.example.com", "test-key", object(), {"company": "PRUEBA Finca Uno"})

    async def test_fixture_cannot_edit_preexisting_ids(self):
        client = self.make_client()
        client._request = AsyncMock()
        with self.assertRaisesRegex(CRMError, "preexistentes"):
            await client.update_person(PERSON, {"phones": phone_data("+573005550100")})
        client._request.assert_not_awaited()

    async def test_fixture_requires_its_own_created_relations(self):
        client = self.make_client()
        client._request = AsyncMock()
        for collection, payload in [("people", {"name": {"firstName": "Ana", "lastName": "Prueba"}}), ("opportunities", {}), ("companies", {"name": "Cliente Real"})]:
            with self.subTest(collection=collection), self.assertRaises(CRMError):
                await client._create(collection, payload)
        client._request.assert_not_awaited()

    async def test_checkpoint_preserves_progress_before_a_network_failure(self):
        class HTTP:
            def request(self, *args, **kwargs): raise asyncio.TimeoutError()
        client = self.make_client()
        client.real, client._session = True, HTTP()
        client.targets["companies"] = COMPANY
        with tempfile.TemporaryDirectory() as directory:
            client.checkpoint = Path(directory) / "partial.json"
            with self.assertRaises(CRMError):
                await client._request("PATCH", f"companies/{COMPANY}", json={"name": "PRUEBA Finca Dos"})
            report = json.loads(client.checkpoint.read_text())
        self.assertEqual(report["targets"], {"companies": COMPANY})
        self.assertEqual(report["requests"][0]["method"], "PATCH")

    async def test_fixture_and_production_service_complete_the_late_phone_flow(self):
        client = self.make_client()
        service = CRMService(client)
        company = (await service.create_company("PRUEBA Finca Uno"))["registro"]["id"]
        person = (await service.create_person("Ana Prueba", "", company))["registro"]["id"]
        opportunity = (await service.create_opportunity("Alimento", company, person, "450 gallinas", "10", "COP", "NEGOTIATION"))["registro"]["id"]
        await service.update_person(person, phone="+12025550142")
        await service.update_company(company, name="PRUEBA Finca Dos")
        await service.update_opportunity(opportunity, requirement="550 gallinas")
        self.assertEqual((await client.get_person(person))["companyId"], company)
        record = await client.get_opportunity(opportunity)
        self.assertEqual(record["stage"], "NEGOTIATION")
        self.assertEqual(record["amount"], {"amountMicros": 10000000, "currencyCode": "COP"})
        self.assertEqual(record["pointOfContactId"], person)
        self.assertEqual(sum(r["method"] == "POST" for r in client.requests), 3)
        from scripts.probar_actualizaciones import verify_composites
        await service.update_company(company, website="https://finca.example.com")
        result = await verify_composites(client)
        self.assertTrue(all(result["checks"].values()))


if __name__ == "__main__":
    unittest.main()
