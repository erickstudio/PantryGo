"""Run the PantryGo website and its existing HTTP handlers on localhost."""

import argparse
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent.parent
_ALLOWED_LOCAL_ENV_KEYS = {
    "THEMEALDB_API_KEY",
    "MEALDB_TIMEOUT_SECONDS",
    "PROVIDER_TIMEOUT_SECONDS",
    "RAPIDAPI_KEY",
    "RAPIDAPI_RECIPES_HOST",
    "RAPIDAPI_NUTRITION_HOST",
    "ASI_ONE_API_KEY",
    "ASI_ONE_BASE_URL",
    "ASI_ONE_MODEL",
    "GEMINI_AI",
    "GEMINI_API_KEY",
    "GEMINI_ENABLED",
    "GEMINI_MODEL",
    "GEMINI_AGENT_ENABLED",
    "EDAMAM_RECIPES_ENABLED",
    "EDAMAM_NUTRITION_ENABLED",
    "LLM_TIMEOUT_SECONDS",
    "NEXT_PUBLIC_FETCH_HANDLE",
    "FETCH_AGENT_ADDRESS",
}


def _load_local_api_env():
    """Load non-agent API keys from fetch-agent/.env for local HTTP testing only."""
    env_file = ROOT / "fetch-agent" / ".env"
    if not env_file.is_file():
        return
    try:
        for raw_line in env_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if key in _ALLOWED_LOCAL_ENV_KEYS and key not in os.environ:
                cleaned = value.strip()
                if cleaned:
                    os.environ[key] = cleaned
    except OSError:
        pass


_load_local_api_env()
sys.path.insert(0, str(ROOT))
from api.agent import handler as AgentHandler
from api.chat import handler as ChatHandler
from api.health import handler as HealthHandler
from api.nutrition import handler as NutritionHandler
from api.products import handler as ProductsHandler
from api.recipes import handler as RecipesHandler


class LocalHandler(SimpleHTTPRequestHandler):
    respond = RecipesHandler.respond

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/api/agent":
            AgentHandler.do_GET(self)
            return
        if path == "/api/health":
            HealthHandler.do_GET(self)
            return
        if path == "/api/chat":
            ChatHandler.do_GET(self)
            return
        if path == "/api/recipes":
            RecipesHandler.do_GET(self)
            return
        if path == "/api/products":
            ProductsHandler.do_GET(self)
            return
        if path == "/api/nutrition":
            NutritionHandler.do_GET(self)
            return
        super().do_GET()

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/api/agent":
            AgentHandler.do_POST(self)
            return
        if path == "/api/chat":
            ChatHandler.do_POST(self)
            return
        if path == "/api/recipes":
            RecipesHandler.do_POST(self)
            return
        if path == "/api/products":
            ProductsHandler.do_POST(self)
            return
        if path == "/api/nutrition":
            NutritionHandler.do_POST(self)
            return
        self.send_error(404)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    handler = partial(LocalHandler, directory=str(ROOT / "public"))
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler) as server:
        print(f"PantryGo: http://127.0.0.1:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
