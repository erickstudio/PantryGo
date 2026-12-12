"""Edamam Nutrition Analysis endpoint (via RapidAPI, server-side key only)."""

import asyncio
import json
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fetch-agent"))
from meal_tools import normalize_lang
from providers import analyze_edamam_nutrition


_ERRORS = {
    "es": {
        "method": "Usa POST con una línea de ingrediente (ej. 100g chicken breast).",
        "ctype": "Se requiere application/json.",
        "bad_query": "Escribe un ingrediente con cantidad de hasta 300 caracteres.",
        "unavailable": "El servicio de análisis nutricional no respondió.",
    },
    "en": {
        "method": "Use POST with an ingredient line (e.g. 100g chicken breast).",
        "ctype": "application/json is required.",
        "bad_query": "Enter an ingredient with quantity up to 300 characters.",
        "unavailable": "The nutrition analysis service did not respond.",
    },
    "pt": {
        "method": "Use POST com um ingrediente e quantidade (ex. 100g chicken breast).",
        "ctype": "application/json é obrigatório.",
        "bad_query": "Escreva um ingrediente com quantidade de até 300 caracteres.",
        "unavailable": "O serviço de análise nutricional não respondeu.",
    },
    "fr": {
        "method": "Utilisez POST avec un ingrédient et une quantité (ex. 100g chicken breast).",
        "ctype": "application/json est requis.",
        "bad_query": "Saisissez un ingrédient avec quantité de 300 caractères maximum.",
        "unavailable": "Le service d'analyse nutritionnelle n'a pas répondu.",
    },
}


class handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def respond(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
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
            ingredient = payload.get("ingredient")
            if not isinstance(ingredient, str) or not 1 <= len(ingredient.strip()) <= 300:
                raise ValueError("Invalid ingredient")
        except (ValueError, UnicodeError):
            self.respond(400, {"error": _ERRORS[lang]["bad_query"]})
            return
        try:
            result = asyncio.run(
                asyncio.wait_for(analyze_edamam_nutrition(ingredient), timeout=10)
            )
            result["lang"] = lang
            self.respond(200, result)
        except (TimeoutError, RuntimeError):
            self.respond(
                503,
                {"status": "provider_unavailable", "error": _ERRORS[lang]["unavailable"]},
            )
