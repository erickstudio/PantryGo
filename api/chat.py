"""Conversational culinary AI agent endpoint (/api/chat)."""

import asyncio
import json
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fetch-agent"))
from culinary_agent import run_agent_turn
from meal_tools import normalize_lang


_ERRORS = {
    "es": {
        "method": "Usa POST con un mensaje o lista de ingredientes.",
        "ctype": "Se requiere application/json.",
        "bad_input": "Escribe una consulta de hasta 600 caracteres o selecciona ingredientes.",
        "unavailable": "El asistente culinario no pudo responder ahora. Intenta de nuevo.",
    },
    "en": {
        "method": "Use POST with a message or ingredient list.",
        "ctype": "application/json is required.",
        "bad_input": "Enter a message up to 600 characters or select ingredients.",
        "unavailable": "The culinary assistant could not respond right now. Please try again.",
    },
    "pt": {
        "method": "Use POST com uma mensagem ou lista de ingredientes.",
        "ctype": "application/json é obrigatório.",
        "bad_input": "Escreva uma mensagem de até 600 caracteres ou selecione ingredientes.",
        "unavailable": "O assistente culinário não pôde responder agora. Tente novamente.",
    },
    "fr": {
        "method": "Utilisez POST avec un message ou une liste d'ingrédients.",
        "ctype": "application/json est requis.",
        "bad_input": "Saisissez un message de 600 caractères maximum ou sélectionnez des ingrédients.",
        "unavailable": "L'assistant culinaire n'a pas pu répondre pour le moment. Réessayez.",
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
            if not 0 < size <= 4096:
                raise ValueError("Invalid size")
            payload = json.loads(self.rfile.read(size).decode("utf-8"))
            if not isinstance(payload, dict):
                raise ValueError("Invalid payload")
            lang = normalize_lang(payload.get("lang"))
            message = payload.get("message", "")
            if not isinstance(message, str) or len(message.strip()) > 600:
                raise ValueError("Invalid message")
            pantry = payload.get("pantry")
            if pantry is not None:
                if not isinstance(pantry, list) or len(pantry) > 12 or not all(isinstance(x, str) for x in pantry):
                    raise ValueError("Invalid pantry")
            history = payload.get("history")
            if history is not None:
                if not isinstance(history, list) or len(history) > 8:
                    raise ValueError("Invalid history")
            if not message.strip() and not pantry:
                raise ValueError("Empty turn")
        except (ValueError, UnicodeError):
            self.respond(400, {"error": _ERRORS[lang]["bad_input"]})
            return

        try:
            result = asyncio.run(
                asyncio.wait_for(
                    run_agent_turn(message, pantry=pantry, history=history, lang=lang),
                    timeout=14,
                )
            )
            self.respond(200, result)
        except (TimeoutError, RuntimeError):
            self.respond(
                503,
                {"status": "provider_unavailable", "error": _ERRORS[lang]["unavailable"]},
            )
