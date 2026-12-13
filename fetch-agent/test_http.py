import importlib.util
import io
import json
import os
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

from uagents_core.contrib.protocols.chat import (
    ChatAcknowledgement,
    ChatMessage,
    TextContent,
)
from uagents_core.identity import Identity
from uagents_core.models import Model
from uagents_core.utils.messages import generate_message_envelope


import rate_limiter


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / "api" / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


recipes = _load("pantrygo_recipes_api", "recipes.py")
health = _load("pantrygo_health_api", "health.py")
products = _load("pantrygo_products_api", "products.py")
nutrition = _load("pantrygo_nutrition_api", "nutrition.py")
chat = _load("pantrygo_chat_api", "chat.py")
agent_api = _load("pantrygo_agent_api", "agent.py")


class HttpTests(unittest.TestCase):
    def setUp(self):
        rate_limiter.reset_limiter()

    def request(self, mod, payload, content_type="application/json"):
        raw = json.dumps(payload).encode()
        endpoint = mod.handler.__new__(mod.handler)
        endpoint.headers = {"Content-Type": content_type, "Content-Length": str(len(raw))}
        endpoint.rfile = io.BytesIO(raw)
        endpoint.wfile = io.BytesIO()
        endpoint.send_response = Mock()
        endpoint.send_header = Mock()
        endpoint.end_headers = Mock()
        return endpoint

    def test_health_endpoint_returns_languages_and_providers(self):
        endpoint = health.handler.__new__(health.handler)
        endpoint.wfile = io.BytesIO()
        endpoint.send_response = Mock()
        endpoint.send_header = Mock()
        endpoint.end_headers = Mock()
        endpoint.do_GET()
        endpoint.send_response.assert_called_once_with(200)
        payload = json.loads(endpoint.wfile.getvalue())
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["languages"], ["es", "en", "pt", "fr"])
        self.assertIn("themealdb", payload["providers"])
        self.assertIn("openfoodfacts", payload["providers"])
        self.assertIn("edamam_recipes", payload["providers"])
        self.assertIn("edamam_nutrition", payload["providers"])
        self.assertIn("agent", payload)
        self.assertIn("llm_provider", payload["agent"])

    def test_rejects_invalid_content_type(self):
        endpoint = self.request(recipes, {"query": "pollo"}, "text/plain")
        endpoint.do_POST()
        endpoint.send_response.assert_called_once_with(415)

    def test_rejects_non_string_and_oversized_query(self):
        for value in [[], None, "", "x" * 601]:
            endpoint = self.request(recipes, {"query": value})
            endpoint.do_POST()
            endpoint.send_response.assert_called_once_with(400)

    def test_returns_provider_data_with_multi_api_aggregation(self):
        endpoint = self.request(recipes, {"query": "pollo, arroz", "lang": "pt"})
        meal_mock = AsyncMock(return_value={
            "status": "completed",
            "recipe_name": "Fixture recipe",
            "pantry": ["chicken_breast", "rice"],
            "latency_ms": 120,
        })
        edamam_mock = AsyncMock(return_value={"status": "auth_error", "http_status": 401, "recipes": [], "latency_ms": 50})
        off_mock = AsyncMock(return_value={"status": "completed", "products": [{"code": "123", "name": "Chicken"}], "latency_ms": 90})
        with patch.dict(os.environ, {"EDAMAM_RECIPES_ENABLED": "true", "RECIPES_ENRICH_PRODUCTS": "true"}), \
             patch.object(recipes, "find_meal", new=meal_mock) as run, \
             patch.object(recipes, "search_edamam_recipes", new=edamam_mock), \
             patch.object(recipes, "search_openfoodfacts", new=off_mock):
            endpoint.do_POST()
        endpoint.send_response.assert_called_once_with(200)
        body = json.loads(endpoint.wfile.getvalue())
        self.assertEqual(body["recipe_name"], "Fixture recipe")
        self.assertEqual(body["lang"], "pt")
        self.assertEqual(body["providers"]["edamam_recipes"]["status"], "auth_error")
        self.assertEqual(body["products"][0]["name"], "Chicken")
        run.assert_awaited_once_with("pollo, arroz", lang="pt")

    def test_provider_failure_is_not_success(self):
        endpoint = self.request(recipes, {"query": "pollo"})
        with patch.object(recipes, "find_meal", new=AsyncMock(side_effect=RuntimeError("fixture failure"))):
            endpoint.do_POST()
        endpoint.send_response.assert_called_once_with(503)
        self.assertNotIn("fixture failure", endpoint.wfile.getvalue().decode())

    def test_recipe_link_lookup_returns_the_requested_recipe_or_not_found(self):
        payload = {"recipe_id": "53453", "query": "pollo, arroz", "lang": "es"}
        recipe = {"id": "53453", "recipe_name": "Fixture recipe"}
        with patch.object(recipes, "find_meal_by_id", new=AsyncMock(side_effect=[recipe, None])) as lookup:
            found = self.request(recipes, payload)
            found.do_POST()
            found.send_response.assert_called_once_with(200)
            self.assertEqual(json.loads(found.wfile.getvalue()), {"recipe": recipe})
            lookup.assert_awaited_once_with("53453", "pollo, arroz")

            missing = self.request(recipes, {"recipe_id": "999999"})
            missing.do_POST()
            missing.send_response.assert_called_once_with(404)

            invalid = self.request(recipes, {"recipe_id": "https://example.com"})
            invalid.do_POST()
            invalid.send_response.assert_called_once_with(400)
            self.assertEqual(lookup.await_count, 2)

    def test_products_endpoint_returns_openfoodfacts_results(self):
        endpoint = self.request(products, {"query": "chicken", "lang": "en"})
        mocked = AsyncMock(return_value={"status": "completed", "products": [{"code": "99", "name": "Chicken"}], "latency_ms": 40})
        with patch.object(products, "search_openfoodfacts", new=mocked):
            endpoint.do_POST()
        endpoint.send_response.assert_called_once_with(200)
        body = json.loads(endpoint.wfile.getvalue())
        self.assertEqual(body["products"][0]["name"], "Chicken")
        self.assertEqual(body["lang"], "en")

    def test_nutrition_endpoint_returns_structured_status(self):
        disabled_ep = self.request(nutrition, {"ingredient": "100g chicken breast", "lang": "es"})
        with patch.dict(os.environ, {"EDAMAM_NUTRITION_ENABLED": "false"}):
            disabled_ep.do_POST()
        disabled_ep.send_response.assert_called_once_with(200)
        self.assertEqual(json.loads(disabled_ep.wfile.getvalue())["status"], "disabled")

        endpoint = self.request(nutrition, {"ingredient": "100g chicken breast", "lang": "fr"})
        mocked = AsyncMock(return_value={"status": "completed", "calories": 165, "nutrients": [], "latency_ms": 30})
        with patch.dict(os.environ, {"EDAMAM_NUTRITION_ENABLED": "true"}), \
             patch.object(nutrition, "analyze_edamam_nutrition", new=mocked):
            endpoint.do_POST()
        endpoint.send_response.assert_called_once_with(200)
        body = json.loads(endpoint.wfile.getvalue())
        self.assertEqual(body["calories"], 165)
        self.assertEqual(body["lang"], "fr")

    def test_chat_endpoint_validates_and_returns_agent_turn(self):
        bad_ctype = self.request(chat, {"message": "hola"}, "text/plain")
        bad_ctype.do_POST()
        bad_ctype.send_response.assert_called_once_with(415)

        empty_req = self.request(chat, {"message": "   "})
        empty_req.do_POST()
        empty_req.send_response.assert_called_once_with(400)

        ok_req = self.request(chat, {"message": "Tengo pollo", "pantry": ["Pollo", "Arroz"], "lang": "es"})
        mocked = AsyncMock(return_value={
            "status": "completed",
            "reply": "Te recomiendo Belgian Waterzooi Chicken.",
            "agent_engine": "asi1",
            "recipes": [],
            "tool_trace": [],
        })
        with patch.object(chat, "run_agent_turn", new=mocked):
            ok_req.do_POST()
        ok_req.send_response.assert_called_once_with(200)
        body = json.loads(ok_req.wfile.getvalue())
        self.assertEqual(body["agent_engine"], "asi1")

    def test_agent_webhook_get_status_unconfigured_and_configured(self):
        with patch.dict(
            os.environ,
            {"AGENT_SEED": "", "AGENT_SEED_PHRASE": "", "MS_INGEST_KEY": ""},
            clear=False,
        ):
            ep = agent_api.handler.__new__(agent_api.handler)
            ep.path = "/api/agent"
            ep.wfile = io.BytesIO()
            ep.send_response = Mock()
            ep.send_header = Mock()
            ep.end_headers = Mock()
            ep.do_GET()
            ep.send_response.assert_called_once_with(200)
            body = json.loads(ep.wfile.getvalue())
            self.assertEqual(body["status"], "unconfigured")
            self.assertEqual(body["address"], "")
            self.assertFalse(body["endpoint_ready"])

        with patch.dict(
            os.environ,
            {"AGENT_SEED": "fixture-agent-seed-pantrygo-9999", "MS_INGEST_KEY": "fixture-ingest"},
            clear=False,
        ):
            ep = agent_api.handler.__new__(agent_api.handler)
            ep.wfile = io.BytesIO()
            ep.send_response = Mock()
            ep.send_header = Mock()
            ep.end_headers = Mock()
            ep.do_GET()
            ep.send_response.assert_called_once_with(200)
            body = json.loads(ep.wfile.getvalue())
            self.assertEqual(body["status"], "ok")
            self.assertTrue(body["address"].startswith("agent1"))
            self.assertTrue(body["endpoint_ready"])
            self.assertTrue(body["telemetry_ready"])

    def test_agent_webhook_post_signed_chat_ack_and_invalid_envelope(self):
        receiver_seed = "fixture-agent-seed-pantrygo-9999"
        receiver = Identity.from_seed(receiver_seed, 0)
        sender = Identity.from_seed("fixture-external-sender-seed-8888", 0)

        msg = ChatMessage(
            timestamp=datetime.now(timezone.utc),
            msg_id=uuid4(),
            content=[TextContent(type="text", text="Tengo pollo, arroz y ajo")],
        )
        env = generate_message_envelope(
            destination=receiver.address,
            message_schema_digest=Model.build_schema_digest(msg),
            message_body=json.loads(msg.model_dump_json()),
            sender=sender,
        )

        sent = []
        tracked = []

        async def fake_query(text, *, sender="local", track_usage=False, sla_seconds=12.0):
            return f"Receta real para {text}"

        with patch.dict(os.environ, {"AGENT_SEED": receiver_seed}, clear=False):
            code, payload = agent_api.process_agent_envelope(
                env.model_dump_json().encode("utf-8"),
                send_fn=lambda **kw: sent.append(kw),
                track_fn=lambda who: tracked.append(who),
                query_fn=fake_query,
            )

        self.assertEqual(code, 200)
        self.assertEqual(payload["status"], "replied")
        self.assertEqual(payload["address"], receiver.address)
        self.assertEqual(tracked, [sender.address])
        self.assertEqual(len(sent), 2)
        self.assertIsInstance(sent[0]["msg"], ChatAcknowledgement)
        self.assertEqual(sent[0]["msg"].acknowledged_msg_id, msg.msg_id)
        self.assertIsInstance(sent[1]["msg"], ChatMessage)
        self.assertIn("Receta real", sent[1]["msg"].content[0].text)

        ack = ChatAcknowledgement(timestamp=datetime.now(timezone.utc), acknowledged_msg_id=uuid4())
        ack_env = generate_message_envelope(
            destination=receiver.address,
            message_schema_digest=Model.build_schema_digest(ack),
            message_body=json.loads(ack.model_dump_json()),
            sender=sender,
        )
        ack_sent = []
        ack_tracked = []
        with patch.dict(os.environ, {"AGENT_SEED": receiver_seed}, clear=False):
            ack_code, ack_payload = agent_api.process_agent_envelope(
                ack_env.model_dump_json().encode("utf-8"),
                send_fn=lambda **kw: ack_sent.append(kw),
                track_fn=lambda who: ack_tracked.append(who),
            )
        self.assertEqual(ack_code, 200)
        self.assertEqual(ack_payload["status"], "ack_received")
        self.assertEqual(ack_sent, [])
        self.assertEqual(ack_tracked, [])

        bad_env = env.model_copy(update={"signature": "sig0000"})
        with patch.dict(os.environ, {"AGENT_SEED": receiver_seed}, clear=False):
            bad_code, _ = agent_api.process_agent_envelope(bad_env.model_dump_json().encode("utf-8"))
        self.assertEqual(bad_code, 400)

    def test_agent_api_loads_safely_as_vercel_module_name_agent(self):
        import sys

        prev = sys.modules.get("agent")
        try:
            spec = importlib.util.spec_from_file_location(
                "agent",
                Path(__file__).resolve().parents[1] / "api" / "agent.py",
            )
            mod = importlib.util.module_from_spec(spec)
            sys.modules["agent"] = mod
            spec.loader.exec_module(mod)
            self.assertTrue(hasattr(mod, "handler"))
            self.assertTrue(callable(mod.get_agent_status))
        finally:
            if prev is None:
                sys.modules.pop("agent", None)
            else:
                sys.modules["agent"] = prev

    def test_register_agent_on_agentverse_uses_env_and_endpoint(self):
        captured = {}

        def fake_register(**kwargs):
            captured.update(kwargs)
            return True

        with patch.dict(
            os.environ,
            {
                "AGENT_SEED": "",
                "AGENT_SEED_PHRASE": "fixture-agent-seed-pantrygo-9999",
                "AGENTVERSE_KEY": "fixture-agentverse-key",
                "AGENT_NAME": "pantrygo",
                "AGENT_ENDPOINT": "",
            },
            clear=False,
        ):
            res = agent_api.register_agent_on_agentverse(force=True, register_fn=fake_register)

        self.assertTrue(res["registered"])
        self.assertTrue(res["attempted"])
        self.assertEqual(captured["name"], "Pantry")
        self.assertEqual(captured["endpoint"], "https://pantry-go-ochre.vercel.app/api/agent")
        self.assertTrue(captured["active"])

        captured_ci = {}
        with patch.dict(
            os.environ,
            {
                "AGENT_SEED": "",
                "AGENT_SEED_PHRASE": "fixture-agent-seed-pantrygo-9999",
                "AGENTVERSE_KEY": "",
                "AGENTVERSE_API_KEY": "",
                "Agentverse_key": "fixture-mixed-case-key",
            },
            clear=False,
        ):
            res_ci = agent_api.register_agent_on_agentverse(
                force=True,
                register_fn=lambda **kw: captured_ci.update(kw) or True,
            )
        self.assertTrue(res_ci["registered"])
        self.assertEqual(captured_ci["credentials"].agentverse_api_key, "fixture-mixed-case-key")


if __name__ == "__main__":
    unittest.main(verbosity=2)
