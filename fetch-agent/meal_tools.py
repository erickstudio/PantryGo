"""Small, bounded TheMealDB workflow. No LLM or paid API key required."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request


ALIASES = {
    "chicken_breast": ("pollo", "pechuga", "pechuga de pollo", "chicken", "chicken breast", "chicken breasts"),
    "rice": ("arroz", "rice"),
    "brown_rice": ("arroz integral", "brown rice"),
    "basmati_rice": ("arroz basmati", "basmati rice"),
    "garlic": ("ajo", "garlic", "minced garlic", "garlic clove", "garlic cloves"),
    "onion": ("cebolla", "onion", "onions", "red onion", "white onion"),
    "tomato": ("tomate", "tomates", "tomato", "tomatoes", "chopped tomatoes"),
    "egg": ("huevo", "huevos", "egg", "eggs"),
    "potato": ("papa", "papas", "patata", "patatas", "potato", "potatoes"),
    "beef": ("res", "carne de res", "beef"),
    "tuna": ("atun", "tuna"),
    "salmon": ("salmon",),
    "milk": ("leche", "milk"),
    "whole_milk": ("leche entera", "whole milk"),
    "cheese": ("queso", "cheese"),
    "cheddar_cheese": ("queso cheddar", "cheddar cheese", "cheddar"),
    "lemon": ("limon amarillo", "lemon", "lemons"),
    "lime": ("lima", "lime", "limes"),
    "carrot": ("zanahoria", "zanahorias", "carrot", "carrots"),
    "spinach": ("espinaca", "espinacas", "spinach"),
    "broccoli": ("brocoli", "broccoli"),
    "flour": ("harina", "flour", "plain flour"),
    "sugar": ("azucar", "sugar"),
    "brown_sugar": ("azucar morena", "azucar moreno", "brown sugar"),
    "salt": ("sal", "salt"),
    "water": ("agua", "water"),
    "olive_oil": ("aceite de oliva", "olive oil"),
    "butter": ("mantequilla", "butter"),
    "soy_sauce": ("salsa de soja", "salsa de soya", "soy sauce"),
    "spaghetti": ("espagueti", "espaguetis", "spaghetti"),
}


def normalize(value: str) -> str:
    value = "".join(c for c in unicodedata.normalize("NFKD", value.lower()) if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", value.replace("_", " ")).strip()


LOOKUP = {normalize(alias): canonical for canonical, aliases in ALIASES.items() for alias in aliases}


def canonical(value: str) -> str:
    return LOOKUP.get(normalize(value), normalize(value))


def parse_pantry(text: str) -> list[str]:
    """Accept a declared ingredient list; never treat exclusions as available food."""
    if len(text) > 600:
        return []
    value = normalize(text)
    if re.search(r"\b(no tengo|sin|without|allergic|alergia|except)\b", value):
        return []
    value = re.split(r"[?¿.\n]", value, maxsplit=1)[0]
    value = re.sub(r"^(?:tengo(?: en casa)?|i have|ingredients|ingredientes)\s*:?\s*", "", value)
    parts = re.split(r",|;|\by\b|\band\b", value)
    if not 1 <= len(parts) <= 8:
        return []
    result = []
    for part in parts:
        item = normalize(part)
        if item not in LOOKUP:
            return []
        key = LOOKUP[item]
        if key not in result:
            result.append(key)
    return result


def ingredients_of(meal: dict) -> list[dict[str, str]]:
    ingredients = []
    for index in range(1, 21):
        name = str(meal.get(f"strIngredient{index}") or "").strip()
        if name:
            ingredients.append({
                "name": name,
                "measure": str(meal.get(f"strMeasure{index}") or "").strip(),
                "canonical": canonical(name),
            })
    return ingredients


def compare_pantry(meal: dict, pantry: list[str]) -> dict:
    items = ingredients_of(meal)
    available = set(pantry)
    matched = [item for item in items if item["canonical"] in available]
    missing = [item for item in items if item["canonical"] not in available]
    return {"matched": matched, "missing": missing, "coverage": len(matched) / len(items) if items else 0}


def _get_json(endpoint: str, query: dict) -> dict:
    key = urllib.parse.quote(os.getenv("THEMEALDB_API_KEY", "1").strip() or "1", safe="")
    url = f"https://www.themealdb.com/api/json/v1/{key}/{endpoint}?{urllib.parse.urlencode(query)}"
    request = urllib.request.Request(url, headers={"User-Agent": "PantryGo/0.1", "Accept": "application/json"})
    try:
        timeout = min(5.0, max(0.5, float(os.getenv("MEALDB_TIMEOUT_SECONDS", "3") or "3")))
    except ValueError:
        timeout = 3.0
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read(1_000_001)
        if len(raw) > 1_000_000:
            raise ValueError("Provider response too large")
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("Invalid provider response")
        return data
    except (OSError, ValueError, urllib.error.URLError) as exc:
        raise RuntimeError("TheMealDB is temporarily unavailable") from exc


async def find_meal(user_text: str, *, history=None) -> dict:
    started = time.perf_counter()
    pantry = parse_pantry(user_text)
    if not pantry:
        return {"text": "Escribe hasta 8 ingredientes separados por comas. Ejemplo: Tengo pollo, arroz y ajo. Usa nombres sin cantidades. Si hay restricciones, revísalas con la receta antes de cocinar.", "model": "none", "status": "needs_input"}
    listing = await asyncio.to_thread(_get_json, "filter.php", {"i": pantry[0]})
    candidates = listing.get("meals") or []
    if not isinstance(candidates, list):
        raise RuntimeError("Invalid TheMealDB results")
    ids = []
    for item in candidates:
        code = str(item.get("idMeal") or "") if isinstance(item, dict) else ""
        if code.isdigit() and code not in ids:
            ids.append(code)
        if len(ids) == 3:
            break
    replies = await asyncio.gather(*[
        asyncio.to_thread(_get_json, "lookup.php", {"i": code}) for code in ids
    ], return_exceptions=True)
    meals = []
    for code, reply in zip(ids, replies):
        if isinstance(reply, Exception):
            continue
        details = reply.get("meals") or []
        if isinstance(details, list):
            for meal in details:
                if isinstance(meal, dict) and str(meal.get("idMeal")) == code and ingredients_of(meal):
                    meals.append((meal, compare_pantry(meal, pantry)))
    if not meals:
        if ids and any(isinstance(reply, Exception) for reply in replies):
            raise RuntimeError("Could not retrieve complete recipe details")
        return {"text": "No encontré una receta completa para ese ingrediente principal. Prueba otro ingrediente primero.", "model": "none", "status": "empty"}
    meal, match = max(meals, key=lambda pair: (pair[1]["coverage"], len(pair[1]["matched"])))
    title = str(meal.get("strMeal") or "Receta")
    source = f"https://www.themealdb.com/meal/{meal['idMeal']}"
    def display(item):
        return f"{item['name']} ({item['measure'] or 'cantidad no indicada'})"
    have = ", ".join(display(item) for item in match["matched"]) or "Ningún ingrediente confirmado"
    missing = ", ".join(display(item) for item in match["missing"]) or "No faltan ingredientes por nombre; confirma las cantidades"
    text = (f"**{title}**\n\nCoinciden: {have}.\n\nFaltan: {missing}.\n\n"
            f"[Ver receta e instrucciones]({source})\n\n"
            "Comparación por nombre, no por cantidad disponible. Resultado elegido entre hasta 3 recetas consultadas.\n"
            "Datos e imágenes: TheMealDB.")
    return {"text": text, "recipe_name": title, "source_url": source, "matched": match["matched"], "missing": match["missing"], "model": "none · TheMealDB", "status": "completed", "latency_ms": int((time.perf_counter()-started)*1000)}
