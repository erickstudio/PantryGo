import importlib.util
import io
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch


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


class HttpTests(unittest.TestCase):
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
        with patch.object(recipes, "find_meal", new=meal_mock) as run, \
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
        endpoint = self.request(nutrition, {"ingredient": "100g chicken breast", "lang": "fr"})
        mocked = AsyncMock(return_value={"status": "completed", "calories": 165, "nutrients": [], "latency_ms": 30})
        with patch.object(nutrition, "analyze_edamam_nutrition", new=mocked):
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


if __name__ == "__main__":
    unittest.main(verbosity=2)
