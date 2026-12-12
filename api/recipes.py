"""Public recipe lookup on Vercel; no persistent uAgent process starts here."""

import asyncio
import json
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fetch-agent"))
from meal_tools import find_meal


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
        self.respond(405, {"error": "Usa POST con una lista de ingredientes."})

    def do_POST(self):
        if self.headers.get("Content-Type", "").split(";")[0].lower() != "application/json":
            self.respond(415, {"error": "Se requiere application/json."})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 2048:
                raise ValueError("Invalid size")
            payload = json.loads(self.rfile.read(size).decode("utf-8"))
            query = payload.get("query") if isinstance(payload, dict) else None
            if not isinstance(query, str) or not 1 <= len(query.strip()) <= 600:
                raise ValueError("Invalid query")
        except (ValueError, UnicodeError):
            self.respond(400, {"error": "Escribe una lista de ingredientes de hasta 600 caracteres."})
            return
        try:
            result = asyncio.run(asyncio.wait_for(find_meal(query), timeout=12))
            self.respond(200, result)
        except (TimeoutError, RuntimeError):
            self.respond(503, {"status": "provider_unavailable", "error": "La fuente de recetas no respondió. Intenta de nuevo en unos segundos."})
