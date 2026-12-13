"""Offline acceptance tests for PantryGo Gemini budgets, context trimming, and rate limits."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import importlib.util
import io
import json
import os
from pathlib import Path
import unittest
import urllib.error
from unittest.mock import AsyncMock, Mock, patch

import culinary_agent
import llm_client
import providers
import rate_limiter


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / "api" / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


chat_api = _load("pantrygo_limits_chat_api", "chat.py")
agent_api = _load("pantrygo_limits_agent_api", "agent.py")


class _FakeHttpResponse:
    def __init__(self, body: dict, headers: dict | None = None):
        self._raw = json.dumps(body).encode("utf-8")
        self.headers = headers or {}

    def read(self, *_args):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class LimitsAndGeminiTests(unittest.TestCase):
    def setUp(self):
        rate_limiter.reset_limiter()
        rate_limiter.set_time_provider(None)

    def tearDown(self):
        rate_limiter.set_time_provider(None)
        rate_limiter.reset_limiter()

    def test_gemini_ai_env_var_model_and_strict_payload(self):
        captured = {}

        def fake_urlopen(req, timeout=0):
            captured["url"] = req.full_url
            captured["headers"] = {k.lower(): v for k, v in req.header_items()}
            captured["body"] = json.loads(req.data.decode("utf-8"))
            captured["timeout"] = timeout
            return _FakeHttpResponse({
                "candidates": [{"content": {"parts": [
                    {"thought": True, "text": "internal scratch"},
                    {"text": "Te recomiendo Waterzooi belga de pollo. Ya tienes pollo y ajo.\nDatos e imágenes: TheMealDB."},
                ]}}],
            })

        meal_mock = {
            "status": "completed",
            "recipes": [{
                "id": "53466",
                "recipe_name": "Belgian Waterzooi Chicken",
                "coverage": 0.67,
                "matched": [{"name": "Chicken Breast", "measure": "1"}],
                "missing": [{"name": "Leek", "measure": "2"}],
                "steps": ["Boil chicken.", "Add vegetables."],
            }],
            "latency_ms": 25,
        }

        with patch.dict(
            os.environ,
            {
                "GEMINI_ENABLED": "true",
                "GEMINI_AI": "fixture-gemini-ai-secret",
                "GEMINI_API_KEY": "",
                "GEMINI_MODEL": "gemini-3.1-flash-lite",
                "EDAMAM_RECIPES_ENABLED": "false",
            },
            clear=False,
        ), patch("culinary_agent.find_meals", return_value=meal_mock), patch("urllib.request.urlopen", side_effect=fake_urlopen):
            res = asyncio.run(
                culinary_agent.run_agent_turn(
                    "Soy Ana, mi correo es ana@example.com, tengo pollo y ajo",
                    lang="es",
                    client_ip_hash="ip-hash-1",
                    session_hash="sess-hash-1",
                    region_allowed=True,
                )
            )

        self.assertEqual(res["mode"], "gemini")
        self.assertEqual(res["agent_engine"], "gemini")
        self.assertEqual(res["model"], "gemini-3.1-flash-lite")
        self.assertIn("models/gemini-3.1-flash-lite:generateContent", captured["url"])
        self.assertEqual(captured["headers"]["x-goog-api-key"], "fixture-gemini-ai-secret")
        self.assertNotIn("fixture-gemini-ai-secret", captured["url"])
        self.assertEqual(captured["body"]["generationConfig"]["maxOutputTokens"], 384)
        self.assertEqual(captured["body"]["generationConfig"]["thinkingConfig"], {"thinkingLevel": "minimal"})
        self.assertLessEqual(captured["timeout"], 8.0)

        # Normalized context only: no raw PII, email, or chat history sent to Gemini.
        sent_text = captured["body"]["contents"][0]["parts"][0]["text"]
        self.assertNotIn("ana@example.com", sent_text)
        self.assertNotIn("Soy Ana", sent_text)
        self.assertLessEqual(
            rate_limiter.estimate_tokens(captured["body"]["systemInstruction"]["parts"][0]["text"])
            + rate_limiter.estimate_tokens(sent_text),
            1200,
        )
        # Generic source/API disclaimer stripped from user reply; internal thoughts excluded.
        self.assertNotIn("TheMealDB", res["reply"])
        self.assertNotIn("internal scratch", res["reply"])

    def test_fourth_session_call_and_per_ip_limit_degrade_to_basic_without_calling_gemini(self):
        meal_mock = {
            "status": "completed",
            "recipes": [{
                "id": "53466",
                "recipe_name": "Belgian Waterzooi Chicken",
                "coverage": 0.5,
                "matched": [{"name": "Chicken Breast", "measure": "1"}],
                "missing": [{"name": "Water", "measure": "3 cups"}],
                "steps": ["Cook chicken."],
            }],
            "latency_ms": 15,
        }
        now_box = [1_700_000_000.0]
        rate_limiter.set_time_provider(lambda: now_box[0])
        gemini_calls = []

        def fake_gemini(*args, **kwargs):
            gemini_calls.append(1)
            return {"text": "Respuesta breve con tus ingredientes.", "model": "gemini-3.1-flash-lite", "provider": "gemini", "latency_ms": 20}

        with patch.dict(
            os.environ,
            {
                "GEMINI_ENABLED": "true",
                "GEMINI_AI": "fixture-key",
                "GEMINI_RPM_LIMIT": "10",
                "GEMINI_SESSION_RPD_LIMIT": "3",
                "GEMINI_IP_RPD_LIMIT": "4",
                "GEMINI_RPD_LIMIT": "30",
            },
            clear=False,
        ), patch("culinary_agent.find_meals", return_value=meal_mock), patch("culinary_agent.complete_gemini_sync", side_effect=fake_gemini):
            for _ in range(3):
                r = asyncio.run(culinary_agent.run_agent_turn("pollo", lang="es", client_ip_hash="ip1", session_hash="s1"))
                self.assertEqual(r["mode"], "gemini")

            fourth = asyncio.run(culinary_agent.run_agent_turn("pollo", lang="es", client_ip_hash="ip1", session_hash="s1"))
            self.assertEqual(fourth["mode"], "basic")
            self.assertEqual(fourth["mode_reason"], "gemini_session_daily")
            self.assertIn("límite", fourth["mode_notice"])

            # Another session on same IP gets the 4th IP slot, then the 5th is blocked by IP daily cap.
            fifth_ok = asyncio.run(culinary_agent.run_agent_turn("pollo", lang="es", client_ip_hash="ip1", session_hash="s2"))
            self.assertEqual(fifth_ok["mode"], "gemini")
            sixth_blocked = asyncio.run(culinary_agent.run_agent_turn("pollo", lang="es", client_ip_hash="ip1", session_hash="s3"))
            self.assertEqual(sixth_blocked["mode"], "basic")
            self.assertEqual(sixth_blocked["mode_reason"], "gemini_ip_daily")

        self.assertEqual(len(gemini_calls), 4)

    def test_pacific_day_key_handles_pst_and_pdt_transitions(self):
        # 2026-03-08 is US Spring Forward (PDT starts at 02:00 local -> 23h day -> 10:00 UTC is 03:00 PDT).
        # At 2026-03-08 07:30 UTC (23:30 PST on Mar 7), Pacific date is still 2026-03-07, ~30 min before midnight.
        before_spring = datetime(2026, 3, 8, 7, 30, tzinfo=timezone.utc)
        day1, ttl1 = rate_limiter.gemini_day_key(before_spring)
        self.assertEqual(day1, "2026-03-07")
        self.assertEqual(ttl1, 1800)

        # At 2026-11-01 07:30 UTC (PDT ends at 02:00 -> 01:30 PDT / PST transition, next midnight is 08:00 UTC on Nov 2).
        fall_back = datetime(2026, 11, 1, 7, 30, tzinfo=timezone.utc)
        day2, ttl2 = rate_limiter.gemini_day_key(fall_back)
        self.assertEqual(day2, "2026-11-01")
        self.assertEqual(ttl2, 24 * 3600 + 30 * 60)

    def test_429_cooldown_redis_fail_closed_and_region_block_fall_back_to_basic(self):
        err_429 = urllib.error.HTTPError(
            "https://generativelanguage.googleapis.com",
            429,
            "Too Many Requests",
            {"Retry-After": "90"},
            io.BytesIO(b'{"error": {"message": "Rate limit exceeded"}}'),
        )
        with patch.dict(
            os.environ,
            {"GEMINI_ENABLED": "true", "GEMINI_AI": "fixture-key"},
            clear=False,
        ), patch("urllib.request.urlopen", side_effect=err_429):
            with self.assertRaises(llm_client.GeminiRateLimitError) as ctx:
                llm_client.complete_gemini_sync("{}", system_prompt="hi")
        self.assertEqual(ctx.exception.retry_after, 90)
        denied = rate_limiter.reserve_gemini_call(ip_hash="ip2", session_hash="s2", input_tokens=100)
        self.assertFalse(denied["allowed"])
        self.assertEqual(denied["reason"], "gemini_cooldown")

        # Redis failure -> fail-closed (protected provider NOT called).
        rate_limiter.reset_limiter()
        with patch.dict(
            os.environ,
            {"UPSTASH_REDIS_REST_URL": "https://redis.example.com", "UPSTASH_REDIS_REST_TOKEN": "tok"},
            clear=False,
        ), patch("urllib.request.urlopen", side_effect=OSError("redis down")):
            redis_res = rate_limiter.reserve_gemini_call(ip_hash="ip3", session_hash="s3", input_tokens=100)
        self.assertFalse(redis_res["allowed"])
        self.assertEqual(redis_res["reason"], "limiter_unavailable")

        # EEA/CH/UK blocked vs Panama allowed.
        self.assertFalse(rate_limiter.is_gemini_region_allowed({"x-vercel-ip-country": "ES"}))
        self.assertFalse(rate_limiter.is_gemini_region_allowed({"x-vercel-ip-country": "GB"}))
        self.assertFalse(rate_limiter.is_gemini_region_allowed({"x-vercel-ip-country": "CH"}))
        self.assertTrue(rate_limiter.is_gemini_region_allowed({"x-vercel-ip-country": "PA"}))

    def test_edamam_disabled_by_default_and_context_budget_enforced_across_languages(self):
        with patch.dict(
            os.environ,
            {"EDAMAM_RECIPES_ENABLED": "false", "EDAMAM_NUTRITION_ENABLED": "false", "RAPIDAPI_KEY": "fixture-key"},
            clear=False,
        ), patch("providers._http_get_json") as http_mock:
            ed_rec = asyncio.run(providers.search_edamam_recipes(["chicken_breast"], "chicken"))
            ed_nut = asyncio.run(providers.analyze_edamam_nutrition("100g chicken"))
            chat_nut = asyncio.run(culinary_agent.run_agent_turn("100g chicken calories", lang="es"))
        http_mock.assert_not_called()
        self.assertEqual(ed_rec["status"], "disabled")
        self.assertEqual(ed_nut["status"], "disabled")
        self.assertEqual(chat_nut["status"], "disabled")
        self.assertEqual(chat_nut["reply"], "Análisis nutricional no disponible.")

        # Token budget <= 1200 verified across all 4 languages even with verbose recipes.
        long_recipes = [
            {
                "recipe_name": f"Very Long Recipe Title Number {i} " * 2,
                "coverage": 0.5,
                "matched": [{"name": f"Ingredient {j}", "measure": "1 cup"} for j in range(10)],
                "missing": [{"name": f"Missing Item {j}", "measure": "2 tbsp"} for j in range(15)],
                "steps": ["Detailed preparation step text " * 6 for _ in range(6)],
            }
            for i in range(4)
        ]
        for lang in ("es", "en", "pt", "fr"):
            sys_prompt = culinary_agent._GROUNDING_PROMPTS[lang]
            prompt, tok = culinary_agent._build_trimmed_gemini_prompt(
                resolved_lang=lang,
                system_prompt=sys_prompt,
                intent={"wants_steps": True, "wants_missing": True, "wants_nutrition": False, "has_barcode": False},
                pantry=["chicken_breast", "rice", "garlic"],
                recipes=long_recipes,
                products=[],
                nutrition=None,
                max_input_tokens=1200,
            )
            self.assertIsNotNone(prompt)
            self.assertLessEqual(tok, 1200)

    def test_inbound_rate_limit_returns_429_with_retry_after_and_agent_get_is_readonly(self):
        # 4 calls allowed per minute on /api/chat, 5th returns 429 + Retry-After
        with patch.dict(os.environ, {"GEMINI_ENABLED": "false"}), patch.object(
            chat_api,
            "run_agent_turn",
            new=AsyncMock(return_value={"status": "completed", "mode": "basic", "reply": "Ok", "recipes": []}),
        ):
            for idx in range(5):
                raw = json.dumps({"message": "pollo", "lang": "es"}).encode("utf-8")
                ep = chat_api.handler.__new__(chat_api.handler)
                ep.headers = {
                    "Content-Type": "application/json",
                    "Content-Length": str(len(raw)),
                    "x-vercel-forwarded-for": "203.0.113.9",
                    "x-vercel-ip-country": "PA",
                }
                ep.rfile = io.BytesIO(raw)
                ep.wfile = io.BytesIO()
                ep.send_response = Mock()
                ep.send_header = Mock()
                ep.end_headers = Mock()
                ep.do_POST()
                if idx < 4:
                    ep.send_response.assert_called_once_with(200)
                else:
                    ep.send_response.assert_called_once_with(429)
                    sent_headers = {call.args[0].lower(): call.args[1] for call in ep.send_header.call_args_list}
                    self.assertIn("retry-after", sent_headers)

        # GET /api/agent must stay read-only even with ?register=1 and VERCEL=1
        with patch.dict(
            os.environ,
            {
                "VERCEL": "1",
                "VERCEL_ENV": "production",
                "AGENT_SEED_PHRASE": "fixture-agent-seed-pantrygo-9999",
                "AGENTVERSE_KEY": "fixture-key",
            },
            clear=False,
        ), patch.object(agent_api, "register_agent_on_agentverse") as reg_mock:
            ep = agent_api.handler.__new__(agent_api.handler)
            ep.path = "/api/agent?register=1"
            ep.wfile = io.BytesIO()
            ep.send_response = Mock()
            ep.send_header = Mock()
            ep.end_headers = Mock()
            ep.do_GET()
        reg_mock.assert_not_called()
        ep.send_response.assert_called_once_with(200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
