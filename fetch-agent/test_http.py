import asyncio
import importlib.util
import io
import json
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

spec = importlib.util.spec_from_file_location("pantrygo_recipes_api", Path(__file__).resolve().parents[1] / "api" / "recipes.py")
recipes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recipes)


class HttpTests(unittest.TestCase):
    def request(self, payload, content_type="application/json"):
        raw = json.dumps(payload).encode()
        endpoint = recipes.handler.__new__(recipes.handler)
        endpoint.headers = {"Content-Type": content_type, "Content-Length": str(len(raw))}
        endpoint.rfile = io.BytesIO(raw)
        endpoint.wfile = io.BytesIO()
        endpoint.send_response = Mock()
        endpoint.send_header = Mock()
        endpoint.end_headers = Mock()
        return endpoint

    def test_rejects_invalid_content_type(self):
        endpoint = self.request({"query": "pollo"}, "text/plain")
        endpoint.do_POST()
        endpoint.send_response.assert_called_once_with(415)

    def test_rejects_non_string_and_oversized_query(self):
        for value in [[], None, "", "x" * 601]:
            endpoint = self.request({"query": value})
            endpoint.do_POST()
            endpoint.send_response.assert_called_once_with(400)

    def test_returns_provider_data_without_telemetry(self):
        endpoint = self.request({"query": "pollo, arroz"})
        with patch.object(recipes, "find_meal", new=AsyncMock(return_value={"status": "completed", "recipe_name": "Fixture recipe"})) as run:
            endpoint.do_POST()
        endpoint.send_response.assert_called_once_with(200)
        self.assertEqual(json.loads(endpoint.wfile.getvalue())["recipe_name"], "Fixture recipe")
        run.assert_awaited_once_with("pollo, arroz")

    def test_provider_failure_is_not_success(self):
        endpoint = self.request({"query": "pollo"})
        with patch.object(recipes, "find_meal", new=AsyncMock(side_effect=RuntimeError("fixture failure"))):
            endpoint.do_POST()
        endpoint.send_response.assert_called_once_with(503)
        self.assertNotIn("fixture failure", endpoint.wfile.getvalue().decode())


if __name__ == "__main__":
    unittest.main(verbosity=2)
