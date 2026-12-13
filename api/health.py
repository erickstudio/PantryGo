import json
import os
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fetch-agent"))
from llm_client import resolve_gemini_config, resolve_llm_config
from meal_tools import SUPPORTED_LANGS
from providers import provider_capabilities


class handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        cfg = resolve_llm_config()
        gcfg = resolve_gemini_config()
        handle = os.getenv("NEXT_PUBLIC_FETCH_HANDLE", "").strip().lstrip("@")
        address = os.getenv("FETCH_AGENT_ADDRESS", "").strip()
        valid_handle = handle if handle and handle != "your-agent-handle" else ""
        valid_address = address if address.startswith("agent1") else ""

        body = json.dumps({
            "ok": True,
            "service": "PantryGo",
            "version": "0.3.0",
            "languages": list(SUPPORTED_LANGS),
            "providers": provider_capabilities(),
            "agent": {
                "llm_provider": "gemini" if gcfg["enabled"] else cfg["provider"],
                "llm_configured": bool((gcfg["enabled"] and gcfg["api_key"]) or (cfg.get("api_key") and cfg.get("model_id"))),
                "llm_model": gcfg["model_id"] if gcfg["enabled"] else (cfg.get("model_id") or ""),
                "gemini_enabled": bool(gcfg["enabled"]),
                "fetch_handle": valid_handle,
                "asi1_url": f"https://asi1.ai/ai/{urllib.parse.quote(valid_handle, safe='')}" if valid_handle else "",
                "agentverse_address": valid_address,
                "agentverse_url": f"https://agentverse.ai/agents/details/{valid_address}/profile" if valid_address else "",
            },
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
