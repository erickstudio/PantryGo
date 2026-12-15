"""Additional recipe, product, and nutrition providers (Python standard library only)."""

from __future__ import annotations

import asyncio
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from meal_tools import canonical, split_leading_measure
from rate_limiter import (
    edamam_nutrition_enabled,
    edamam_recipes_enabled,
    gemini_enabled,
    record_rapidapi_remaining,
    reserve_provider_call,
)


_USER_AGENT = "PantryGo/0.2 (https://github.com/erickstudio/PantryGo)"
_DEFAULT_RECIPES_HOST = "edamam-recipe-search.p.rapidapi.com"
_DEFAULT_NUTRITION_HOST = "edamam-edamam-nutrition-analysis.p.rapidapi.com"
_NUTRIENT_ORDER = (
    ("ENERC_KCAL", "Energy"),
    ("PROCNT", "Protein"),
    ("FAT", "Fat"),
    ("CHOCDF", "Carbs"),
    ("FIBTG", "Fiber"),
    ("SUGAR", "Sugars"),
    ("NA", "Sodium"),
)


def _provider_timeout() -> float:
    try:
        return min(6.0, max(0.5, float(os.getenv("PROVIDER_TIMEOUT_SECONDS", "4") or "4")))
    except ValueError:
        return 4.0


def _safe_https_url(raw_url: Any, *, allowed_suffixes: tuple[str, ...] = ()) -> str:
    if not isinstance(raw_url, str):
        return ""
    cleaned = raw_url.strip()
    if not cleaned:
        return ""
    parsed = urllib.parse.urlsplit(cleaned)
    if parsed.scheme != "https" or not parsed.netloc:
        return ""
    host = (parsed.hostname or "").lower()
    if not host:
        return ""
    if allowed_suffixes and not any(host == suffix.lstrip(".") or host.endswith(suffix) for suffix in allowed_suffixes):
        return ""
    return cleaned


def _http_get_json(url: str, headers: dict[str, str], timeout: float) -> dict[str, Any]:
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        try:
            rem = resp.headers.get("x-ratelimit-requests-remaining") if resp.headers else None
            if rem is not None and "rapidapi" in url:
                record_rapidapi_remaining(rem)
        except Exception:
            pass
        raw = resp.read(1_500_001)
    if len(raw) > 1_500_000:
        raise ValueError("Provider response too large")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Invalid provider response")
    return data


def _rapidapi_headers(host: str, key: str, *, lang: str = "en") -> dict[str, str]:
    return {
        "x-rapidapi-key": key,
        "x-rapidapi-host": host,
        "Accept": "application/json",
        "Accept-Language": lang,
        "User-Agent": _USER_AGENT,
    }


def provider_capabilities() -> dict[str, dict[str, Any]]:
    """Return honest configuration state without exposing any secret values or quota counts."""
    has_rapidapi = bool(os.getenv("RAPIDAPI_KEY", "").strip())
    has_gemini = bool((os.getenv("GEMINI_API_KEY") or os.getenv("GEMINI_AI") or "").strip())
    return {
        "themealdb": {
            "name": "TheMealDB",
            "configured": True,
            "enabled": True,
            "category": "recipes",
        },
        "openfoodfacts": {
            "name": "Open Food Facts",
            "configured": True,
            "enabled": True,
            "category": "products",
        },
        "edamam_recipes": {
            "name": "Edamam Recipe Search",
            "configured": has_rapidapi,
            "enabled": edamam_recipes_enabled(),
            "category": "recipes",
            "requires": "RAPIDAPI_KEY",
        },
        "edamam_nutrition": {
            "name": "Edamam Nutrition Analysis",
            "configured": has_rapidapi,
            "enabled": edamam_nutrition_enabled(),
            "category": "nutrition",
            "requires": "RAPIDAPI_KEY",
        },
        "gemini": {
            "name": "Gemini",
            "configured": has_gemini,
            "enabled": gemini_enabled(),
            "category": "assistant",
        },
    }


def _compare_edamam_ingredients(raw_ingredients: Any, pantry: list[str]) -> dict[str, Any]:
    available = set(pantry)
    matched: list[dict[str, str]] = []
    missing: list[dict[str, str]] = []
    if not isinstance(raw_ingredients, list):
        return {"matched": matched, "missing": missing, "coverage": 0.0}
    for entry in raw_ingredients:
        if not isinstance(entry, dict):
            continue
        raw_food = str(entry.get("food") or entry.get("text") or "").strip()
        if not raw_food:
            continue
        measure_parts = []
        qty = entry.get("quantity")
        unit = str(entry.get("measure") or "").strip()
        if isinstance(qty, (int, float)) and qty > 0:
            qty_str = str(int(qty)) if float(qty).is_integer() else f"{qty:.1f}"
            measure_parts.append(qty_str)
        if unit and unit != "<unit>":
            measure_parts.append(unit)
        measure = " ".join(measure_parts).strip()
        clean_name, extracted_measure = split_leading_measure(raw_food)
        display_name = clean_name or raw_food
        if not measure and extracted_measure:
            measure = extracted_measure
        item = {
            "name": display_name,
            "measure": measure,
            "canonical": canonical(raw_food),
        }
        if available and item["canonical"] in available:
            matched.append(item)
        else:
            missing.append(item)
    total = len(matched) + len(missing)
    coverage = round(len(matched) / total, 4) if total else 0.0
    return {"matched": matched, "missing": missing, "coverage": coverage}


async def search_edamam_recipes(
    pantry: list[str],
    raw_query: str,
    *,
    lang: str = "es",
    limit: int = 3,
) -> dict[str, Any]:
    """Query RapidAPI Edamam Recipe Search v2 using server-side RAPIDAPI_KEY."""
    started = time.perf_counter()
    if not edamam_recipes_enabled():
        return {
            "id": "edamam_recipes",
            "provider": "Edamam (RapidAPI)",
            "status": "disabled",
            "recipes": [],
            "latency_ms": 0,
        }

    key = os.getenv("RAPIDAPI_KEY", "").strip()
    if not key:
        return {
            "id": "edamam_recipes",
            "provider": "Edamam (RapidAPI)",
            "status": "not_configured",
            "recipes": [],
            "latency_ms": 0,
        }

    host = (os.getenv("RAPIDAPI_RECIPES_HOST") or _DEFAULT_RECIPES_HOST).strip()
    query_text = (
        " ".join(item.replace("_", " ") for item in pantry[:4])
        if pantry
        else str(raw_query or "").strip()[:120]
    )
    if not query_text:
        return {
            "id": "edamam_recipes",
            "provider": "Edamam (RapidAPI)",
            "status": "empty",
            "recipes": [],
            "latency_ms": 0,
        }

    budget = reserve_provider_call("edamam")
    if not budget["allowed"]:
        return {
            "id": "edamam_recipes",
            "provider": "Edamam (RapidAPI)",
            "status": "rate_limited",
            "retry_after": budget["retry_after"],
            "recipes": [],
            "latency_ms": 0,
        }

    params = urllib.parse.urlencode({"type": "public", "q": query_text})
    url = f"https://{host}/api/recipes/v2?{params}"
    timeout = _provider_timeout()
    api_lang = lang if lang in ("es", "en", "pt", "fr") else "en"
    try:
        data = await asyncio.to_thread(_http_get_json, url, _rapidapi_headers(host, key, lang=api_lang), timeout)
    except urllib.error.HTTPError as exc:
        elapsed = int((time.perf_counter() - started) * 1000)
        if exc.code in (401, 403):
            return {
                "id": "edamam_recipes",
                "provider": "Edamam (RapidAPI)",
                "status": "auth_error",
                "http_status": exc.code,
                "recipes": [],
                "latency_ms": elapsed,
            }
        if exc.code == 429:
            return {
                "id": "edamam_recipes",
                "provider": "Edamam (RapidAPI)",
                "status": "rate_limited",
                "http_status": exc.code,
                "recipes": [],
                "latency_ms": elapsed,
            }
        return {
            "id": "edamam_recipes",
            "provider": "Edamam (RapidAPI)",
            "status": "unavailable",
            "recipes": [],
            "latency_ms": elapsed,
        }
    except (OSError, ValueError, urllib.error.URLError):
        return {
            "id": "edamam_recipes",
            "provider": "Edamam (RapidAPI)",
            "status": "unavailable",
            "recipes": [],
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }

    hits = data.get("hits") or []
    recipes: list[dict[str, Any]] = []
    if isinstance(hits, list):
        for hit in hits[:limit]:
            recipe = hit.get("recipe") if isinstance(hit, dict) else None
            if not isinstance(recipe, dict):
                continue
            label = str(recipe.get("label") or "").strip()
            if not label:
                continue
            servings = recipe.get("yield")
            calories = recipe.get("calories")
            cal_per_serving = (
                round(float(calories) / float(servings))
                if isinstance(calories, (int, float))
                and isinstance(servings, (int, float))
                and servings > 0
                and calories > 0
                else None
            )
            total_time = recipe.get("totalTime")
            comparison = _compare_edamam_ingredients(recipe.get("ingredients"), pantry)
            cuisine = recipe.get("cuisineType") or []
            meal_type = recipe.get("mealType") or []
            recipes.append({
                "recipe_name": label,
                "provider": "Edamam (RapidAPI)",
                "source_name": str(recipe.get("source") or "").strip(),
                "source_url": _safe_https_url(recipe.get("url")),
                "image_url": _safe_https_url(recipe.get("image")),
                "cuisine": str(cuisine[0]).strip() if isinstance(cuisine, list) and cuisine else "",
                "meal_type": str(meal_type[0]).strip() if isinstance(meal_type, list) and meal_type else "",
                "diet_labels": [str(x) for x in (recipe.get("dietLabels") or [])[:4] if isinstance(x, str)],
                "health_labels": [str(x) for x in (recipe.get("healthLabels") or [])[:6] if isinstance(x, str)],
                "total_time_min": int(total_time) if isinstance(total_time, (int, float)) and total_time > 0 else None,
                "servings": int(servings) if isinstance(servings, (int, float)) and servings > 0 else None,
                "calories_per_serving": cal_per_serving,
                "matched": comparison["matched"],
                "missing": comparison["missing"],
                "coverage": comparison["coverage"],
            })

    recipes.sort(
        key=lambda r: (float(r.get("coverage") or 0.0), len(r.get("matched") or [])),
        reverse=True,
    )
    return {
        "id": "edamam_recipes",
        "provider": "Edamam (RapidAPI)",
        "status": "completed" if recipes else "empty",
        "recipes": recipes,
        "latency_ms": int((time.perf_counter() - started) * 1000),
    }


async def analyze_edamam_nutrition(ingredient_text: str) -> dict[str, Any]:
    """Query RapidAPI Edamam Nutrition Analysis for a single ingredient line."""
    started = time.perf_counter()
    cleaned = str(ingredient_text or "").strip()[:300]
    if not edamam_nutrition_enabled():
        return {
            "id": "edamam_nutrition",
            "provider": "Edamam Nutrition (RapidAPI)",
            "status": "disabled",
            "query": cleaned,
            "latency_ms": 0,
        }

    if not cleaned:
        return {
            "id": "edamam_nutrition",
            "provider": "Edamam Nutrition (RapidAPI)",
            "status": "needs_input",
            "latency_ms": 0,
        }

    key = os.getenv("RAPIDAPI_KEY", "").strip()
    if not key:
        return {
            "id": "edamam_nutrition",
            "provider": "Edamam Nutrition (RapidAPI)",
            "status": "not_configured",
            "query": cleaned,
            "latency_ms": 0,
        }

    budget = reserve_provider_call("edamam")
    if not budget["allowed"]:
        return {
            "id": "edamam_nutrition",
            "provider": "Edamam Nutrition (RapidAPI)",
            "status": "rate_limited",
            "retry_after": budget["retry_after"],
            "query": cleaned,
            "latency_ms": 0,
        }

    host = (os.getenv("RAPIDAPI_NUTRITION_HOST") or _DEFAULT_NUTRITION_HOST).strip()
    params = urllib.parse.urlencode({"ingr": cleaned, "nutrition-type": "logging"})
    url = f"https://{host}/api/nutrition-data?{params}"
    timeout = _provider_timeout()
    try:
        data = await asyncio.to_thread(_http_get_json, url, _rapidapi_headers(host, key), timeout)
    except urllib.error.HTTPError as exc:
        elapsed = int((time.perf_counter() - started) * 1000)
        if exc.code in (401, 403):
            return {
                "id": "edamam_nutrition",
                "provider": "Edamam Nutrition (RapidAPI)",
                "status": "auth_error",
                "http_status": exc.code,
                "query": cleaned,
                "latency_ms": elapsed,
            }
        if exc.code == 429:
            return {
                "id": "edamam_nutrition",
                "provider": "Edamam Nutrition (RapidAPI)",
                "status": "rate_limited",
                "http_status": exc.code,
                "query": cleaned,
                "latency_ms": elapsed,
            }
        return {
            "id": "edamam_nutrition",
            "provider": "Edamam Nutrition (RapidAPI)",
            "status": "unavailable",
            "query": cleaned,
            "latency_ms": elapsed,
        }
    except (OSError, ValueError, urllib.error.URLError):
        return {
            "id": "edamam_nutrition",
            "provider": "Edamam Nutrition (RapidAPI)",
            "status": "unavailable",
            "query": cleaned,
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }

    total_weight = data.get("totalWeight")
    calories = data.get("calories")
    raw_nutrients = data.get("totalNutrients")
    if not isinstance(raw_nutrients, dict) or (
        not (isinstance(total_weight, (int, float)) and total_weight > 0)
        and not (isinstance(calories, (int, float)) and calories > 0)
    ):
        return {
            "id": "edamam_nutrition",
            "provider": "Edamam Nutrition (RapidAPI)",
            "status": "empty",
            "query": cleaned,
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }

    nutrients: list[dict[str, Any]] = []
    for code, fallback_label in _NUTRIENT_ORDER:
        entry = raw_nutrients.get(code)
        if not isinstance(entry, dict):
            continue
        qty = entry.get("quantity")
        if not isinstance(qty, (int, float)):
            continue
        nutrients.append({
            "code": code,
            "label": str(entry.get("label") or fallback_label),
            "quantity": round(float(qty), 1),
            "unit": str(entry.get("unit") or ""),
        })

    return {
        "id": "edamam_nutrition",
        "provider": "Edamam Nutrition (RapidAPI)",
        "status": "completed",
        "query": cleaned,
        "calories": round(float(calories)) if isinstance(calories, (int, float)) else None,
        "total_weight_g": round(float(total_weight), 1) if isinstance(total_weight, (int, float)) else None,
        "diet_labels": [str(x) for x in (data.get("dietLabels") or [])[:6] if isinstance(x, str)],
        "health_labels": [str(x) for x in (data.get("healthLabels") or [])[:8] if isinstance(x, str)],
        "nutrients": nutrients,
        "latency_ms": int((time.perf_counter() - started) * 1000),
    }


def _normalize_off_product(raw: dict[str, Any]) -> dict[str, Any] | None:
    code = str(raw.get("code") or "").strip()
    name = str(raw.get("product_name") or raw.get("brands") or "").strip()
    if not (code or name):
        return None
    grade = str(raw.get("nutriscore_grade") or "").strip().lower()
    if grade not in ("a", "b", "c", "d", "e"):
        grade = ""
    nova_raw = raw.get("nova_group")
    nova_group = int(nova_raw) if isinstance(nova_raw, (int, float)) and int(nova_raw) in (1, 2, 3, 4) else None

    raw_nutriments = raw.get("nutriments") if isinstance(raw.get("nutriments"), dict) else {}
    nutriment_map = (
        ("energy-kcal_100g", "kcal"),
        ("proteins_100g", "protein_g"),
        ("carbohydrates_100g", "carbs_g"),
        ("fat_100g", "fat_g"),
        ("sugars_100g", "sugars_g"),
        ("salt_100g", "salt_g"),
    )
    nutriments_100g: dict[str, float] = {}
    for src_key, dst_key in nutriment_map:
        val = raw_nutriments.get(src_key)
        if isinstance(val, (int, float)):
            nutriments_100g[dst_key] = round(float(val), 1)

    image_candidate = raw.get("image_front_small_url") or raw.get("image_small_url")
    ingredients_text = str(raw.get("ingredients_text") or "").strip()
    if len(ingredients_text) > 300:
        ingredients_text = ingredients_text[:297].rstrip() + "..."

    return {
        "code": code,
        "name": name or code,
        "brands": str(raw.get("brands") or "").strip(),
        "nutriscore_grade": grade,
        "nova_group": nova_group,
        "image_url": _safe_https_url(image_candidate, allowed_suffixes=(".openfoodfacts.org",)),
        "source_url": f"https://world.openfoodfacts.org/product/{urllib.parse.quote(code, safe='')}" if code else "",
        "ingredients_text": ingredients_text,
        "nutriments_100g": nutriments_100g,
    }


async def search_openfoodfacts(
    query: str,
    *,
    lang: str = "es",
    limit: int = 4,
) -> dict[str, Any]:
    """Search Open Food Facts products by text or barcode (free public API)."""
    started = time.perf_counter()
    cleaned = str(query or "").strip()[:200]
    if not cleaned:
        return {
            "id": "openfoodfacts",
            "provider": "Open Food Facts",
            "status": "needs_input",
            "products": [],
            "latency_ms": 0,
        }

    timeout = _provider_timeout()
    headers = {"User-Agent": _USER_AGENT, "Accept": "application/json"}
    is_barcode = cleaned.isdigit() and 8 <= len(cleaned) <= 14

    budget = reserve_provider_call("openfoodfacts", mode="barcode" if is_barcode else "search")
    if not budget["allowed"]:
        return {
            "id": "openfoodfacts",
            "provider": "Open Food Facts",
            "status": "rate_limited",
            "retry_after": budget["retry_after"],
            "query": cleaned,
            "mode": "barcode" if is_barcode else "search",
            "products": [],
            "latency_ms": 0,
        }

    if is_barcode:
        fields = "code,product_name,brands,nutriscore_grade,nova_group,ingredients_text,image_front_small_url,nutriments"
        url = f"https://world.openfoodfacts.org/api/v2/product/{cleaned}?fields={fields}"
    else:
        fields = "code,product_name,brands,nutriscore_grade,nova_group,image_small_url,nutriments"
        params = urllib.parse.urlencode({"q": cleaned, "page_size": str(max(1, min(6, limit))), "fields": fields})
        url = f"https://search.openfoodfacts.org/search?{params}"

    try:
        data = await asyncio.to_thread(_http_get_json, url, headers, timeout)
    except (OSError, ValueError, urllib.error.URLError):
        return {
            "id": "openfoodfacts",
            "provider": "Open Food Facts",
            "status": "unavailable",
            "query": cleaned,
            "mode": "barcode" if is_barcode else "search",
            "products": [],
            "latency_ms": int((time.perf_counter() - started) * 1000),
        }

    products: list[dict[str, Any]] = []
    if is_barcode:
        if data.get("status") == 1 and isinstance(data.get("product"), dict):
            normalized = _normalize_off_product(data["product"])
            if normalized:
                products.append(normalized)
    else:
        hits = data.get("hits") or []
        if isinstance(hits, list):
            for hit in hits[:limit]:
                if isinstance(hit, dict):
                    normalized = _normalize_off_product(hit)
                    if normalized:
                        products.append(normalized)

    return {
        "id": "openfoodfacts",
        "provider": "Open Food Facts",
        "status": "completed" if products else "empty",
        "query": cleaned,
        "mode": "barcode" if is_barcode else "search",
        "products": products,
        "latency_ms": int((time.perf_counter() - started) * 1000),
    }
