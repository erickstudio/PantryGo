"""Register PantryGo's external HTTP Chat Protocol endpoint (/api/agent) on Agentverse."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:
    pass

from agent import is_placeholder_seed, normalize_agent_endpoint

DESCRIPTION = (
    "PantryGo matches ingredients you already have at home against real recipes, "
    "clearly showing matched and missing ingredients in ES, EN, PT, and FR."
)


DEFAULT_VERCEL_ENDPOINT = "https://pantry-go-ochre.vercel.app/api/agent"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--endpoint",
        default=(os.getenv("AGENT_ENDPOINT") or DEFAULT_VERCEL_ENDPOINT).strip(),
        help="Public HTTPS URL to your Vercel /api/agent endpoint (e.g. https://pantry-go-ochre.vercel.app/api/agent).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate environment and print registration parameters without contacting Agentverse.",
    )
    args = parser.parse_args()

    raw_name = os.getenv("AGENT_NAME", "PantryGo").strip() or "PantryGo"
    name = "PantryGo" if raw_name.lower() == "pantrygo" else raw_name
    seed = (os.getenv("AGENT_SEED") or os.getenv("AGENT_SEED_PHRASE") or "").strip()
    api_key = (os.getenv("AGENTVERSE_KEY") or os.getenv("AGENTVERSE_API_KEY") or "").strip()
    raw_endpoint = (args.endpoint or "").strip()
    readme_file = Path(__file__).resolve().parent / "README.md"
    readme_text = readme_file.read_text(encoding="utf-8") if readme_file.is_file() else DESCRIPTION

    missing: list[str] = []
    if is_placeholder_seed(seed):
        missing.append("AGENT_SEED / AGENT_SEED_PHRASE")
    if not api_key:
        missing.append("AGENTVERSE_KEY / AGENTVERSE_API_KEY")
    if not raw_endpoint:
        missing.append("AGENT_ENDPOINT (or --endpoint https://pantry-go-ochre.vercel.app/api/agent)")

    endpoint_url = ""
    if raw_endpoint:
        try:
            endpoint_url = normalize_agent_endpoint(raw_endpoint, default_suffix="")
        except ValueError as exc:
            print(f"Invalid endpoint: {exc}")
            return 1

    print("=== Agentverse External Endpoint Registration ===")
    print(f"Agent name:   {name}")
    print(f"Endpoint URL: {endpoint_url or '(not set)'}")
    print(f"README path:  {readme_file if readme_file.is_file() else '(inline fallback)'}")
    print(f"Credentials:  {'OK' if not missing else 'MISSING: ' + ', '.join(missing)}")

    if args.dry_run:
        return 0
    if missing:
        print("\nSet the missing variables in fetch-agent/.env or pass --endpoint, then re-run.")
        return 1

    from uagents_core.utils.registration import (
        RegistrationRequestCredentials,
        register_chat_agent,
    )

    credentials = RegistrationRequestCredentials(
        agentverse_api_key=api_key,
        agent_seed_phrase=seed,
    )
    ok = register_chat_agent(
        name=name,
        endpoint=endpoint_url,
        active=True,
        credentials=credentials,
        description=DESCRIPTION,
        readme=readme_text,
    )
    print(f"Registered on Agentverse: {bool(ok)}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
