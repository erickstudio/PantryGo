"""
Agentverse registration helper.
Prints your agent1q... address, canonical Agentverse profile URL, optional @handle link,
and readiness checks.
"""

from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import quote

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:
    pass

from agent import (
    _int_env,
    build_inspector_url,
    is_placeholder_seed,
    normalize_agent_endpoint,
)
from llm_client import resolve_llm_config


def get_agent_address() -> str:
    seed = (os.getenv("AGENT_SEED") or os.getenv("AGENT_SEED_PHRASE") or "").strip()
    if is_placeholder_seed(seed):
        return "(set a unique AGENT_SEED in .env first)"
    name = os.getenv("AGENT_NAME", "pantrygo")
    try:
        from uagents import Agent

        agent = Agent(name=name, seed=seed)
        return str(agent.address)
    except ImportError:
        return "(install requirements.txt to derive your live agent1q... address)"


def main() -> None:
    seed = (os.getenv("AGENT_SEED") or os.getenv("AGENT_SEED_PHRASE") or "").strip()
    handle = os.getenv("NEXT_PUBLIC_FETCH_HANDLE", "").strip().lstrip("@")
    port = _int_env("AGENT_PORT", _int_env("PORT", 8001))
    raw_endpoint = os.getenv("AGENT_ENDPOINT", "").strip()
    address = get_agent_address()
    project_id = (os.getenv("MS_PROJECT_ID") or "pantrygo-143110").strip()
    ingest_key = os.getenv("MS_INGEST_KEY", "").strip()
    llm_cfg = resolve_llm_config()
    has_live_address = address.startswith("agent1")
    profile_url = (
        f"https://agentverse.ai/agents/details/{address}/profile"
        if has_live_address
        else "(derived once AGENT_SEED is set and requirements.txt is installed)"
    )
    inspector_url = (
        build_inspector_url(address, port)
        if has_live_address
        else "(derived once AGENT_SEED is set)"
    )
    transport = (
        f"endpoint ({normalize_agent_endpoint(raw_endpoint, default_suffix='')})"
        if raw_endpoint
        else f"mailbox (port {port})"
    )

    print("=== Fetch.ai Registration Card ===")
    print(f"Agent name:          {os.getenv('AGENT_NAME', 'pantrygo')}")
    print(f"Agentverse address:  {address}")
    print(f"Transport mode:      {transport}")
    print(f"Agent Inspector URL: {inspector_url}")
    print(f"Public profile URL:  {profile_url}")
    if handle and handle != "your-agent-handle":
        print(f"ASI:One handle:      @{handle} (claim on Agentverse first)")
        print(f"Direct ASI:One URL:  https://asi1.ai/ai/{quote(handle, safe='')}")
    print(f"LLM backend:         {llm_cfg.get('provider', 'local-stub')}")
    print("Recipe provider:     TheMealDB (no LLM key required)")
    print(
        f"Shipmas telemetry:   {'READY' if (project_id and ingest_key) else 'MISSING MS_PROJECT_ID / MS_INGEST_KEY'}"
    )
    print("")
    if is_placeholder_seed(seed):
        print("ACTION REQUIRED: generate a unique AGENT_SEED before running agent.py:")
        print('  python3 -c "import secrets; print(secrets.token_hex(24))"')
        print("")
    print("Option 1 — Native uAgent Mailbox + Inspector (local or persistent host):")
    print("  1. Run `python fetch-agent/agent.py` and open the Agent Inspector URL printed above.")
    print("  2. Click Connect -> Mailbox in Agentverse Inspector, then test from https://asi1.ai.")
    print("Option 2 — Vercel External Chat Protocol Endpoint (/api/agent):")
    print("  1. Set AGENT_SEED and MS_INGEST_KEY in Vercel, deploy `/api/agent`.")
    print("  2. Run `python fetch-agent/register_agentverse.py --endpoint https://<domain>.vercel.app/api/agent`.")


if __name__ == "__main__":
    main()
