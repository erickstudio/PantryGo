"""Conversational culinary AI agent endpoint (/api/chat)."""

import asyncio
import json
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fetch-agent"))
from culinary_agent import run_agent_turn
from meal_tools import normalize_lang
from rate_limiter import (
    check_inbound_limit,
    extract_client_ip,
    hash_identifier,
    is_gemini_region_allowed,
)


_ERRORS = {
    "es": {
        "method": "Usa POST con un mensaje o lista de ingredientes.",
        "ctype": "Se requiere application/json.",
        "bad_input": "Escribe una consulta de hasta 600 caracteres o selecciona ingredientes.",
        "rate_limit": "Has alcanzado el límite temporal de consultas. Intenta en unos segundos.",
        "unavailable": "El asistente culinario no pudo responder ahora. Intenta de nuevo.",
    },
    "en": {
        "method": "Use POST with a message or ingredient list.",
        "ctype": "application/json is required.",
        "bad_input": "Enter a message up to 600 characters or select ingredients.",
        "rate_limit": "Temporary request limit reached. Please try again shortly.",
        "unavailable": "The culinary assistant could not respond right now. Please try again.",
    },
    "pt": {
        "method": "Use POST com uma mensagem ou lista de ingredientes.",
        "ctype": "application/json é obrigatório.",
        "bad_input": "Escreva uma mensagem de até 600 caracteres ou selecione ingredientes.",
        "rate_limit": "Limite temporário de consultas atingido. Tente novamente em instantes.",
        "unavailable": "O assistente culinário não pôde responder agora. Tente novamente.",
    },
    "fr": {
        "method": "Utilisez POST avec un message ou une liste d'ingrédients.",
        "ctype": "application/json est requis.",
        "bad_input": "Saisissez un message de 600 caractères maximum ou sélectionnez des ingrédients.",
        "rate_limit": "Limite temporaire de requêtes atteinte. Réessayez dans un instant.",
        "unavailable": "L'assistant culinaire n'a pas pu répondre pour le moment. Réessayez.",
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

        ip_hash = hash_identifier(extract_client_ip(self.headers), "ip")
        inbound = check_inbound_limit("chat", ip_hash)
        if not inbound["allowed"]:
            self.respond(
                429,
                {"status": "rate_limited", "error": _ERRORS[lang]["rate_limit"]},
                extra_headers={"Retry-After": str(max(1, inbound["retry_after"]))},
            )
            return

        raw_session = (
            self.headers.get("X-PantryGo-Session")
            or self.headers.get("Cookie")
            or ""
        ).strip()
        session_hash = hash_identifier(raw_session, "sess") if raw_session else ip_hash
        region_allowed = is_gemini_region_allowed(self.headers)

        try:
            result = asyncio.run(
                asyncio.wait_for(
                    run_agent_turn(
                        message,
                        pantry=pantry,
                        history=history,
                        lang=lang,
                        client_ip_hash=ip_hash,
                        session_hash=session_hash,
                        region_allowed=region_allowed,
                    ),
                    timeout=14,
                )
            )
            self.respond(200, result)
        except (TimeoutError, RuntimeError):
            self.respond(
                503,
                {"status": "provider_unavailable", "error": _ERRORS[lang]["unavailable"]},
            )
