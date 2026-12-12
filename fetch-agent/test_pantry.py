"""Offline tests: never contact providers or the event's real user counter."""

import asyncio
import json
import os
import unittest
from unittest.mock import patch

import agent
import fetch_users_ping
import meal_tools


MEAL = {"idMeal": "90001", "strMeal": "Fixture chicken and rice", "strIngredient1": "chicken breasts", "strMeasure1": "2", "strIngredient2": "rice", "strMeasure2": "1 cup", "strIngredient3": "garlic", "strMeasure3": "", "strIngredient4": "onion", "strMeasure4": "1"}


class PantryTests(unittest.TestCase):
    def test_spanish_query_and_accent_normalization(self):
        self.assertEqual(meal_tools.parse_pantry("Tengo pollo, arroz y ajo. ¿Qué puedo cocinar?"), ["chicken_breast", "rice", "garlic"])
        self.assertEqual(meal_tools.parse_pantry("atún, brócoli"), ["tuna", "broccoli"])

    def test_exclusions_and_unknown_food_do_not_become_pantry(self):
        self.assertEqual(meal_tools.parse_pantry("No tengo pollo, arroz"), [])
        self.assertEqual(meal_tools.parse_pantry("Tengo pollo sin leche"), [])
        self.assertEqual(meal_tools.parse_pantry("Tengo producto desconocido"), [])

    def test_variants_and_compound_products_are_not_silent_substitutions(self):
        self.assertNotEqual(meal_tools.canonical("brown rice"), meal_tools.canonical("rice"))
        self.assertNotEqual(meal_tools.canonical("almond milk"), meal_tools.canonical("milk"))
        self.assertNotEqual(meal_tools.canonical("brown sugar"), meal_tools.canonical("sugar"))

    def test_complete_ingredients_preserve_missing_measure(self):
        ingredients = meal_tools.ingredients_of(MEAL)
        self.assertEqual(len(ingredients), 4)
        self.assertEqual(ingredients[2]["measure"], "")
        compared = meal_tools.compare_pantry(MEAL, ["chicken_breast", "rice", "garlic"])
        self.assertEqual([item["name"] for item in compared["missing"]], ["onion"])

    def test_real_workflow_shape_from_mock_provider(self):
        calls = []
        def provider(endpoint, query):
            calls.append((endpoint, query))
            return {"meals": [{"idMeal": "90001"}]} if endpoint == "filter.php" else {"meals": [MEAL]}
        with patch("meal_tools._get_json", side_effect=provider):
            result = asyncio.run(meal_tools.find_meal("Tengo pollo, arroz y ajo"))
        self.assertEqual(result["status"], "completed")
        self.assertEqual([call[0] for call in calls], ["filter.php", "lookup.php"])
        self.assertIn("onion (1)", result["text"])
        self.assertIn("https://www.themealdb.com/meal/90001", result["text"])
        self.assertIn("cantidad no indicada", result["text"])

    def test_null_provider_results_are_not_invented(self):
        with patch("meal_tools._get_json", return_value={"meals": None}):
            result = asyncio.run(meal_tools.find_meal("pollo"))
        self.assertEqual(result["status"], "empty")

    def test_failed_details_are_not_marked_completed(self):
        def provider(endpoint, _query):
            if endpoint == "filter.php":
                return {"meals": [{"idMeal": "90001"}]}
            raise RuntimeError("unavailable")
        with patch("meal_tools._get_json", side_effect=provider):
            with self.assertRaises(RuntimeError):
                asyncio.run(meal_tools.find_meal("pollo"))

    def test_sla_guard_and_empty_input(self):
        async def slow(_text):
            await asyncio.sleep(1)
            return {"text": "late"}
        with patch("agent.track_shipmas_user") as tracking:
            reply = asyncio.run(agent.handle_user_query("pollo", worker=slow, sla_seconds=0.02, track_usage=False))
            empty = asyncio.run(agent.handle_user_query(" ", track_usage=True))
        self.assertIn("fallback_timeout", reply)
        self.assertEqual(empty, "")
        tracking.assert_not_called()

    def test_needs_input_status_preserved(self):
        reply = asyncio.run(agent.handle_user_query("anything", track_usage=False))
        self.assertIn("status: needs_input", reply)

    def test_user_counter_hashes_sender_and_uses_correct_project(self):
        with patch.dict(os.environ, {"MS_PROJECT_ID": "pantrygo-143110", "MS_INGEST_KEY": "fixture-ingest-key"}):
            with patch("urllib.request.urlopen") as send:
                fetch_users_ping._post_ping("fixture-agent-address")
        request = send.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(payload["project_id"], "pantrygo-143110")
        self.assertEqual(payload["channel"], "fetch")
        self.assertRegex(payload["hashed_person_id"], r"^u_[0-9a-f]{24}$")
        self.assertNotIn("fixture-agent-address", request.data.decode())


if __name__ == "__main__":
    unittest.main(verbosity=2)
