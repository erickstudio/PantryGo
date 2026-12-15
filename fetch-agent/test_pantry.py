"""Offline tests: never contact providers or the event's real user counter."""

import asyncio
import io
import json
import os
import unittest
import urllib.error
from unittest.mock import patch

import agent
import culinary_agent
import fetch_users_ping
import llm_client
import meal_tools
import providers
import rate_limiter


MEAL = {"idMeal": "90001", "strMeal": "Fixture chicken and rice", "strIngredient1": "chicken breasts", "strMeasure1": "2", "strIngredient2": "rice", "strMeasure2": "1 cup", "strIngredient3": "garlic", "strMeasure3": "", "strIngredient4": "onion", "strMeasure4": "1"}


class PantryTests(unittest.TestCase):
    def setUp(self):
        rate_limiter.reset_limiter()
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
        self.assertIn("consulta interrumpida", reply)
        self.assertEqual(empty, "")
        tracking.assert_not_called()

    def test_needs_input_reply_asks_for_ingredients(self):
        en_reply = asyncio.run(agent.handle_user_query("anything", track_usage=False))
        self.assertIn("Enter up to 8 ingredients", en_reply)
        self.assertNotIn("status:", en_reply)
        self.assertNotIn("Next actions", en_reply)

        es_reply = asyncio.run(agent.handle_user_query("hola", track_usage=False))
        self.assertIn("Escribe hasta 8 ingredientes", es_reply)
        self.assertNotIn("status:", es_reply)

    def test_agent_replies_in_detected_language_and_defaults_to_english(self):
        self.assertEqual(meal_tools.detect_message_lang("chicken, rice, garlic"), "en")
        self.assertEqual(meal_tools.detect_message_lang("hello"), "en")
        self.assertEqual(meal_tools.detect_message_lang("tengo pollo arroz y salsa de tomate"), "es")
        self.assertEqual(meal_tools.detect_message_lang("tenho frango, arroz e alho"), "pt")
        self.assertEqual(meal_tools.detect_message_lang("j'ai poulet, riz et ail"), "fr")

        with patch("meal_tools._get_json", side_effect=[{"meals": [{"idMeal": "90001"}]}, {"meals": [MEAL]}]):
            en_reply = asyncio.run(agent.handle_user_query("I have chicken, rice and garlic", track_usage=False))
        self.assertTrue(en_reply.startswith("### Pantry\n"))
        self.assertIn("Matched:", en_reply)
        self.assertIn("Missing:", en_reply)
        self.assertIn("https://pantry-go-ochre.vercel.app/app.html?recipe=90001#recipes", en_reply)
        self.assertNotIn("Next steps", en_reply)
        self.assertNotIn("Confirm quantities", en_reply)
        self.assertNotIn("Matched by name", en_reply)
        self.assertNotIn("Data and imagery", en_reply)
        self.assertNotIn("status:", en_reply)

    def test_agent_accepts_ingredients_in_a_sentence_without_commas(self):
        meal = {**MEAL, "strIngredient4": "Tomato Sauce"}
        with patch("meal_tools._get_json", side_effect=[{"meals": [{"idMeal": "90001"}]}, {"meals": [meal]}]):
            result = asyncio.run(agent.run_specialist_task("tengo pollo arroz y salsa de tomate"))

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["pantry"], ["chicken_breast", "rice", "tomato_sauce"])
        self.assertIn("Tomato Sauce", [item["name"] for item in result["matched"]])
        self.assertEqual(result["source_url"], "https://www.themealdb.com/meal/90001")

        async def worker(_text):
            return result

        with patch.dict(os.environ, {"AGENT_NAME": "PantryGo"}):
            reply = asyncio.run(agent.handle_user_query("pollo", worker=worker, track_usage=False))
        self.assertTrue(reply.startswith("### Pantry\n"))
        self.assertIn("https://pantry-go-ochre.vercel.app/app.html?recipe=90001#recipes", reply)
        self.assertNotIn("https://www.themealdb.com/", reply)
        self.assertNotIn("Siguientes pasos", reply)
        self.assertNotIn("Confirma las cantidades", reply)
        self.assertNotIn("Comparación por nombre", reply)
        self.assertNotIn("Datos e imágenes", reply)
        self.assertNotIn("status:", reply)
        self.assertNotIn("latency:", reply)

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

    def test_find_meal_exposes_real_metadata_and_validates_image_url(self):
        valid_meal = {
            **MEAL,
            "strCategory": "Chicken",
            "strArea": "Belgian",
            "strMealThumb": "https://www.themealdb.com/images/media/meals/fixture.jpg",
        }
        unsafe_meal = {
            **MEAL,
            "idMeal": "90002",
            "strMealThumb": "http://example.com/untrusted.jpg",
        }

        def provider_for(meal):
            def _provider(endpoint, _query):
                return {"meals": [{"idMeal": meal["idMeal"]}]} if endpoint == "filter.php" else {"meals": [meal]}
            return _provider

        with patch("meal_tools._get_json", side_effect=provider_for(valid_meal)):
            result = asyncio.run(meal_tools.find_meal("pollo, arroz, ajo"))
        self.assertEqual(result["provider"], "TheMealDB")
        self.assertEqual(result["category"], "Chicken")
        self.assertEqual(result["area"], "Belgian")
        self.assertEqual(result["coverage"], 0.75)
        self.assertEqual(result["candidates_checked"], 1)
        self.assertEqual(result["image_url"], "https://www.themealdb.com/images/media/meals/fixture.jpg")

        with patch("meal_tools._get_json", side_effect=provider_for(unsafe_meal)):
            result_unsafe = asyncio.run(meal_tools.find_meal("pollo, arroz, ajo"))
        self.assertEqual(result_unsafe["image_url"], "")

    def test_user_counter_defaults_project_id_and_sets_ingest_header(self):
        with patch.dict(os.environ, {"MS_PROJECT_ID": "", "MS_INGEST_KEY": "fixture-ingest-key"}):
            with patch("urllib.request.urlopen") as send:
                fetch_users_ping._post_ping("fixture-agent-address")
        request = send.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(payload["project_id"], "pantrygo-143110")
        self.assertEqual(request.unredirected_hdrs.get("X-ms-ingest-key"), "fixture-ingest-key")

    def test_multilingual_pantry_parsing_and_exclusions(self):
        self.assertEqual(
            meal_tools.parse_pantry("I have chicken, rice and garlic"),
            ["chicken_breast", "rice", "garlic"],
        )
        self.assertEqual(
            meal_tools.parse_pantry("Tenho frango, arroz e alho."),
            ["chicken_breast", "rice", "garlic"],
        )
        self.assertEqual(
            meal_tools.parse_pantry("J'ai poulet, riz et ail. Que puis-je cuisiner ?"),
            ["chicken_breast", "rice", "garlic"],
        )
        self.assertEqual(
            meal_tools.parse_pantry("J'ai poulet, riz, ail, huile d'olive"),
            ["chicken_breast", "rice", "garlic", "olive_oil"],
        )
        self.assertEqual(meal_tools.parse_pantry("Tenho frango sem leite"), [])
        self.assertEqual(meal_tools.parse_pantry("J'ai poulet sans lait"), [])

    def test_find_meal_supports_localized_summary(self):
        with patch("meal_tools._get_json", side_effect=lambda ep, _q: {"meals": [{"idMeal": "90001"}]} if ep == "filter.php" else {"meals": [MEAL]}):
            en_res = asyncio.run(meal_tools.find_meal("chicken, rice, garlic", lang="en"))
            pt_res = asyncio.run(meal_tools.find_meal("frango, arroz, alho", lang="pt"))
            fr_res = asyncio.run(meal_tools.find_meal("poulet, riz, ail", lang="fr"))
        self.assertIn("Matched:", en_res["text"])
        self.assertIn("Disponíveis:", pt_res["text"])
        self.assertIn("Disponibles :", fr_res["text"])

    def test_edamam_recipes_handles_missing_key_auth_error_and_hits(self):
        with patch.dict(os.environ, {"EDAMAM_RECIPES_ENABLED": "true", "RAPIDAPI_KEY": ""}):
            unconfigured = asyncio.run(providers.search_edamam_recipes(["chicken_breast"], "chicken"))
        self.assertEqual(unconfigured["status"], "not_configured")

        err_401 = urllib.error.HTTPError("https://example.com", 401, "Unauthorized", {}, io.BytesIO(b"{}"))
        with patch.dict(os.environ, {"EDAMAM_RECIPES_ENABLED": "true", "RAPIDAPI_KEY": "fixture-key"}):
            with patch("providers._http_get_json", side_effect=err_401):
                auth_fail = asyncio.run(providers.search_edamam_recipes(["chicken_breast"], "chicken"))
        self.assertEqual(auth_fail["status"], "auth_error")
        self.assertEqual(auth_fail["http_status"], 401)

        sample_payload = {
            "hits": [
                {
                    "recipe": {
                        "label": "Fixture Garlic Chicken",
                        "source": "Test Kitchen",
                        "url": "https://www.example.com/recipe",
                        "image": "https://www.example.com/img.jpg",
                        "yield": 4,
                        "calories": 1200,
                        "totalTime": 25,
                        "cuisineType": ["Mediterranean"],
                        "mealType": ["lunch/dinner"],
                        "dietLabels": ["Balanced"],
                        "healthLabels": ["Dairy-Free"],
                        "ingredients": [
                            {"food": "chicken breast", "quantity": 2, "measure": "unit"},
                            {"food": "salt", "quantity": 1, "measure": "tsp"},
                        ],
                    }
                }
            ]
        }
        with patch.dict(os.environ, {"EDAMAM_RECIPES_ENABLED": "true", "RAPIDAPI_KEY": "fixture-key"}):
            with patch("providers._http_get_json", return_value=sample_payload):
                ok_res = asyncio.run(providers.search_edamam_recipes(["chicken_breast"], "chicken"))
        self.assertEqual(ok_res["status"], "completed")
        self.assertEqual(ok_res["recipes"][0]["calories_per_serving"], 300)
        self.assertEqual(len(ok_res["recipes"][0]["matched"]), 1)
        self.assertEqual(len(ok_res["recipes"][0]["missing"]), 1)

    def test_edamam_nutrition_handles_auth_error_and_valid_response(self):
        with patch.dict(os.environ, {"EDAMAM_NUTRITION_ENABLED": "true", "RAPIDAPI_KEY": ""}):
            unconfigured = asyncio.run(providers.analyze_edamam_nutrition("100g chicken"))
        self.assertEqual(unconfigured["status"], "not_configured")

        sample_nut = {
            "calories": 165,
            "totalWeight": 100.0,
            "dietLabels": ["LOW_CARB"],
            "healthLabels": ["DAIRY_FREE"],
            "totalNutrients": {
                "ENERC_KCAL": {"label": "Energy", "quantity": 165, "unit": "kcal"},
                "PROCNT": {"label": "Protein", "quantity": 31.02, "unit": "g"},
            },
        }
        with patch.dict(os.environ, {"EDAMAM_NUTRITION_ENABLED": "true", "RAPIDAPI_KEY": "fixture-key"}):
            with patch("providers._http_get_json", return_value=sample_nut):
                res = asyncio.run(providers.analyze_edamam_nutrition("100g chicken breast"))
        self.assertEqual(res["status"], "completed")
        self.assertEqual(res["calories"], 165)
        self.assertEqual(res["nutrients"][1]["quantity"], 31.0)

    def test_openfoodfacts_search_and_barcode_normalize_products(self):
        search_payload = {
            "hits": [
                {
                    "code": "0078742074276",
                    "product_name": "Chicken wings",
                    "brands": "Fixture Brand",
                    "nutriscore_grade": "d",
                    "nova_group": 3,
                    "image_small_url": "https://images.openfoodfacts.org/images/products/fixture.jpg",
                    "nutriments": {"energy-kcal_100g": 211.0, "proteins_100g": 15.56},
                }
            ]
        }
        with patch("providers._http_get_json", return_value=search_payload):
            res = asyncio.run(providers.search_openfoodfacts("chicken"))
        self.assertEqual(res["status"], "completed")
        self.assertEqual(res["mode"], "search")
        self.assertEqual(res["products"][0]["nutriscore_grade"], "d")
        self.assertEqual(res["products"][0]["nutriments_100g"]["kcal"], 211.0)

        barcode_payload = {
            "status": 1,
            "product": {
                "code": "3017624010701",
                "product_name": "Spread",
                "brands": "Fixture",
                "nutriscore_grade": "e",
                "image_front_small_url": "http://insecure.example.com/bad.jpg",
                "nutriments": {"energy-kcal_100g": 539},
            },
        }
        with patch("providers._http_get_json", return_value=barcode_payload):
            b_res = asyncio.run(providers.search_openfoodfacts("3017624010701"))
        self.assertEqual(b_res["mode"], "barcode")
        self.assertEqual(b_res["products"][0]["image_url"], "")

    def test_llm_config_prioritizes_asi_one(self):
        with patch.dict(
            os.environ,
            {
                "ASI_ONE_API_KEY": "fixture-asi-key",
                "NEBIUS_API_KEY": "fixture-nebius",
                "OPENAI_API_KEY": "fixture-openai",
            },
            clear=False,
        ):
            cfg = llm_client.resolve_llm_config()
        self.assertEqual(cfg["provider"], "asi1")
        self.assertEqual(cfg["base_url"], "https://api.asi1.ai/v1")
        self.assertEqual(cfg["model_id"], "asi1-mini")

    def test_extract_pantry_from_conversational_sentences_and_exclusions(self):
        self.assertEqual(
            meal_tools.extract_pantry_from_message("Tengo pollo, arroz y ajo, ¿qué puedo cocinar?"),
            ["chicken_breast", "rice", "garlic"],
        )
        self.assertEqual(
            meal_tools.extract_pantry_from_message("Tenho peito de frango e alho em casa"),
            ["chicken_breast", "garlic"],
        )
        self.assertEqual(
            meal_tools.extract_pantry_from_message("J'ai poulet sans lait"),
            [],
        )

    def test_find_meals_returns_ranked_recipes_with_steps_and_youtube(self):
        meal_two = {
            "idMeal": "90002",
            "strMeal": "Best Match Rice Chicken",
            "strCategory": "Chicken",
            "strArea": "Spanish",
            "strInstructions": "1. Sear chicken.\n2. Simmer with rice and garlic.",
            "strYoutube": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "strIngredient1": "chicken breast",
            "strMeasure1": "2",
            "strIngredient2": "rice",
            "strMeasure2": "1 cup",
            "strIngredient3": "garlic",
            "strMeasure3": "2 cloves",
        }
        meal_one = {
            **MEAL,
            "strInstructions": "Cook everything slowly.",
            "strYoutube": "http://insecure.example.com/vid",
        }

        def provider(endpoint, query):
            if endpoint == "filter.php":
                return {"meals": [{"idMeal": "90001"}, {"idMeal": "90002"}]}
            return {"meals": [meal_one if query["i"] == "90001" else meal_two]}

        with patch("meal_tools._get_json", side_effect=provider):
            res = asyncio.run(meal_tools.find_meals("Tengo pollo, arroz y ajo", relaxed=True, max_recipes=6))
        self.assertEqual(res["status"], "completed")
        self.assertEqual(len(res["recipes"]), 2)
        self.assertEqual(res["recipes"][0]["recipe_name"], "Best Match Rice Chicken")
        self.assertEqual(res["recipes"][0]["steps"], ["Sear chicken.", "Simmer with rice and garlic."])
        self.assertEqual(res["recipes"][0]["youtube_url"], "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertEqual(res["recipes"][1]["youtube_url"], "")

    def test_culinary_agent_turn_recipes_barcode_and_asi_one_mock(self):
        barcode_mock = {
            "id": "openfoodfacts",
            "provider": "Open Food Facts",
            "status": "completed",
            "mode": "barcode",
            "products": [{"code": "3017624010701", "name": "Nutella"}],
            "latency_ms": 20,
        }
        with patch("culinary_agent.search_openfoodfacts", return_value=barcode_mock):
            res_bar = asyncio.run(culinary_agent.run_agent_turn("Analiza 3017624010701", lang="es"))
        self.assertEqual(res_bar["status"], "completed")
        self.assertEqual(res_bar["products"][0]["name"], "Nutella")

        meal_mock = {
            "status": "completed",
            "recipes": [
                {
                    "id": "90002",
                    "recipe_name": "Garlic Chicken",
                    "coverage": 0.67,
                    "matched": [{"name": "Chicken", "measure": "2"}],
                    "missing": [{"name": "Salt", "measure": "1 tsp"}],
                    "steps": ["Sear chicken.", "Add garlic."],
                }
            ],
            "latency_ms": 30,
        }
        edamam_mock = {"status": "not_configured", "recipes": [], "latency_ms": 0}
        off_mock = {"status": "empty", "products": [], "latency_ms": 10}
        asi_cfg = {"provider": "asi1", "api_key": "fixture-key", "base_url": "https://api.asi1.ai/v1", "model_id": "asi1-mini"}
        llm_reply = {"text": "Te recomiendo Garlic Chicken.", "model": "asi1-mini", "provider": "asi1", "latency_ms": 40}

        with patch.dict(os.environ, {"GEMINI_ENABLED": "false", "EDAMAM_RECIPES_ENABLED": "false"}, clear=False), \
             patch("culinary_agent.find_meals", return_value=meal_mock), \
             patch("culinary_agent.search_edamam_recipes", return_value=edamam_mock), \
             patch("culinary_agent.search_openfoodfacts", return_value=off_mock), \
             patch("culinary_agent.resolve_llm_config", return_value=asi_cfg), \
             patch("culinary_agent.complete_sync", return_value=llm_reply):
            res_chat = asyncio.run(culinary_agent.run_agent_turn("Tengo pollo y ajo", lang="es"))
        self.assertEqual(res_chat["status"], "completed")
        self.assertEqual(res_chat["agent_engine"], "asi1")
        self.assertEqual(res_chat["reply"], "Te recomiendo Garlic Chicken.")

    def test_normalize_agent_endpoint_and_inspector_url(self):
        self.assertEqual(agent.normalize_agent_endpoint(""), "")
        self.assertEqual(
            agent.normalize_agent_endpoint("https://pantrygo.example.com/"),
            "https://pantrygo.example.com/submit",
        )
        self.assertEqual(
            agent.normalize_agent_endpoint("https://pantrygo.example.com/submit"),
            "https://pantrygo.example.com/submit",
        )
        self.assertEqual(
            agent.normalize_agent_endpoint("https://pantrygo.example.com/api/agent", default_suffix=""),
            "https://pantrygo.example.com/api/agent",
        )
        with self.assertRaises(ValueError):
            agent.normalize_agent_endpoint("ftp://pantrygo.example.com/submit")

        inspector = agent.build_inspector_url("agent1qfixtureaddress", 8001)
        self.assertEqual(
            inspector,
            "https://agentverse.ai/inspect/?uri=http%3A%2F%2F127.0.0.1%3A8001&address=agent1qfixtureaddress",
        )

    def test_build_agent_kwargs_mailbox_endpoint_and_seed_guards(self):
        with patch.dict(
            os.environ,
            {
                "AGENT_SEED": "fixture-unique-pantrygo-seed-123456",
                "AGENT_NAME": "pantrygo",
                "AGENT_PORT": "",
                "PORT": "9010",
                "AGENT_ENDPOINT": "",
                "AGENT_MAILBOX": "true",
                "AGENT_PUBLISH_DETAILS": "true",
            },
            clear=False,
        ):
            mailbox_kwargs = agent.build_agent_kwargs()
        self.assertTrue(mailbox_kwargs["mailbox"])
        self.assertNotIn("endpoint", mailbox_kwargs)
        self.assertEqual(mailbox_kwargs["port"], 9010)
        self.assertTrue(mailbox_kwargs["publish_agent_details"])
        self.assertTrue(mailbox_kwargs["readme_path"].endswith("README.md"))

        with patch.dict(
            os.environ,
            {
                "AGENT_SEED": "fixture-unique-pantrygo-seed-123456",
                "AGENT_PORT": "8001",
                "AGENT_ENDPOINT": "https://pantrygo.example.com",
            },
            clear=False,
        ):
            endpoint_kwargs = agent.build_agent_kwargs()
        self.assertFalse(endpoint_kwargs["mailbox"])
        self.assertEqual(endpoint_kwargs["endpoint"], ["https://pantrygo.example.com/submit"])

        with patch.dict(
            os.environ,
            {"AGENT_SEED": "", "AGENT_SEED_PHRASE": "", "ALLOW_DEV_SEED": "false"},
            clear=False,
        ):
            with self.assertRaises(ValueError):
                agent.build_agent_kwargs()

    def test_canonical_strips_quantities_units_and_prep_without_breaking_variants(self):
        self.assertEqual(meal_tools.canonical("4 cups Rice"), "rice")
        self.assertEqual(meal_tools.canonical("1/2 pound Boneless, Skinless Chicken Breasts"), "chicken_breast")
        self.assertEqual(meal_tools.canonical("2 Cloves Garlic"), "garlic")
        self.assertEqual(meal_tools.canonical("3 Large Eggs, beaten"), "egg")
        self.assertEqual(meal_tools.canonical("2.5 tbsp low-sodium soy sauce"), "soy_sauce")
        self.assertEqual(meal_tools.canonical("Chicken Thighs"), "chicken_breast")
        self.assertEqual(meal_tools.canonical("Jasmine Rice"), "rice")
        self.assertEqual(
            meal_tools.canonical("10 ounces boneless skinless chicken breast or thigh (see note above), cut into 1-inch cubes"),
            "chicken_breast",
        )
        # Preserve compound/variant boundaries
        self.assertNotEqual(meal_tools.canonical("1 cup brown rice"), "rice")
        self.assertNotEqual(meal_tools.canonical("2 cups almond milk"), "milk")
        self.assertNotEqual(meal_tools.canonical("1/4 cup brown sugar"), "sugar")
        self.assertNotEqual(meal_tools.canonical("2 cups chicken stock"), "chicken_breast")
        self.assertNotEqual(meal_tools.canonical("1/2 cup rice vinegar"), "rice")

    def test_edamam_ingredients_with_amounts_in_name_match_pantry(self):
        raw_ingredients = [
            {"food": "4 cups Rice"},
            {"food": "1/2 pound Boneless, Skinless Chicken Breasts"},
            {"food": "2 Cloves Garlic"},
            {"text": "2 large eggs, beaten"},
            {"food": "2 tbsp soy sauce"},
            {"food": "1 cup Peas & Carrots; frozen"},
        ]
        pantry = ["chicken_breast", "rice", "garlic", "egg", "soy_sauce"]
        compared = providers._compare_edamam_ingredients(raw_ingredients, pantry)
        self.assertEqual(len(compared["matched"]), 5)
        self.assertEqual(len(compared["missing"]), 1)
        self.assertAlmostEqual(compared["coverage"], 5 / 6, places=3)
        self.assertEqual(compared["matched"][0]["name"], "Rice")
        self.assertEqual(compared["matched"][0]["measure"], "4 cups")

    def test_find_meals_intersects_multiple_pantry_ingredients_to_rank_fried_rice(self):
        low_chicken_meals = [
            {
                "idMeal": str(91000 + i),
                "strMeal": f"Other Chicken Dish {i}",
                "strIngredient1": "Chicken Breast", "strMeasure1": "2",
                "strIngredient2": "Cream", "strMeasure2": "1 cup",
                "strIngredient3": "Flour", "strMeasure3": "2 tbsp",
                "strIngredient4": "Paprika", "strMeasure4": "1 tsp",
                "strIngredient5": "Butter", "strMeasure5": "2 tbsp",
                "strIngredient6": "Celery", "strMeasure6": "1 stalk",
            }
            for i in range(4)
        ]
        fried_rice = {
            "idMeal": "53367",
            "strMeal": "Chicken Fried Rice",
            "strInstructions": "Cook chicken. Fry rice with garlic and egg.",
            "strIngredient1": "Chicken Thighs", "strMeasure1": "1 lb",
            "strIngredient2": "Jasmine Rice", "strMeasure2": "4 cups",
            "strIngredient3": "Garlic", "strMeasure3": "2 cloves minced",
            "strIngredient4": "Egg", "strMeasure4": "3 Large",
            "strIngredient5": "Soy Sauce", "strMeasure5": "2 tbsp",
            "strIngredient6": "Carrots", "strMeasure6": "1 large",
        }
        details_map = {m["idMeal"]: m for m in [*low_chicken_meals, fried_rice]}

        def provider(endpoint, query):
            if endpoint == "filter.php":
                ing = query["i"]
                if ing == "chicken_breast":
                    return {"meals": [{"idMeal": m["idMeal"], "strMeal": m["strMeal"]} for m in low_chicken_meals]}
                if ing in ("rice", "garlic"):
                    return {"meals": [{"idMeal": "53367", "strMeal": "Chicken Fried Rice"}]}
                return {"meals": []}
            return {"meals": [details_map[query["i"]]]}

        with patch("meal_tools._get_json", side_effect=provider):
            res = asyncio.run(meal_tools.find_meals("chicken, rice, garlic, egg", lang="en", relaxed=True, max_recipes=3))
        self.assertEqual(res["status"], "completed")
        self.assertEqual(res["recipes"][0]["recipe_name"], "Chicken Fried Rice")
        self.assertEqual(len(res["recipes"][0]["matched"]), 4)

    def test_deterministic_reply_prefers_highest_coverage_across_recipe_sources(self):
        reply = culinary_agent._build_deterministic_reply(
            "en",
            recipes=[{"recipe_name": "Low Match Dish", "coverage": 0.17, "matched": [{"name": "chicken"}], "missing": [{"name": "pasta", "measure": "500g"}]}],
            additional_recipes=[{"recipe_name": "Healthy Chicken Fried Rice", "coverage": 0.83, "matched": [{"name": "Rice"}, {"name": "Chicken"}], "missing": [{"name": "Peas", "measure": "1 cup"}]}],
            products=[],
            nutrition=None,
            message="chicken, rice",
        )
        self.assertIn("Healthy Chicken Fried Rice", reply)
        self.assertIn("83% pantry match", reply)

    def test_mealdb_cache_avoids_duplicate_provider_calls(self):
        meal_tools.clear_mealdb_cache()
        urls = []

        class FakeResp:
            def __init__(self, payload):
                self._raw = json.dumps(payload).encode("utf-8")

            def read(self, *_args):
                return self._raw

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

        def fake_urlopen(req, timeout=0):
            urls.append(req.full_url)
            if "filter.php" in req.full_url:
                return FakeResp({"meals": [{"idMeal": "90001", "strMeal": MEAL["strMeal"]}]})
            return FakeResp({"meals": [MEAL]})

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            first = asyncio.run(meal_tools.find_meals("pollo, arroz, ajo", relaxed=True))
            calls_after_first = len(urls)
            second = asyncio.run(meal_tools.find_meals("pollo, arroz, ajo", relaxed=True))
        meal_tools.clear_mealdb_cache()

        self.assertEqual(first["status"], "completed")
        self.assertGreater(calls_after_first, 0)
        self.assertEqual(len(urls), calls_after_first)
        self.assertEqual(second["recipe_name"], first["recipe_name"])

    def test_culinary_agent_handles_greetings_followups_and_alternatives(self):
        with patch.dict(os.environ, {"GEMINI_ENABLED": "false"}, clear=False), \
             patch("culinary_agent.search_openfoodfacts") as off_mock:
            greet = asyncio.run(culinary_agent.run_agent_turn("Hola", lang="es"))
            self.assertEqual(greet["status"], "completed")
            self.assertIn("asistente de cocina", greet["reply"].lower())

            followup_empty = asyncio.run(
                culinary_agent.run_agent_turn("¿Qué ingredientes me faltan y cuáles son los pasos?", lang="es")
            )
            self.assertEqual(followup_empty["status"], "needs_input")
            self.assertIn("ingredientes", followup_empty["reply"].lower())
        off_mock.assert_not_called()

        alt_reply = culinary_agent._build_deterministic_reply(
            "es",
            recipes=[
                {"recipe_name": "Receta Uno", "coverage": 0.6, "matched": [{"name": "Pollo"}], "missing": [], "steps": ["Paso A"]},
                {"recipe_name": "Receta Dos", "coverage": 0.4, "matched": [{"name": "Arroz"}], "missing": [{"name": "Sal", "measure": "1 tsp"}], "steps": ["Paso B"]},
            ],
            additional_recipes=[],
            products=[],
            nutrition=None,
            message="dame otra opción",
        )
        self.assertIn("Receta Dos", alt_reply)

        with patch.dict(os.environ, {"GEMINI_ENABLED": "false", "EDAMAM_RECIPES_ENABLED": "false"}, clear=False), \
             patch("culinary_agent.find_meals", side_effect=RuntimeError("TheMealDB budget limit reached")):
            limited = asyncio.run(culinary_agent.run_agent_turn("Pollo, Arroz, Ajo", lang="es"))
        self.assertEqual(limited["status"], "rate_limited")
        self.assertNotIn("No encontré coincidencias completas", limited["reply"])

    def test_auto_enable_flags_respect_kill_switches_and_keys(self):
        with patch.dict(
            os.environ,
            {"GEMINI_ENABLED": "", "GEMINI_AI": "fixture-gemini-key", "GEMINI_API_KEY": ""},
            clear=False,
        ):
            self.assertTrue(rate_limiter.gemini_enabled())

        with patch.dict(
            os.environ,
            {"GEMINI_ENABLED": "false", "GEMINI_AI": "fixture-gemini-key"},
            clear=False,
        ):
            self.assertFalse(rate_limiter.gemini_enabled())

        with patch.dict(
            os.environ,
            {"GEMINI_ENABLED": "", "GEMINI_AI": "your-gemini-api-key", "GEMINI_API_KEY": ""},
            clear=False,
        ):
            self.assertFalse(rate_limiter.gemini_enabled())

        with patch.dict(
            os.environ,
            {"EDAMAM_NUTRITION_ENABLED": "", "RAPIDAPI_KEY": "fixture-rapid-key"},
            clear=False,
        ):
            self.assertTrue(rate_limiter.edamam_nutrition_enabled())

        with patch.dict(
            os.environ,
            {"EDAMAM_NUTRITION_ENABLED": "false", "RAPIDAPI_KEY": "fixture-rapid-key"},
            clear=False,
        ):
            self.assertFalse(rate_limiter.edamam_nutrition_enabled())

        with patch.dict(
            os.environ,
            {"EDAMAM_NUTRITION_ENABLED": "", "RAPIDAPI_KEY": ""},
            clear=False,
        ):
            self.assertFalse(rate_limiter.edamam_nutrition_enabled())


if __name__ == "__main__":
    unittest.main(verbosity=2)
