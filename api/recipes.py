"""Public recipe lookup on Vercel; no persistent uAgent process starts here."""

import asyncio
import json
import re
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fetch-agent"))
from meal_tools import find_meal, find_meal_by_id, normalize_lang
from providers import search_edamam_recipes, search_openfoodfacts
from rate_limiter import (
    check_inbound_limit,
    edamam_recipes_enabled,
    extract_client_ip,
    flag_enabled,
    hash_identifier,
)


_ERRORS = {
    "es": {
        "method": "Usa POST con una lista de ingredientes.",
        "ctype": "Se requiere application/json.",
        "bad_query": "Escribe una lista de ingredientes de hasta 600 caracteres.",
        "rate_limit": "Has alcanzado el límite temporal de búsquedas. Intenta en unos segundos.",
        "unavailable": "La fuente de recetas no respondió. Intenta de nuevo en unos segundos.",
        "not_found": "No encontramos esa receta.",
    },
    "en": {
        "method": "Use POST with an ingredients list.",
        "ctype": "application/json is required.",
        "bad_query": "Enter an ingredients list of up to 600 characters.",
        "rate_limit": "Temporary search limit reached. Please try again shortly.",
        "unavailable": "The recipe provider did not respond. Try again in a few seconds.",
        "not_found": "We couldn't find that recipe.",
    },
    "pt": {
        "method": "Use POST com uma lista de ingredientes.",
        "ctype": "application/json é obrigatório.",
        "bad_query": "Escreva uma lista de ingredientes de até 600 caracteres.",
        "rate_limit": "Limite temporário de buscas atingido. Tente novamente em instantes.",
        "unavailable": "A fonte de receitas não respondeu. Tente novamente em alguns segundos.",
        "not_found": "Não encontramos essa receita.",
    },
    "fr": {
        "method": "Utilisez POST avec une liste d'ingrédients.",
        "ctype": "application/json est requis.",
        "bad_query": "Saisissez une liste d'ingrédients de 600 caractères maximum.",
        "rate_limit": "Limite temporaire de recherches atteinte. Réessayez dans un instant.",
        "unavailable": "La source de recettes n'a pas répondu. Réessayez dans quelques secondes.",
        "not_found": "Cette recette est introuvable.",
    },
}


async def _lookup_all(query: str, lang: str, include_all_apis: bool) -> dict:
    result = await find_meal(query, lang=lang)
    status = result.get("status", "completed")
    providers = {
        "themealdb": {"status": status, "latency_ms": result.get("latency_ms", 0)},
    }
    additional_recipes = []
    products = []

    wants_edamam = include_all_apis and edamam_recipes_enabled()
    wants_products = include_all_apis and flag_enabled("RECIPES_ENRICH_PRODUCTS", False)
    if (wants_edamam or wants_products) and status in ("completed", "empty"):
        pantry = result.get("pantry") or []
        product_term = (
            str(pantry[0]).replace("_", " ")
            if pantry
            else query.split(",", maxsplit=1)[0].strip()[:80]
        )
        tasks = []
        if wants_edamam:
            tasks.append(("edamam", search_edamam_recipes(pantry, query, lang=lang, limit=3)))
        if wants_products:
            tasks.append(("off", search_openfoodfacts(product_term, lang=lang, limit=3)))

        results = await asyncio.gather(*(coro for _, coro in tasks), return_exceptions=True)
        for (tag, _), res in zip(tasks, results):
            if tag == "edamam":
                if isinstance(res, dict):
                    providers["edamam_recipes"] = {
                        "status": res.get("status", "unavailable"),
                        "http_status": res.get("http_status"),
                        "latency_ms": res.get("latency_ms", 0),
                    }
                    additional_recipes = res.get("recipes") or []
                else:
                    providers["edamam_recipes"] = {"status": "unavailable", "latency_ms": 0}
            elif tag == "off":
                if isinstance(res, dict):
                    providers["openfoodfacts"] = {
                        "status": res.get("status", "unavailable"),
                        "latency_ms": res.get("latency_ms", 0),
                    }
                    products = res.get("products") or []
                else:
                    providers["openfoodfacts"] = {"status": "unavailable", "latency_ms": 0}

    result["lang"] = lang
    result["providers"] = providers
    result["additional_recipes"] = additional_recipes
    result["products"] = products
    return result


class handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def respond(self, code, payload, extra_headers=None):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra_headers:
            for k, v in extra_headers.items():
                self.send_header(str(k), str(v))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.respond(405, {"error": _ERRORS["es"]["method"]})

    def do_POST(self):
        if self.headers.get("Content-Type", "").split(";")[0].lower() != "application/json":
            self.respond(415, {"error": _ERRORS["es"]["ctype"]})
            return
        lang = "es"
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 2048:
                raise ValueError("Invalid size")
            payload = json.loads(self.rfile.read(size).decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Invalid payload")
            lang = normalize_lang(payload.get("lang"))
            recipe_id = payload.get("recipe_id")
            if recipe_id is not None and (not isinstance(recipe_id, str) or not re.fullmatch(r"[0-9]{1,12}", recipe_id)):
                raise ValueError("Invalid recipe ID")
            query = payload.get("query", "")
            if not isinstance(query, str) or len(query.strip()) > 600 or (recipe_id is None and not query.strip()):
                raise ValueError("Invalid query")
            include_all_apis = bool(payload.get("include_all_apis", True))
        except (ValueError, UnicodeError):
            self.respond(400, {"error": _ERRORS[lang]["bad_query"]})
            return

        ip_hash = hash_identifier(extract_client_ip(self.headers), "ip")
        inbound = check_inbound_limit("recipes", ip_hash)
        if not inbound["allowed"]:
            self.respond(
                429,
                {"status": "rate_limited", "error": _ERRORS[lang]["rate_limit"]},
                extra_headers={"Retry-After": str(max(1, inbound["retry_after"]))},
            )
            return
        try:
            if recipe_id is not None:
                recipe = asyncio.run(asyncio.wait_for(find_meal_by_id(recipe_id, query), timeout=12))
                if recipe is None:
                    self.respond(404, {"error": _ERRORS[lang]["not_found"]})
                else:
                    self.respond(200, {"recipe": recipe})
                return
            result = asyncio.run(
                asyncio.wait_for(_lookup_all(query, lang, include_all_apis), timeout=12)
            )
            self.respond(200, result)
        except (TimeoutError, RuntimeError):
            self.respond(
                503,
                {"status": "provider_unavailable", "error": _ERRORS[lang]["unavailable"]},
            )
