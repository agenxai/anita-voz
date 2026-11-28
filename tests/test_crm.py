import asyncio
import unittest
from unittest.mock import AsyncMock
from types import SimpleNamespace

import aiohttp

from anita.integrations.twenty import TwentyClient
from anita.services.crm import CRMError, CRMService, money_data, phone_data

COMPANY = "11111111-1111-4111-8111-111111111111"
OTHER_COMPANY = "22222222-2222-4222-8222-222222222222"
PERSON = "33333333-3333-4333-8333-333333333333"
OPPORTUNITY = "44444444-4444-4444-8444-444444444444"


class CRMServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.http = aiohttp.ClientSession()
        self.repository = TwentyClient("https://crm.example.com", "test-key", self.http)
        self.repository._request = AsyncMock()
        self.crm = CRMService(self.repository)

    async def asyncTearDown(self):
        await self.http.close()

    def test_money_exact_and_currency_required(self):
        self.assertEqual(money_data("1500000.50", "cop"), {"amountMicros": 1500000500000, "currencyCode": "COP"})
        for value, currency in [("1.500.000", "COP"), ("-1", "COP"), ("NaN", "COP"), ("10", ""), ("", "COP"), ("1", "XYZ")]:
            with self.subTest(value=value), self.assertRaises(CRMError):
                money_data(value, currency)

    def test_phone_requires_country_and_normalizes(self):
        self.assertEqual(phone_data("+57 300 555 0100"), {"primaryPhoneNumber": "3005550100", "primaryPhoneCallingCode": "+57", "primaryPhoneCountryCode": "CO"})
        with self.assertRaises(CRMError):
            phone_data("3005550100")

    def test_phone_preserves_significant_zero_and_rejects_invalid_or_extension(self):
        self.assertEqual(phone_data("+39 06 6982")["primaryPhoneNumber"], "066982")
        for value in ("+57 0000000000", "+57 3005550100 ext. 23"):
            with self.subTest(value=value), self.assertRaises(CRMError):
                phone_data(value)

    async def test_invalid_relation_never_requests(self):
        with self.assertRaises(CRMError):
            await self.crm.create_person("Ana", "Prueba", "../people")
        self.repository._request.assert_not_awaited()

    async def test_company_reuses_existing_without_post(self):
        self.repository._request.return_value = {"data": {"companies": [{"id": COMPANY, "name": "Granja"}]}}
        result = await self.crm.create_company("Granja")
        self.assertEqual(result["estado"], "existente")
        self.assertEqual(result["registro"]["id"], COMPANY)
        self.assertTrue(all(call.args[0] == "GET" for call in self.repository._request.await_args_list))

    async def test_ambiguous_company_does_not_create(self):
        self.repository._request.return_value = {"data": {"companies": [{"id": COMPANY}, {"id": OTHER_COMPANY}]}}
        with self.assertRaisesRegex(CRMError, "varias empresas"):
            await self.crm.create_company("Granja")
        self.assertEqual(self.repository._request.await_count, 1)

    async def test_company_rejects_conflicting_name_or_website(self):
        for record in (
            {"id": COMPANY, "name": "Granja", "domainName": {"primaryLinkUrl": "https://other.example.com"}},
            {"id": COMPANY, "name": "Otra Granja", "domainName": {"primaryLinkUrl": "https://granja.example.com"}},
        ):
            with self.subTest(record=record):
                self.repository._request.reset_mock()
                self.repository._request.return_value = {"data": {"companies": [record]}}
                with self.assertRaisesRegex(CRMError, "otro nombre o sitio web"):
                    await self.crm.create_company("Granja", "https://granja.example.com")
                self.assertTrue(all(call.args[0] == "GET" for call in self.repository._request.await_args_list))

    async def test_uncertain_write_is_not_posted_twice(self):
        post_count = 0
        async def request(method, path, **kwargs):
            nonlocal post_count
            if method == "GET":
                return {"data": {"companies": []}}
            post_count += 1
            raise CRMError("Respuesta incierta", outcome_unknown=True)
        self.repository._request.side_effect = request
        for _ in range(2):
            with self.assertRaises(CRMError):
                await self.crm.create_company("Granja")
        self.assertEqual(post_count, 1)

    async def test_null_post_response_is_uncertain_and_not_repeated(self):
        async def request(method, path, **kwargs):
            return {"data": {"companies": []}} if method == "GET" else {"data": None}
        self.repository._request.side_effect = request
        for _ in range(2):
            with self.assertRaises(CRMError) as error:
                await self.crm.create_company("Granja")
            self.assertTrue(error.exception.outcome_unknown)
        self.assertEqual(sum(call.args[0] == "POST" for call in self.repository._request.await_args_list), 1)

    async def test_person_with_same_email_different_company_is_not_duplicated(self):
        self.repository._request.side_effect = [
            {"data": {"company": {"id": COMPANY}}},
            {"data": {"people": [{"id": PERSON, "companyId": OTHER_COMPANY}]}},
        ]
        with self.assertRaisesRegex(CRMError, "asociación"):
            await self.crm.create_person("Ana", "Prueba", COMPANY, "ana@example.com")
        self.assertTrue(all(call.args[0] == "GET" for call in self.repository._request.await_args_list))

    async def test_person_without_identifiers_does_not_merge_same_name(self):
        self.repository._request.side_effect = [
            {"data": {"company": {"id": COMPANY}}},
            {"data": {"people": [{"id": PERSON, "companyId": COMPANY}]}},
        ]
        with self.assertRaisesRegex(CRMError, "correo o teléfono"):
            await self.crm.create_person("Ana", "Prueba", COMPANY)

    async def test_person_shared_phone_with_different_name_or_email_is_rejected(self):
        for first, existing_email in (("Otra", "ana@example.com"), ("Ana", "other@example.com")):
            self.repository._request.reset_mock()
            record = {"id": PERSON, "companyId": COMPANY, "name": {"firstName": first, "lastName": "Prueba"}, "emails": {"primaryEmail": existing_email}, "phones": phone_data("+573005550100")}
            self.repository._request.side_effect = [
                {"data": {"company": {"id": COMPANY}}},
                {"data": {"people": []}},
                {"data": {"people": [record]}},
            ]
            with self.subTest(first=first, email=existing_email), self.assertRaisesRegex(CRMError, "datos son diferentes"):
                await self.crm.create_person("Ana", "Prueba", COMPANY, "ana@example.com", "+573005550100")
            self.assertTrue(all(call.args[0] == "GET" for call in self.repository._request.await_args_list))

    async def test_opportunity_rejects_contact_from_other_company(self):
        self.repository._request.side_effect = [
            {"data": {"company": {"id": COMPANY}}},
            {"data": {"person": {"id": PERSON, "companyId": OTHER_COMPANY}}},
        ]
        with self.assertRaisesRegex(CRMError, "no está asociada"):
            await self.crm.create_opportunity("Negocio", COMPANY, PERSON)
        self.assertTrue(all(call.args[0] == "GET" for call in self.repository._request.await_args_list))

    async def test_opportunity_existing_with_other_amount_is_not_changed(self):
        self.repository._request.side_effect = [
            {"data": {"company": {"id": COMPANY}}},
            {"data": {"opportunities": [{"id": OPPORTUNITY, "stage": "NEW", "amount": {"amountMicros": 1000000, "currencyCode": "COP"}}]}},
        ]
        with self.assertRaisesRegex(CRMError, "otros datos"):
            await self.crm.create_opportunity("Negocio", COMPANY, amount="2", currency="COP")

    async def test_concurrent_same_company_creates_only_once(self):
        records = []
        async def request(method, path, **kwargs):
            await asyncio.sleep(0)
            if method == "GET":
                return {"data": {"companies": records.copy()}}
            record = {"id": COMPANY, **kwargs["json"]}
            records.append(record)
            return {"data": {"createCompany": record}}
        self.repository._request.side_effect = request
        results = await asyncio.gather(self.crm.create_company("Granja"), self.crm.create_company("Granja"))
        self.assertEqual(len(records), 1)
        self.assertEqual({result["estado"] for result in results}, {"creado", "existente"})


class HttpErrorTests(unittest.IsolatedAsyncioTestCase):
    async def test_api_error_does_not_echo_server_body_or_key(self):
        class Response:
            status = 403
            async def __aenter__(self): return self
            async def __aexit__(self, *args): return None
            async def json(self): return {"message": "credential test-secret should never be echoed"}
        class Session:
            def request(self, *args, **kwargs): return Response()
        crm = TwentyClient("https://crm.example.com", "test-secret", Session())
        with self.assertRaises(CRMError) as result:
            await crm._request("POST", "companies", json={"name": "Prueba"})
        self.assertNotIn("test-secret", str(result.exception))
        self.assertFalse(result.exception.outcome_unknown)

    async def test_agent_reports_uncertain_write_to_model(self):
        from anita.tools.crm import CRMTools
        from livekit.agents.llm import ToolError
        crm = SimpleNamespace(create_company=AsyncMock(side_effect=CRMError("Twenty no pudo completar la operación.", outcome_unknown=True)))
        with self.assertRaisesRegex(ToolError, "Resultado incierto.*puede haberse completado"):
            await CRMTools(lambda: crm)._crm_call("create_company", name="Granja")


if __name__ == "__main__":
    unittest.main()
