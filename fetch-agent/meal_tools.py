"""Small, bounded multilingual TheMealDB workflow. No LLM or paid API key required."""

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


SUPPORTED_LANGS = ("es", "en", "pt", "fr")

ALIASES = {
    "chicken_breast": (
        "pollo", "pechuga", "pechuga de pollo",
        "chicken", "chicken breast", "chicken breasts",
        "frango", "peito de frango",
        "poulet", "blanc de poulet", "filet de poulet",
    ),
    "rice": ("arroz", "arroz blanco", "rice", "white rice", "riz", "riz blanc"),
    "brown_rice": ("arroz integral", "brown rice", "riz complet"),
    "basmati_rice": ("arroz basmati", "basmati rice", "riz basmati"),
    "garlic": (
        "ajo", "diente de ajo",
        "garlic", "minced garlic", "garlic clove", "garlic cloves",
        "alho", "dente de alho",
        "ail", "gousse d'ail", "gousses d'ail",
    ),
    "onion": (
        "cebolla", "cebollas",
        "onion", "onions", "red onion", "white onion",
        "cebola", "cebolas",
        "oignon", "oignons", "oignon rouge",
    ),
    "tomato": (
        "tomate", "tomates",
        "tomato", "tomatoes", "chopped tomatoes",
        "tomate cereja",
    ),
    "tomato_sauce": ("salsa de tomate", "tomato sauce", "molho de tomate", "sauce tomate", "sauce de tomate"),
    "egg": ("huevo", "huevos", "egg", "eggs", "ovo", "ovos", "oeuf", "oeufs"),
    "potato": (
        "papa", "papas", "patata", "patatas",
        "potato", "potatoes",
        "batata", "batatas",
        "pomme de terre", "pommes de terre",
    ),
    "beef": ("res", "carne de res", "carne", "beef", "carne bovina", "boi", "boeuf", "viande de boeuf"),
    "tuna": ("atun", "tuna", "atum", "thon"),
    "salmon": ("salmon", "salmao", "saumon"),
    "milk": ("leche", "milk", "leite", "lait"),
    "whole_milk": ("leche entera", "whole milk", "leite integral", "lait entier"),
    "cheese": ("queso", "cheese", "queijo", "fromage"),
    "cheddar_cheese": ("queso cheddar", "cheddar cheese", "cheddar"),
    "lemon": ("limon", "limon amarillo", "lemon", "lemons", "limao", "citron", "citrons"),
    "lime": ("lima", "lime", "limes", "limao tahiti", "citron vert"),
    "carrot": ("zanahoria", "zanahorias", "carrot", "carrots", "cenoura", "cenouras", "carotte", "carottes"),
    "spinach": ("espinaca", "espinacas", "spinach", "espinafre", "espinafres", "epinard", "epinards"),
    "broccoli": ("brocoli", "broccoli", "brocolis", "brocoli"),
    "flour": ("harina", "flour", "plain flour", "farinha", "farinha de trigo", "farine"),
    "sugar": ("azucar", "sugar", "acucar", "sucre"),
    "brown_sugar": ("azucar morena", "azucar moreno", "brown sugar", "acucar mascavo", "cassonade", "sucre roux"),
    "salt": ("sal", "salt", "sel"),
    "water": ("agua", "water", "eau"),
    "olive_oil": ("aceite de oliva", "olive oil", "azeite", "azeite de oliva", "huile d'olive"),
    "butter": ("mantequilla", "butter", "manteiga", "beurre"),
    "soy_sauce": ("salsa de soja", "salsa de soya", "soy sauce", "molho shoyu", "shoyu", "molho de soja", "sauce soja"),
    "spaghetti": ("espagueti", "espaguetis", "spaghetti", "espaguete", "spaghettis"),
    "oats": ("avena", "oats", "aveia", "flocons d'avoine", "avoine"),
    "zucchini": ("calabacin", "calabacita", "zucchini", "courgette", "abobrinha"),
}

_MESSAGES = {
    "es": {
        "needs_input": (
            "Escribe hasta 8 ingredientes separados por comas. Ejemplo: Tengo pollo, arroz y ajo. "
            "Usa nombres sin cantidades. Si hay restricciones, revísalas con la receta antes de cocinar."
        ),
        "empty": "No encontré una receta completa para ese ingrediente principal. Prueba otro ingrediente primero.",
        "fallback_title": "Receta",
        "unknown_measure": "cantidad no indicada",
        "none_confirmed": "Ningún ingrediente confirmado",
        "none_missing": "No faltan ingredientes por nombre; confirma las cantidades",
        "summary": (
            "**{title}**\n\nCoinciden: {have}.\n\nFaltan: {missing}.\n\n"
            "[Ver receta e instrucciones]({source})\n\n"
            "Comparación por nombre, no por cantidad disponible. Resultado elegido entre hasta 3 recetas consultadas.\n"
            "Datos e imágenes: TheMealDB."
        ),
    },
    "en": {
        "needs_input": (
            "Enter up to 8 ingredients separated by commas. Example: I have chicken, rice, garlic. "
            "Use names without quantities. Review dietary restrictions against the source recipe before cooking."
        ),
        "empty": "No complete recipe was found for that main ingredient. Try putting another ingredient first.",
        "fallback_title": "Recipe",
        "unknown_measure": "quantity not specified",
        "none_confirmed": "No confirmed ingredients",
        "none_missing": "No missing ingredients by name; confirm quantities",
        "summary": (
            "**{title}**\n\nMatched: {have}.\n\nMissing: {missing}.\n\n"
            "[View recipe & instructions]({source})\n\n"
            "Matched by name, not available quantity. Selected from up to 3 queried recipes.\n"
            "Data and imagery: TheMealDB."
        ),
    },
    "pt": {
        "needs_input": (
            "Escreva até 8 ingredientes separados por vírgulas. Exemplo: Tenho frango, arroz e alho. "
            "Use nomes sem quantidades. Confira restrições alimentares na receita original antes de cozinhar."
        ),
        "empty": "Não foi encontrada uma receita completa para esse ingrediente principal. Tente outro ingrediente primeiro.",
        "fallback_title": "Receita",
        "unknown_measure": "quantidade não indicada",
        "none_confirmed": "Nenhum ingrediente confirmado",
        "none_missing": "Não faltam ingredientes por nome; confirme as quantidades",
        "summary": (
            "**{title}**\n\nDisponíveis: {have}.\n\nFaltam: {missing}.\n\n"
            "[Ver receita e instruções]({source})\n\n"
            "Comparação por nome, não por quantidade disponível. Resultado escolhido entre até 3 receitas consultadas.\n"
            "Dados e imagens: TheMealDB."
        ),
    },
    "fr": {
        "needs_input": (
            "Indiquez jusqu'à 8 ingrédients séparés par des virgules. Exemple : J'ai poulet, riz et ail. "
            "Utilisez des noms sans quantités. Vérifiez les restrictions alimentaires dans la recette d'origine."
        ),
        "empty": "Aucune recette complète trouvée pour cet ingrédient principal. Essayez un autre ingrédient en premier.",
        "fallback_title": "Recette",
        "unknown_measure": "quantité non précisée",
        "none_confirmed": "Aucun ingrédient confirmé",
        "none_missing": "Aucun ingrédient manquant par nom ; vérifiez les quantités",
        "summary": (
            "**{title}**\n\nDisponibles : {have}.\n\nManquants : {missing}.\n\n"
            "[Voir la recette et les instructions]({source})\n\n"
            "Comparaison par nom, pas par quantité disponible. Sélectionnée parmi jusqu'à 3 recettes consultées.\n"
            "Données et images : TheMealDB."
        ),
    },
}

_EXCLUSION_RE = re.compile(
    r"\b(no tengo|sin|without|allergic|alergia|except|nao tenho|sem|je n ai pas|je nai pas|sans|allergique)\b"
)


_LANG_HINTS = {
    "en": (
        "i have", "chicken", "rice", "garlic", "onion", "tomato", "cheese",
        "egg", "eggs", "potato", "potatoes", "milk", "hello", "hi", "cook",
        "recipe", "recipes", "what", "can", "with", "without", "tomato sauce",
    ),
    "es": (
        "tengo", "pollo", "ajo", "salsa", "cebolla", "queso", "huevo", "huevos",
        "papa", "papas", "patata", "patatas", "leche", "hola", "cocinar",
        "receta", "recetas", "puedo", "quiero", "sin", "con", "calabacin",
        "limon", "atun", "brocoli", "espinaca", "salsa de tomate",
    ),
    "pt": (
        "tenho", "frango", "alho", "molho", "cebola", "queijo", "ovo", "ovos",
        "batata", "batatas", "leite", "ola", "cozinhar", "receita", "receitas",
        "posso", "sem", "abobrinha", "limao", "atum", "brocolis", "nao",
        "molho de tomate",
    ),
    "fr": (
        "j ai", "poulet", "riz", "ail", "oignon", "oignons", "fromage",
        "oeuf", "oeufs", "pomme", "pommes", "lait", "bonjour", "salut",
        "cuisiner", "recette", "recettes", "puis", "veux", "sans", "avec",
        "courgette", "citron", "thon", "sauce tomate",
    ),
}


def detect_message_lang(text: str, default: str = "en") -> str:
    """Detect user message language across en/es/pt/fr, defaulting to English."""
    raw = str(text or "")
    if not raw.strip():
        return default
    scores = {code: 0 for code in ("en", "es", "pt", "fr")}
    if any(ch in raw for ch in ("¿", "¡", "ñ", "Ñ")):
        scores["es"] += 2
    if any(ch in raw for ch in ("ç", "ã", "õ", "Ç", "Ã", "Õ")):
        scores["pt"] += 2

    norm = normalize(raw)
    tokens = set(re.findall(r"[a-z]+", norm))
    for code, hints in _LANG_HINTS.items():
        for hint in hints:
            if " " in hint:
                if re.search(rf"\b{re.escape(hint)}\b", norm):
                    scores[code] += 2
            elif hint in tokens:
                scores[code] += 1

    best_lang = default
    best_score = scores.get(default, 0)
    for code in ("en", "es", "pt", "fr"):
        if scores[code] > best_score:
            best_score = scores[code]
            best_lang = code
    return best_lang if best_score > 0 else default


def normalize_lang(lang: str | None) -> str:
    code = str(lang or "es").strip().lower().split("-")[0].split("_")[0]
    return code if code in SUPPORTED_LANGS else "es"


def normalize(value: str) -> str:
    value = "".join(c for c in unicodedata.normalize("NFKD", value.lower()) if not unicodedata.combining(c))
    value = value.replace("_", " ").replace("'", " ").replace("\u2019", " ")
    return re.sub(r"\s+", " ", value).strip()


LOOKUP = {normalize(alias): canonical for canonical, aliases in ALIASES.items() for alias in aliases}
_SORTED_ALIASES = sorted(LOOKUP.keys(), key=len, reverse=True)


def canonical(value: str) -> str:
    return LOOKUP.get(normalize(value), normalize(value))


def parse_pantry(text: str) -> list[str]:
    """Accept a declared ingredient list in ES/EN/PT/FR; never treat exclusions as available food."""
    if len(text) > 600:
        return []
    value = normalize(text)
    if _EXCLUSION_RE.search(value):
        return []
    value = re.split(r"[?¿.\n!¡]", value, maxsplit=1)[0]
    value = re.sub(
        r"^(?:tengo(?: en casa)?|i have|tenho(?: em casa)?|j ai|jai|mes ingredients|ingredients|ingredientes|os meus ingredientes)\s*:?\s*",
        "",
        value,
    )
    parts = re.split(r",|;|\by\b|\band\b|\be\b|\bet\b", value)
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


def extract_pantry_from_message(text: str) -> list[str]:
    """Extract known ingredients from conversational sentences while honoring exclusions."""
    if not text or len(text) > 600:
        return []
    value = normalize(text)
    if _EXCLUSION_RE.search(value):
        return []

    found: list[tuple[int, str]] = []
    occupied: list[tuple[int, int]] = []
    for alias in _SORTED_ALIASES:
        pattern = rf"\b{re.escape(alias)}\b"
        for match in re.finditer(pattern, value):
            start, end = match.span()
            if any(not (end <= s or start >= e) for s, e in occupied):
                continue
            occupied.append((start, end))
            found.append((start, LOOKUP[alias]))

    found.sort(key=lambda pair: pair[0])
    result: list[str] = []
    for _, key in found:
        if key not in result:
            result.append(key)
        if len(result) == 8:
            break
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


def _parse_instructions(raw: str) -> list[str]:
    text = (raw or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []
    chunks = [line.strip() for line in text.split("\n") if line.strip()]
    if len(chunks) == 1:
        parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", chunks[0]) if p.strip()]
        chunks = parts if len(parts) > 1 else chunks
    cleaned: list[str] = []
    for step in chunks:
        step = re.sub(r"^(?:step\s*\d+[:.)\-]?|\d+[.)])\s*", "", step, flags=re.IGNORECASE).strip()
        if step and step.lower() not in ("instructions", "method"):
            cleaned.append(step)
    return cleaned[:16]


def _safe_youtube_url(raw: str) -> str:
    cleaned = (raw or "").strip()
    if not cleaned:
        return ""
    parsed = urllib.parse.urlsplit(cleaned)
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https" and host in ("www.youtube.com", "youtube.com", "youtu.be"):
        return cleaned
    return ""


def _serialize_meal(meal: dict, match: dict) -> dict:
    meal_id = str(meal.get("idMeal") or "").strip()
    title = str(meal.get("strMeal") or "Receta").strip()
    source = f"https://www.themealdb.com/meal/{meal_id}" if meal_id else ""
    raw_thumb = str(meal.get("strMealThumb") or "").strip()
    parsed_thumb = urllib.parse.urlsplit(raw_thumb) if raw_thumb else None
    image_url = (
        raw_thumb
        if parsed_thumb and parsed_thumb.scheme == "https" and parsed_thumb.netloc == "www.themealdb.com"
        else ""
    )
    instructions = str(meal.get("strInstructions") or "").strip()
    return {
        "id": meal_id,
        "recipe_name": title,
        "source_url": source,
        "image_url": image_url,
        "youtube_url": _safe_youtube_url(str(meal.get("strYoutube") or "")),
        "category": str(meal.get("strCategory") or "").strip(),
        "area": str(meal.get("strArea") or "").strip(),
        "instructions": instructions,
        "steps": _parse_instructions(instructions),
        "provider": "TheMealDB",
        "coverage": round(match["coverage"], 4),
        "matched": match["matched"],
        "missing": match["missing"],
    }


def _get_json(endpoint: str, query: dict) -> dict:
    key = urllib.parse.quote(os.getenv("THEMEALDB_API_KEY", "1").strip() or "1", safe="")
    url = f"https://www.themealdb.com/api/json/v1/{key}/{endpoint}?{urllib.parse.urlencode(query)}"
    request = urllib.request.Request(url, headers={"User-Agent": "PantryGo/0.2", "Accept": "application/json"})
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


async def find_meals(
    user_text: str,
    *,
    lang: str = "es",
    max_recipes: int = 6,
    relaxed: bool = False,
    recipe_page: str = "",
) -> dict:
    """Search TheMealDB and return up to `max_recipes` ranked complete recipes."""
    started = time.perf_counter()
    resolved_lang = normalize_lang(lang)
    msgs = _MESSAGES[resolved_lang]
    pantry = extract_pantry_from_message(user_text) if relaxed else parse_pantry(user_text)
    if not pantry:
        return {
            "text": msgs["needs_input"],
            "model": "none",
            "status": "needs_input",
            "lang": resolved_lang,
            "pantry": [],
            "recipes": [],
        }

    limit = min(6, max(1, int(max_recipes)))
    listing = await asyncio.to_thread(_get_json, "filter.php", {"i": pantry[0]})
    candidates = listing.get("meals") or []
    if not isinstance(candidates, list):
        raise RuntimeError("Invalid TheMealDB results")

    ids = []
    for item in candidates:
        code = str(item.get("idMeal") or "") if isinstance(item, dict) else ""
        if code.isdigit() and code not in ids:
            ids.append(code)
        if len(ids) == limit:
            break

    replies = await asyncio.gather(
        *[asyncio.to_thread(_get_json, "lookup.php", {"i": code}) for code in ids],
        return_exceptions=True,
    )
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
        return {
            "text": msgs["empty"],
            "model": "none",
            "status": "empty",
            "lang": resolved_lang,
            "pantry": pantry,
            "recipes": [],
        }

    ranked = sorted(meals, key=lambda pair: (pair[1]["coverage"], len(pair[1]["matched"])), reverse=True)
    serialized = [_serialize_meal(m, match) for m, match in ranked]
    top = serialized[0]
    title = top["recipe_name"] or msgs["fallback_title"]
    source = top["source_url"]

    def display(item):
        return f"{item['name']} ({item['measure'] or msgs['unknown_measure']})"

    have = ", ".join(display(item) for item in top["matched"]) or msgs["none_confirmed"]
    missing = ", ".join(display(item) for item in top["missing"]) or msgs["none_missing"]
    recipe_link = f"{recipe_page}?recipe={top['id']}#recipes" if recipe_page else source
    text = msgs["summary"].format(title=title, have=have, missing=missing, source=recipe_link)

    return {
        "text": text,
        "recipe_name": title,
        "source_url": source,
        "image_url": top["image_url"],
        "youtube_url": top["youtube_url"],
        "category": top["category"],
        "area": top["area"],
        "instructions": top["instructions"],
        "steps": top["steps"],
        "provider": "TheMealDB",
        "coverage": top["coverage"],
        "candidates_checked": len(serialized),
        "matched": top["matched"],
        "missing": top["missing"],
        "recipes": serialized,
        "pantry": pantry,
        "lang": resolved_lang,
        "model": "none · TheMealDB",
        "status": "completed",
        "latency_ms": int((time.perf_counter() - started) * 1000),
    }


async def find_meal(
    user_text: str, *, history=None, lang: str = "es", relaxed: bool = False, recipe_page: str = ""
) -> dict:
    return await find_meals(user_text, lang=lang, max_recipes=3, relaxed=relaxed, recipe_page=recipe_page)


async def find_meal_by_id(meal_id: str, pantry_text: str = "") -> dict | None:
    response = await asyncio.to_thread(_get_json, "lookup.php", {"i": meal_id})
    meals = response.get("meals")
    if not isinstance(meals, list):
        return None
    for meal in meals:
        if isinstance(meal, dict) and str(meal.get("idMeal")) == meal_id and ingredients_of(meal):
            match = compare_pantry(meal, extract_pantry_from_message(pantry_text))
            return _serialize_meal(meal, match)
    return None
