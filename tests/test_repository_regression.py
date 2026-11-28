"""Compara requests/resultados con el código anterior y verifica fallos HTTP sin red."""

import asyncio
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock

import aiohttp

from anita.integrations.twenty import TwentyClient
from anita.services.crm import CRMError, CRMService


class RepositoryRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_queries_optional_payloads_and_results_match_previous_code(self):
        fixture = json.loads((Path(__file__).parent / "fixtures" / "crm_before_refactor.json").read_text())
        company = "11111111-1111-4111-8111-111111111111"
        ids = {"companies": company, "people": "22222222-2222-4222-8222-222222222222", "opportunities": "33333333-3333-4333-8333-333333333333"}
        keys = {"companies": "createCompany", "people": "createPerson", "opportunities": "createOpportunity"}

        async def response(method, path, **kwargs):
            collection, _, record_id = path.partition("/")
            if method == "POST":
                return {"data": {keys[collection]: {"id": ids[collection], **kwargs["json"]}}}
            if record_id:
                key = {"companies": "company", "people": "person"}[collection]
                return {"data": {key: {"id": record_id, "companyId": company}}}
            return {"data": {collection: []}}

        for case in fixture["cases"]:
            with self.subTest(method=case["method"], arguments=case["arguments"]):
                repository = TwentyClient("https://crm.example.com", "fake-key", object())
                repository._request = AsyncMock(side_effect=response)
                service = CRMService(repository)
                result = await getattr(service, case["method"])(**case["arguments"])
                requests = [{"method": c.args[0], "path": c.args[1], **c.kwargs} for c in repository._request.await_args_list]
                self.assertEqual(requests, case["requests"])
                self.assertEqual(result, case["result"])

    async def test_http_failures_preserve_unknown_post_and_block_resend(self):
        class Response:
            def __init__(self, fault):
                self.fault = fault
                self.status = {"5xx": 500, "redirect": 302}.get(fault, 200)
            async def __aenter__(self): return self
            async def __aexit__(self, *args): return None
            async def json(self): raise ValueError("invalid JSON")

        class HTTP:
            def __init__(self, fault):
                self.fault, self.calls = fault, 0
            def request(self, *args, **kwargs):
                self.calls += 1
                if self.fault == "timeout": raise asyncio.TimeoutError()
                if self.fault == "disconnect": raise aiohttp.ServerDisconnectedError()
                return Response(self.fault)

        for fault in ("timeout", "disconnect", "invalid_json", "5xx", "redirect"):
            with self.subTest(fault=fault):
                http = HTTP(fault)
                repository = TwentyClient("https://crm.example.com", "fake-key", http)
                with self.assertRaises(CRMError) as read_error:
                    await repository._request("GET", "companies")
                self.assertFalse(read_error.exception.outcome_unknown)
                http.calls = 0
                for _ in range(2):
                    with self.assertRaises(CRMError) as write_error:
                        await repository._create("companies", {"name": "Finca"})
                    self.assertTrue(write_error.exception.outcome_unknown)
                self.assertEqual(http.calls, 1)
