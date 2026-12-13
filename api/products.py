"""Open Food Facts product search and barcode lookup endpoint."""

import asyncio
import json
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fetch-agent"))
from meal_tools import normalize_lang
from providers import search_openfoodfacts
from rate_limiter import check_inbound_limit, extract_client_ip, hash_identifier


_ERRORS = {
    "es": {
        "method": "Usa POST con un término de búsqueda o código de barras.",
        "ctype": "Se requiere application/json.",
        "bad_query": "Escribe un producto o código de barras de hasta 200 caracteres.",
        "rate_limit": "Has alcanzado el límite temporal de búsquedas de productos.",
        "unavailable": "Open Food Facts no respondió. Intenta de nuevo en unos segundos.",
    },
    "en": {
        "method": "Use POST with a product query or barcode.",
        "ctype": "application/json is required.",
        "bad_query": "Enter a product name or barcode up to 200 characters.",
        "rate_limit": "Temporary product search limit reached.",
        "unavailable": "Open Food Facts did not respond. Try again in a few seconds.",
    },
    "pt": {
        "method": "Use POST com um produto ou código de barras.",
        "ctype": "application/json é obrigatório.",
        "bad_query": "Escreva um produto ou código de barras de até 200 caracteres.",
        "rate_limit": "Limite temporário de busca de produtos atingido.",
        "unavailable": "Open Food Facts não respondeu. Tente novamente em alguns segundos.",
    },
    "fr": {
        "method": "Utilisez POST avec un produit ou un code-barres.",
        "ctype": "application/json est requis.",
        "bad_query": "Saisissez un produit ou un code-barres de 200 caractères maximum.",
        "rate_limit": "Limite temporaire de recherche de produits atteinte.",
        "unavailable": "Open Food Facts n'a pas répondu. Réessayez dans quelques secondes.",
    },
}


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
            query = payload.get("query")
            if not isinstance(query, str) or not 1 <= len(query.strip()) <= 200:
                raise ValueError("Invalid query")
        except (ValueError, UnicodeError):
            self.respond(400, {"error": _ERRORS[lang]["bad_query"]})
            return

        ip_hash = hash_identifier(extract_client_ip(self.headers), "ip")
        inbound = check_inbound_limit("products", ip_hash)
        if not inbound["allowed"]:
            self.respond(
                429,
                {"status": "rate_limited", "error": _ERRORS[lang]["rate_limit"]},
                extra_headers={"Retry-After": str(max(1, inbound["retry_after"]))},
            )
            return
        try:
            result = asyncio.run(
                asyncio.wait_for(search_openfoodfacts(query, lang=lang, limit=4), timeout=10)
            )
            result["lang"] = lang
            self.respond(200, result)
        except (TimeoutError, RuntimeError):
            self.respond(
                503,
                {"status": "provider_unavailable", "error": _ERRORS[lang]["unavailable"]},
            )
