"""Small, bounded multilingual TheMealDB workflow. No LLM or paid API key required."""

from __future__ import annotations

import asyncio
import json
import os
import re
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

from rate_limiter import reserve_provider_call


SUPPORTED_LANGS = ("es", "en", "pt", "fr")

ALIASES = {
    "chicken_breast": (
        "pollo", "pechuga", "pechuga de pollo", "muslo de pollo", "muslos de pollo",
        "chicken", "chicken breast", "chicken breasts", "chicken thigh", "chicken thighs",
        "boneless skinless chicken breast", "boneless skinless chicken breasts",
        "boneless skinless chicken thigh", "boneless skinless chicken thighs",
        "chicken tenders", "chicken fillets",
        "frango", "peito de frango", "coxa de frango",
        "poulet", "blanc de poulet", "filet de poulet", "cuisse de poulet",
    ),
    "rice": (
        "arroz", "arroz blanco", "arroz cocido", "arroz jazmin",
        "rice", "white rice", "jasmine rice", "long grain rice", "cooked rice", "steamed rice", "cold rice", "day old rice",
        "riz", "riz blanc",
    ),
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
    "soy_sauce": (
        "salsa de soja", "salsa de soya",
        "soy sauce", "light soy sauce", "dark soy sauce", "low sodium soy sauce", "reduced sodium soy sauce",
        "molho shoyu", "shoyu", "molho de soja", "sauce soja",
    ),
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
            "[Ver receta e instrucciones]({source})"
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
            "[View recipe & instructions]({source})"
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
            "[Ver receita e instruções]({source})"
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
            "[Voir la recette et les instructions]({source})"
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

_UNIT_ALT = (
    r"cups?|tbsps?|tablespoons?|tsps?|teaspoons?|oz|ounces?|lbs?|pounds?|kg|grams?|g|ml|"
    r"liters?|litres?|l|pints?|quarts?|cloves?|slices?|pieces?|cans?|jars?|packages?|pkgs?|"
    r"bunches?|sprigs?|stalks?|heads?|pinch(?:es)?|dash(?:es)?|handfuls?|strips?"
)
_QTY_TOKEN = r"(?:\d+(?:[.,/]\d+)?|[¼½¾⅓⅔⅛])(?:\s*(?:-|to)\s*(?:\d+(?:[.,/]\d+)?|[¼½¾⅓⅔⅛]))?"
_LEADING_QTY_RE = re.compile(
    rf"^(?P<qty>{_QTY_TOKEN}(?:\s+{_QTY_TOKEN})*)\s*(?P<unit>(?:{_UNIT_ALT})\b\.?)?\s*(?:of\b\s*)?",
    re.IGNORECASE,
)
_LEADING_BARE_UNIT_RE = re.compile(rf"^(?:{_UNIT_ALT})\b\.?\s+(?:of\b\s*)?", re.IGNORECASE)
_TRAILING_PREP_RE = re.compile(
    r",\s*(?:diced|chopped|minced|sliced|beaten|lightly beaten|whisked|crushed|grated|shredded|"
    r"peeled|halved|quartered|cubed|julienned|divided|optional|to taste|frozen|thawed|drained|"
    r"rinsed|cooked|uncooked|room temperature|at room temperature|cut into\b.*|plus more\b.*|or more\b.*)$",
    re.IGNORECASE,
)
_SAFE_MODIFIER_WORDS = {
    "large", "medium", "small", "fresh", "freshly", "boneless", "skinless", "raw", "cooked",
    "uncooked", "steamed", "cold", "warm", "hot", "minced", "chopped", "diced", "sliced",
    "crushed", "grated", "shredded", "beaten", "whisked", "lightly", "finely", "roughly",
    "peeled", "halved", "quartered", "cubed", "lean", "unsalted", "salted", "organic",
    "frozen", "canned", "dried", "plain", "regular", "leftover", "optional", "divided",
}


def split_leading_measure(raw: str) -> tuple[str, str]:
    """Separate a leading quantity/unit prefix from an ingredient description when present."""
    text = str(raw or "").strip()
    if not text:
        return "", ""
    match = _LEADING_QTY_RE.match(text)
    if not match:
        return text, ""
    rest = text[match.end():].strip()
    if not rest:
        return text, ""
    measure = re.sub(r"\s+of$", "", match.group(0).strip(), flags=re.IGNORECASE).strip()
    return rest, measure


def _clean_ingredient_phrase(value: str) -> str:
    cleaned = re.sub(r"\([^)]*\)", " ", str(value or ""))
    cleaned = cleaned.split(";", 1)[0]
    cleaned = "".join(c for c in unicodedata.normalize("NFKD", cleaned.lower()) if not unicodedata.combining(c))
    cleaned = cleaned.replace("_", " ").replace("'", " ").replace("\u2019", " ").replace("-", " ")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    for _ in range(3):
        prev = cleaned
        cleaned = _LEADING_QTY_RE.sub("", cleaned, count=1).strip()
        cleaned = _LEADING_BARE_UNIT_RE.sub("", cleaned, count=1).strip()
        cleaned = _TRAILING_PREP_RE.sub("", cleaned).strip()
        if cleaned == prev:
            break
    cleaned = re.sub(r"[,.;:/]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if cleaned in LOOKUP:
        return LOOKUP[cleaned]
    cleaned = re.sub(r"\b(?:low sodium|reduced sodium|less sodium|day old|room temperature|to taste)\b", " ", cleaned)
    tokens = [tok for tok in cleaned.split() if tok not in _SAFE_MODIFIER_WORDS]
    stripped = re.sub(r"\s+", " ", " ".join(tokens)).strip()
    return LOOKUP.get(stripped, stripped)


def canonical(value: str) -> str:
    norm = normalize(value)
    if norm in LOOKUP:
        return LOOKUP[norm]
    cleaned = _clean_ingredient_phrase(value)
    if cleaned in LOOKUP.values() or cleaned in LOOKUP:
        return LOOKUP.get(cleaned, cleaned)
    if " or " in cleaned:
        for alt in cleaned.split(" or "):
            alt_clean = _clean_ingredient_phrase(alt)
            if alt_clean in LOOKUP.values() or alt_clean in LOOKUP:
                return LOOKUP.get(alt_clean, alt_clean)
    return cleaned or norm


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


_MEALDB_CACHE: dict[tuple[str, tuple[tuple[str, str], ...]], tuple[float, dict]] = {}
_MEALDB_CACHE_LOCK = threading.Lock()
_MEALDB_CACHE_TTL = 900.0
_MEALDB_CACHE_MAX = 128


def clear_mealdb_cache() -> None:
    """Clear the bounded in-memory TheMealDB cache (used in tests)."""
    with _MEALDB_CACHE_LOCK:
        _MEALDB_CACHE.clear()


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


_LIVE_GET_JSON = _get_json


def _fetch_mealdb(endpoint: str, query: dict, *, required: bool = True) -> dict | None:
    """Read TheMealDB with a 15-minute live cache; reserve quota only on live cache misses."""
    use_cache = _get_json is _LIVE_GET_JSON
    cache_key = (endpoint, tuple(sorted((str(k), str(v)) for k, v in query.items())))
    if use_cache:
        now = time.monotonic()
        with _MEALDB_CACHE_LOCK:
            cached = _MEALDB_CACHE.get(cache_key)
            if cached and (now - cached[0]) < _MEALDB_CACHE_TTL:
                return cached[1]
            if cached:
                _MEALDB_CACHE.pop(cache_key, None)

    if not reserve_provider_call("themealdb")["allowed"]:
        if required:
            raise RuntimeError("TheMealDB budget limit reached")
        return None

    data = _get_json(endpoint, query)
    if use_cache:
        now = time.monotonic()
        with _MEALDB_CACHE_LOCK:
            if len(_MEALDB_CACHE) >= _MEALDB_CACHE_MAX:
                oldest_key = min(_MEALDB_CACHE.items(), key=lambda kv: kv[1][0])[0]
                _MEALDB_CACHE.pop(oldest_key, None)
            _MEALDB_CACHE[cache_key] = (now, data)
    return data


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

    limit = min(3, max(1, int(max_recipes)))
    listing = await asyncio.to_thread(_fetch_mealdb, "filter.php", {"i": pantry[0]}, required=True)
    candidates = (listing or {}).get("meals") or []
    if not isinstance(candidates, list):
        raise RuntimeError("Invalid TheMealDB results")

    filter_hits: dict[str, set[str]] = {}
    meal_names: dict[str, str] = {}
    ordered_ids: list[str] = []
    primary_ids: list[str] = []
    for item in candidates:
        if not isinstance(item, dict):
            continue
        code = str(item.get("idMeal") or "")
        if code.isdigit() and code not in filter_hits:
            filter_hits[code] = {pantry[0]}
            meal_names[code] = str(item.get("strMeal") or "")
            ordered_ids.append(code)
            primary_ids.append(code)

    if len(primary_ids) > limit and len(pantry) >= 2:
        secondary_keys = list(pantry[1:3])
        sec_replies = await asyncio.gather(
            *[asyncio.to_thread(_fetch_mealdb, "filter.php", {"i": key}, required=False) for key in secondary_keys],
            return_exceptions=True,
        )
        for key, sec_reply in zip(secondary_keys, sec_replies):
            if isinstance(sec_reply, Exception) or not isinstance(sec_reply, dict):
                continue
            sec_meals = sec_reply.get("meals") or []
            if not isinstance(sec_meals, list):
                continue
            for item in sec_meals:
                if not isinstance(item, dict):
                    continue
                code = str(item.get("idMeal") or "")
                if not code.isdigit():
                    continue
                if code not in filter_hits:
                    filter_hits[code] = set()
                    ordered_ids.append(code)
                filter_hits[code].add(key)
                if not meal_names.get(code):
                    meal_names[code] = str(item.get("strMeal") or "")

    def _title_matches_pantry(title_lower: str, key: str) -> bool:
        if key == "chicken_breast":
            return bool(re.search(r"\bchicken\b", title_lower))
        if "_" in key:
            return bool(re.search(rf"\b{re.escape(key.replace('_', ' '))}\b", title_lower))
        return bool(re.search(rf"\b{re.escape(key)}s?\b", title_lower))

    if len(primary_ids) > limit and len(pantry) >= 2:
        primary_set = set(primary_ids)
        order_idx = {code: idx for idx, code in enumerate(ordered_ids)}

        def _candidate_rank(code: str) -> tuple[int, int, int, int]:
            title_lower = meal_names.get(code, "").lower()
            estimated = set(filter_hits.get(code, set()))
            for key in pantry:
                if key not in estimated and _title_matches_pantry(title_lower, key):
                    estimated.add(key)
            return (
                len(estimated),
                len(filter_hits.get(code, set())),
                1 if code in primary_set else 0,
                -order_idx[code],
            )

        ids = sorted(ordered_ids, key=_candidate_rank, reverse=True)[:limit]
    else:
        ids = ordered_ids[:limit]

    replies = await asyncio.gather(
        *[asyncio.to_thread(_fetch_mealdb, "lookup.php", {"i": code}, required=False) for code in ids],
        return_exceptions=True,
    )
    meals = []
    budget_denied = False
    for code, reply in zip(ids, replies):
        if reply is None:
            budget_denied = True
            continue
        if isinstance(reply, Exception):
            continue
        details = reply.get("meals") or []
        if isinstance(details, list):
            for meal in details:
                if isinstance(meal, dict) and str(meal.get("idMeal")) == code and ingredients_of(meal):
                    meals.append((meal, compare_pantry(meal, pantry)))

    if not meals:
        if ids and budget_denied and not any(isinstance(reply, dict) for reply in replies):
            raise RuntimeError("TheMealDB budget limit reached")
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
    response = await asyncio.to_thread(_fetch_mealdb, "lookup.php", {"i": meal_id}, required=True)
    meals = (response or {}).get("meals")
    if not isinstance(meals, list):
        return None
    for meal in meals:
        if isinstance(meal, dict) and str(meal.get("idMeal")) == meal_id and ingredients_of(meal):
            match = compare_pantry(meal, extract_pantry_from_message(pantry_text))
            return _serialize_meal(meal, match)
    return None
