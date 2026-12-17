"""Pruebas ASGI de protecciones HTTP, sin sockets, datos reales o BD externa."""

import asyncio
from dataclasses import replace
import json
import os
from pathlib import Path
import secrets
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import HTTPException, Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
from config import Settings, database_url

TEST_TOKEN = secrets.token_urlsafe(32)
with patch.dict(os.environ, {"DATABASE_URL": "sqlite+pysqlite:///:memory:",
                             "PYTHON_DOTENV_DISABLED": "1", "OPTIMIS_API_TOKEN": TEST_TOKEN}):
    from api.app import create_app
from db.session import get_db


async def exchange(app, path="/", method="GET", body=b"", headers=None, query=b"", chunks=None, receive_override=None):
    messages = []
    chunks = list(chunks) if chunks is not None else [body]
    actual_headers = [(b"host", b"localhost")] if headers is None else list(headers)
    index = 0

    async def receive():
        nonlocal index
        if index < len(chunks):
            data = chunks[index]
            index += 1
            return {"type": "http.request", "body": data, "more_body": index < len(chunks)}
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)

    await app({"type": "http", "asgi": {"version": "3.0", "spec_version": "2.3"},
               "http_version": "1.1", "scheme": "http", "method": method, "path": path,
               "raw_path": path.encode(), "root_path": "", "query_string": query,
               "headers": actual_headers, "server": ("localhost", 80), "client": ("127.0.0.1", 12345)}, receive_override or receive, send)
    start = next(message for message in messages if message["type"] == "http.response.start")
    return start["status"], dict(start["headers"]), b"".join(message.get("body", b"") for message in messages if message["type"] == "http.response.body")


def auth_headers(*extra):
    return [(b"host", b"localhost"), (b"authorization", b"Bearer " + TEST_TOKEN.encode()), *extra]


class ConfigurationSecurityTests(unittest.TestCase):
    def test_missing_and_placeholder_tokens_fail_closed(self):
        for value in ("", "CAMBIAR_TOKEN", "a" * 43, "ñ" * 43):
            with self.subTest(length=len(value)), self.assertRaises(RuntimeError):
                Settings(api_token=value)

    def test_credentials_have_no_repr_and_database_has_no_default(self):
        self.assertNotIn(TEST_TOKEN, repr(Settings(api_token=TEST_TOKEN)))
        with patch.dict(os.environ, {"PYTHON_DOTENV_DISABLED": "1", "DATABASE_URL": ""}):
            with self.assertRaisesRegex(RuntimeError, "DATABASE_URL"):
                database_url()

    def test_cors_hosts_and_body_configuration_are_explicit(self):
        for origins in (("*",), ("https://site.test/path",), ("https://user:pass@site.test",), ("https://site.test?secret=x",)):
            with self.subTest(origins=origins), self.assertRaises(RuntimeError):
                Settings(api_token=TEST_TOKEN, cors_origins=origins)
        with self.assertRaises(RuntimeError):
            Settings(api_token=TEST_TOKEN, allowed_hosts=("*",))
        with self.assertRaises(RuntimeError):
            Settings(api_token=TEST_TOKEN, max_body_bytes=16_777_217)


class ApiSecurityTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.settings = Settings(api_token=TEST_TOKEN, max_body_bytes=1024)
        self.app = create_app(self.settings)
        self.app.dependency_overrides[get_db] = lambda: None

        @self.app.post("/echo")
        async def echo(request: Request):
            return {"bytes": len(await request.body())}

    async def test_health_is_public_and_data_requires_authorization_before_db(self):
        status, _headers, body = await exchange(self.app)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "ok")
        with patch("services.proyecto_service.listar_proyectos", return_value=[]) as listing:
            for path in ("/proyectos/", "/proyectos/missing", "/docs", "/openapi.json"):
                status, headers, _body = await exchange(self.app, path)
                self.assertEqual(status, 401)
                self.assertEqual(headers[b"www-authenticate"], b"Bearer")
            listing.assert_not_called()
            status, _headers, body = await exchange(self.app, "/proyectos/", headers=auth_headers())
            self.assertEqual(status, 200)
            self.assertEqual(json.loads(body), [])
            listing.assert_called_once()

    async def test_wrong_duplicate_basic_and_query_tokens_do_not_authenticate(self):
        candidates = [
            [(b"host", b"localhost"), (b"authorization", b"Bearer invalid")],
            auth_headers((b"authorization", b"Bearer " + TEST_TOKEN.encode())),
            [(b"host", b"localhost"), (b"authorization", b"Basic " + TEST_TOKEN.encode())],
            [(b"host", b"localhost")],
        ]
        for headers in candidates:
            status, _headers, _body = await exchange(self.app, "/proyectos/", headers=headers,
                                                    query=b"token=" + TEST_TOKEN.encode())
            self.assertEqual(status, 401)

    async def test_documentation_is_disabled_by_default_and_authenticated_when_enabled(self):
        status, _headers, _body = await exchange(self.app, "/openapi.json", headers=auth_headers())
        self.assertEqual(status, 404)
        app = create_app(replace(self.settings, docs_enabled=True))
        status, _headers, body = await exchange(app, "/openapi.json", headers=auth_headers())
        self.assertEqual(status, 200)
        schema = json.loads(body)
        self.assertEqual(schema["components"]["securitySchemes"]["OperatorToken"]["scheme"], "bearer")
        self.assertIn({"OperatorToken": []}, schema["paths"]["/proyectos/"]["get"]["security"])

    async def test_allowlisted_cors_preflight_does_not_require_token(self):
        app = create_app(replace(self.settings, cors_origins=("https://frontend.test",)))
        for origin, expected in ((b"https://frontend.test", 200), (b"https://evil.test", 400)):
            status, headers, _body = await exchange(app, "/proyectos/", "OPTIONS", headers=[
                (b"host", b"localhost"), (b"origin", origin),
                (b"access-control-request-method", b"POST"),
                (b"access-control-request-headers", b"authorization,content-type"),
            ])
            self.assertEqual(status, expected)
            self.assertNotIn(b"access-control-allow-credentials", headers)
            if expected == 200:
                self.assertEqual(headers[b"access-control-allow-origin"], origin)
            else:
                self.assertNotIn(b"access-control-allow-origin", headers)

    async def test_untrusted_host_is_rejected(self):
        status, _headers, _body = await exchange(self.app, headers=[(b"host", b"evil.test")])
        self.assertEqual(status, 400)

    async def test_health_mutations_do_not_read_unauthenticated_bodies(self):
        async def unreadable():
            raise AssertionError("An unauthenticated body must not be read")
        status, _headers, _body = await exchange(self.app, "/", "POST", receive_override=unreadable)
        self.assertEqual(status, 401)

    async def test_schema_creation_is_explicit_and_runner_closes_with_lifespan(self):
        from db.base import Base
        for enabled in (False, True):
            app = create_app(replace(self.settings, auto_create_schema=enabled))
            with patch.object(Base.metadata, "create_all") as create_schema:
                async with app.router.lifespan_context(app):
                    runner = app.state.planning_jobs
                    self.assertFalse(runner.closed)
                self.assertTrue(runner.closed)
            self.assertEqual(create_schema.call_count, int(enabled))

    async def test_slow_body_has_a_total_deadline(self):
        app = create_app(replace(self.settings, body_timeout_seconds=0.01))
        async def slow():
            await asyncio.sleep(0.1)
            return {"type": "http.request", "body": b"{}", "more_body": False}
        status, _headers, _body = await exchange(app, "/echo", "POST", receive_override=slow,
            headers=auth_headers((b"content-type", b"application/json")))
        self.assertEqual(status, 408)

    async def test_declared_and_chunked_oversized_bodies_never_reach_handler(self):
        for extra, chunks in (([(b"content-length", b"1025")], [b"small"]),
                              ([], [b"x" * 700, b"y" * 700])):
            status, _headers, _body = await exchange(self.app, "/echo", "POST", chunks=chunks,
                headers=auth_headers((b"content-type", b"application/json"), *extra))
            self.assertEqual(status, 413)
        status, _headers, body = await exchange(self.app, "/echo", "POST", chunks=[b"{}"],
                                               headers=auth_headers((b"content-type", b"application/json")))
        self.assertEqual((status, json.loads(body)["bytes"]), (200, 2))

    async def test_malformed_lengths_non_json_and_compression_are_rejected(self):
        cases = [([(b"content-length", b"-1")], 400),
                 ([(b"content-length", b"bad")], 400),
                 ([(b"content-type", b"text/plain")], 415),
                 ([(b"content-type", b"application/json"), (b"content-encoding", b"gzip")], 415)]
        for extra, expected in cases:
            status, _headers, _body = await exchange(self.app, "/echo", "POST", body=b"{}", headers=auth_headers(*extra))
            self.assertEqual(status, expected)

    async def test_validation_does_not_echo_input(self):
        marker = "PRIVATE_SYNTHETIC_INPUT"
        status, _headers, body = await exchange(self.app, "/proyectos/", "POST",
            body=json.dumps({"nombre": marker, "sede_central": {"private": marker}}).encode(),
            headers=auth_headers((b"content-type", b"application/json")))
        self.assertEqual(status, 422)
        self.assertNotIn(marker.encode(), body)
        self.assertNotIn(b'"input"', body)

    async def test_unexpected_error_is_generic_in_response_and_logs(self):
        @self.app.get("/failure")
        async def failure():
            raise RuntimeError("PRIVATE_SYNTHETIC_INPUT")
        with self.assertLogs("optimis.security", level="ERROR") as captured:
            status, _headers, body = await exchange(self.app, "/failure", headers=auth_headers())
        self.assertEqual(status, 500)
        self.assertNotIn(b"PRIVATE_SYNTHETIC_INPUT", body)
        self.assertNotIn("PRIVATE_SYNTHETIC_INPUT", " ".join(captured.output))
        self.assertNotIn("Traceback", " ".join(captured.output))

    async def test_saturated_planning_endpoint_rejects_before_database_access(self):
        async def occupied(_project_id, _parameters):
            raise HTTPException(429, "Ocupado.", headers={"Retry-After": "1"})
        self.app.state.planning_jobs = SimpleNamespace(run_planning_job=occupied)
        with patch("services.proyecto_service.obtener_proyecto_o_404", side_effect=AssertionError("No request DB access")):
            status, headers, _body = await exchange(self.app, "/proyectos/DEMO/optimizar", "POST", body=b"{}",
                headers=auth_headers((b"content-type", b"application/json")))
        self.assertEqual(status, 429)
        self.assertEqual(headers[b"retry-after"], b"1")

    async def test_business_responses_and_errors_do_not_cache(self):
        status, headers, _body = await exchange(self.app, "/proyectos/")
        self.assertEqual(status, 401)
        self.assertEqual(headers[b"cache-control"], b"no-store")
        self.assertEqual(headers[b"x-content-type-options"], b"nosniff")


if __name__ == "__main__":
    unittest.main()
