"""
Merry Shipmas Fetch.ai uAgents / Agentverse Starter.

Features:
- Immediate ChatAcknowledgement on every inbound ChatMessage
- Non-blocking Merry Shipmas telemetry via fetch_users_ping.track_shipmas_user(sender)
  (only on non-empty user text messages, never on empty session control frames)
- Hard 15-second SLA guard (asyncio.wait_for) with clean structured fallback
- Bounded in-memory multi-turn conversation history per sender
- Structured ASI:One response helper showing live model + latency proof
"""

from __future__ import annotations

import argparse
import asyncio
import inspect
import logging
import os
from pathlib import Path
import time
from collections import OrderedDict
from datetime import datetime, timezone
from typing import Awaitable, Callable, Sequence
from urllib.parse import quote, urlsplit
from uuid import uuid4

try:
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent / ".env")
except ImportError:
    pass

from fetch_users_ping import track_shipmas_user
from meal_tools import detect_message_lang, find_meal

logging.basicConfig(level=logging.INFO, format="[%(levelname)s] %(name)s: %(message)s")
LOGGER = logging.getLogger("shipmas.fetch_agent")

_PLACEHOLDER_SEEDS = {
    "",
    "replace-with-a-unique-random-seed-phrase",
    "replace-with-a-random-seed-phrase",
    "shipmas-dev-seed-change-me",
}

_MAX_HISTORY_TURNS = 4
_RECIPE_PAGE = "https://pantry-go-ochre.vercel.app/app.html"
_MAX_HISTORY_SENDERS = 256
_HISTORY_TTL_SECONDS = 1800.0
_CONVERSATION_HISTORY: OrderedDict[str, tuple[float, list[dict[str, str]]]] = OrderedDict()


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        parsed = float(raw)
        return parsed if parsed > 0 else default
    except ValueError:
        return default


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
        return parsed if parsed > 0 else default
    except ValueError:
        return default


def is_placeholder_seed(seed: str) -> bool:
    cleaned = (seed or "").strip()
    return cleaned in _PLACEHOLDER_SEEDS or cleaned.startswith("replace-with-")


def agent_display_name() -> str:
    name = os.getenv("AGENT_NAME", "").strip()
    return "Pantry" if name.lower() in {"", "pantrygo", "pantry"} else name


def _get_history(sender: str) -> list[dict[str, str]]:
    now = time.monotonic()
    entry = _CONVERSATION_HISTORY.get(sender)
    if not entry:
        return []
    ts, turns = entry
    if now - ts > _HISTORY_TTL_SECONDS:
        _CONVERSATION_HISTORY.pop(sender, None)
        return []
    _CONVERSATION_HISTORY.move_to_end(sender)
    return list(turns)


def _append_history(sender: str, user_text: str, reply_text: str) -> None:
    if not sender:
        return
    now = time.monotonic()
    turns = _get_history(sender)
    turns.append({"role": "user", "content": user_text[:600]})
    turns.append({"role": "assistant", "content": reply_text[:600]})
    turns = turns[-(2 * _MAX_HISTORY_TURNS) :]
    _CONVERSATION_HISTORY[sender] = (now, turns)
    _CONVERSATION_HISTORY.move_to_end(sender)
    while len(_CONVERSATION_HISTORY) > _MAX_HISTORY_SENDERS:
        _CONVERSATION_HISTORY.popitem(last=False)


def reset_history() -> None:
    _CONVERSATION_HISTORY.clear()


def extract_user_text(content_items: Sequence[object]) -> str:
    """Extract non-empty text parts while ignoring session control frames."""
    text_parts: list[str] = []
    for item in content_items:
        item_type = getattr(item, "type", "")
        text = getattr(item, "text", None)
        if item_type == "text" and isinstance(text, str) and text.strip():
            text_parts.append(text.strip())
    return "\n".join(text_parts).strip()


_ACTION_COPY = {
    "en": {
        "heading": "**Next steps:**",
        "confirm": "Confirm quantities and review the full recipe.",
        "timeout_title": "request timed out",
        "timeout_summary": "The upstream tool exceeded the agent's reply deadline, so I returned early instead of hanging.",
        "timeout_actions": (
            "Retry with a narrower request or fewer items.",
            "Send 'status' to verify the agent is healthy.",
        ),
        "error_title": "source unavailable",
        "error_summary": "Could not complete that request right now ({err}).",
        "error_actions": ("Try again in a few seconds with a concrete input.",),
    },
    "es": {
        "heading": "**Siguientes pasos:**",
        "confirm": "Confirma las cantidades y revisa la receta completa.",
        "timeout_title": "consulta interrumpida",
        "timeout_summary": "La fuente de recetas tardó demasiado en responder.",
        "timeout_actions": (
            "Intenta de nuevo con una lista más corta de ingredientes.",
        ),
        "error_title": "fuente no disponible",
        "error_summary": "No se pudo completar esa consulta ahora mismo ({err}).",
        "error_actions": ("Intenta de nuevo en unos segundos con ingredientes concretos.",),
    },
    "pt": {
        "heading": "**Próximos passos:**",
        "confirm": "Confirme as quantidades e revise a receita completa.",
        "timeout_title": "consulta interrompida",
        "timeout_summary": "A fonte de receitas demorou muito para responder.",
        "timeout_actions": ("Tente novamente com menos ingredientes.",),
        "error_title": "fonte indisponível",
        "error_summary": "Não foi possível concluir a consulta agora ({err}).",
        "error_actions": ("Tente novamente em alguns segundos.",),
    },
    "fr": {
        "heading": "**Étapes suivantes :**",
        "confirm": "Vérifiez les quantités et consultez la recette complète.",
        "timeout_title": "requête interrompue",
        "timeout_summary": "La source de recettes a mis trop de temps à répondre.",
        "timeout_actions": ("Réessayez avec moins d'ingrédients.",),
        "error_title": "source indisponible",
        "error_summary": "Impossible de terminer cette requête pour le moment ({err}).",
        "error_actions": ("Réessayez dans quelques secondes.",),
    },
}


def format_structured_reply(
    *,
    title: str,
    summary: str,
    actions: Sequence[str] = (),
    actions_heading: str = "**Next steps:**",
) -> str:
    """Build a crisp structured reply readable in ASI:One chat cards."""
    lines = [
        f"### {title}",
        "",
        summary.strip(),
    ]
    if actions:
        lines.append("")
        lines.append(actions_heading)
        for idx, action in enumerate(actions, start=1):
            lines.append(f"{idx}. {action}")
    return "\n".join(lines)


async def run_specialist_task(
    user_text: str,
    *,
    history: list[dict[str, str]] | None = None,
    lang: str | None = None,
) -> dict:
    """
    Replace or extend this function with your real tool call, external API call,
    or stateful workflow. Keep total runtime well under 15 seconds.
    """
    resolved_lang = lang or detect_message_lang(user_text, default="en")
    return await find_meal(
        user_text,
        history=history,
        lang=resolved_lang,
        relaxed=True,
        recipe_page=_RECIPE_PAGE,
    )


async def handle_user_query(
    user_text: str,
    *,
    sender: str = "local-tester",
    sla_seconds: float | None = None,
    worker: Callable[[str], Awaitable[dict]] | None = None,
    track_usage: bool = True,
) -> str:
    """Core async query handler enforcing the <15s SLA guard and telemetry ping."""
    clean_text = (user_text or "").strip()
    if not clean_text:
        return ""

    if track_usage:
        track_shipmas_user(sender)

    deadline = _float_env("AGENT_SLA_SECONDS", 15.0) if sla_seconds is None else sla_seconds
    started = time.perf_counter()
    history = _get_history(sender)
    name = agent_display_name()
    lang = detect_message_lang(clean_text, default="en")
    copy = _ACTION_COPY.get(lang, _ACTION_COPY["en"])

    try:
        if worker is not None:
            result = await asyncio.wait_for(worker(clean_text), timeout=deadline)
        else:
            result = await asyncio.wait_for(
                run_specialist_task(clean_text, history=history, lang=lang),
                timeout=deadline,
            )
        reply_summary = str(result.get("text", "")).strip()
        status = str(result.get("status", "completed"))
        _append_history(sender, clean_text, reply_summary)
        return format_structured_reply(
            title=name,
            summary=reply_summary,
            actions=(copy["confirm"],) if status == "completed" else (),
            actions_heading=copy["heading"],
        )
    except asyncio.TimeoutError:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        LOGGER.warning("SLA timeout after %d ms (deadline=%.1fs)", elapsed_ms, deadline)
        return format_structured_reply(
            title=f"{name} · {copy['timeout_title']}",
            summary=copy["timeout_summary"],
            actions=copy["timeout_actions"],
            actions_heading=copy["heading"],
        )
    except Exception as exc:
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        LOGGER.error("Specialist task failed after %d ms: %s: %s", elapsed_ms, type(exc).__name__, exc)
        return format_structured_reply(
            title=f"{name} · {copy['error_title']}",
            summary=copy["error_summary"].format(err=type(exc).__name__),
            actions=copy["error_actions"],
            actions_heading=copy["heading"],
        )


def normalize_agent_endpoint(raw: str, default_suffix: str = "/submit") -> str:
    """Validate and normalize a public HTTP(S) agent endpoint URL."""
    cleaned = (raw or "").strip().rstrip("/")
    if not cleaned:
        return ""
    parsed = urlsplit(cleaned)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("AGENT_ENDPOINT must be a valid http:// or https:// URL.")
    if default_suffix and not cleaned.endswith(default_suffix):
        return f"{cleaned}{default_suffix}"
    return cleaned


def build_inspector_url(address: str, port: int, host: str = "127.0.0.1") -> str:
    """Build the Agentverse Agent Inspector URL for Mailbox / endpoint verification."""
    local_uri = f"http://{host}:{port}"
    return f"https://agentverse.ai/inspect/?uri={quote(local_uri, safe='')}&address={quote(address, safe='')}"


def build_agent_kwargs() -> dict:
    """Build uAgents Agent(...) constructor arguments from environment variables."""
    seed = (os.getenv("AGENT_SEED") or os.getenv("AGENT_SEED_PHRASE") or "").strip()
    if is_placeholder_seed(seed) and os.getenv("ALLOW_DEV_SEED", "").lower() != "true":
        raise ValueError(
            "Set a unique AGENT_SEED in .env so your agent does not collide on Agentverse. "
            'Generate one with: python3 -c "import secrets; print(secrets.token_hex(24))"'
        )

    port = _int_env("AGENT_PORT", _int_env("PORT", 8001))
    raw_endpoint = os.getenv("AGENT_ENDPOINT", "").strip()
    kwargs: dict = {
        "name": agent_display_name(),
        "seed": seed or "shipmas-dev-seed-change-me",
        "port": port,
    }
    if raw_endpoint:
        kwargs["endpoint"] = [normalize_agent_endpoint(raw_endpoint)]
        kwargs["mailbox"] = False
    else:
        kwargs["mailbox"] = os.getenv("AGENT_MAILBOX", "true").lower() == "true"

    if os.getenv("AGENT_PUBLISH_DETAILS", "true").lower() == "true":
        kwargs["publish_agent_details"] = True

    readme_file = Path(__file__).resolve().parent / "README.md"
    if readme_file.is_file():
        kwargs["readme_path"] = str(readme_file)

    return kwargs


def create_uagent():
    """Construct the uAgents Agent + Chat Protocol instance."""
    from uagents import Agent, Context, Model, Protocol
    from uagents_core.contrib.protocols.chat import (
        ChatAcknowledgement,
        ChatMessage,
        EndSessionContent,
        StartSessionContent,
        TextContent,
        chat_protocol_spec,
    )

    raw_kwargs = build_agent_kwargs()
    supported_params = inspect.signature(Agent.__init__).parameters
    agent_kwargs = {k: v for k, v in raw_kwargs.items() if k in supported_params}
    agent = Agent(**agent_kwargs)

    class AgentHealthResponse(Model):
        status: str
        name: str
        address: str
        transport: str
        mailbox: bool
        endpoint: str
        inspector_url: str
        telemetry_ready: bool

    @agent.on_rest_get("/health", AgentHealthResponse)
    async def healthcheck(_ctx: Context) -> AgentHealthResponse:
        endpoint_list = raw_kwargs.get("endpoint") or []
        endpoint_url = str(endpoint_list[0]) if endpoint_list else ""
        project_id = (os.getenv("MS_PROJECT_ID") or "pantrygo-143110").strip()
        ingest_key = os.getenv("MS_INGEST_KEY", "").strip()
        return AgentHealthResponse(
            status="ok",
            name=str(agent.name),
            address=str(agent.address),
            transport="endpoint" if endpoint_url else "mailbox",
            mailbox=bool(raw_kwargs.get("mailbox", False)),
            endpoint=endpoint_url,
            inspector_url=build_inspector_url(str(agent.address), int(raw_kwargs["port"])),
            telemetry_ready=bool(project_id and ingest_key),
        )

    chat_proto = Protocol(spec=chat_protocol_spec)

    @chat_proto.on_message(ChatMessage)
    async def on_chat_message(ctx: Context, sender: str, msg: ChatMessage):
        # 1. Immediate acknowledgement so ASI:One knows the agent is alive
        await ctx.send(
            sender,
            ChatAcknowledgement(
                timestamp=datetime.now(timezone.utc),
                acknowledged_msg_id=msg.msg_id,
            ),
        )

        # 2. Inspect session lifecycle frames and extract user text
        for item in msg.content:
            if isinstance(item, StartSessionContent):
                ctx.logger.info("Chat session started (msg_id=%s)", msg.msg_id)
            elif isinstance(item, EndSessionContent):
                ctx.logger.info("Chat session ended (msg_id=%s)", msg.msg_id)

        user_text = extract_user_text(msg.content)
        if not user_text:
            return

        # 3. Non-blocking Merry Shipmas usage ping (only for real user text messages)
        track_shipmas_user(sender)
        ctx.logger.info("Handling inbound text (%d chars)", len(user_text))

        # 4. Run specialist workflow under the hard <15s SLA guard
        reply_text = await handle_user_query(
            user_text,
            sender=sender,
            track_usage=False,  # Already tracked in step 3
        )

        await ctx.send(
            sender,
            ChatMessage(
                timestamp=datetime.now(timezone.utc),
                msg_id=uuid4(),
                content=[TextContent(type="text", text=reply_text)],
            ),
        )

    @chat_proto.on_message(ChatAcknowledgement)
    async def on_ack(ctx: Context, sender: str, msg: ChatAcknowledgement):
        ctx.logger.debug("Ack for %s", msg.acknowledged_msg_id)

    agent.include(chat_proto, publish_manifest=True)
    return agent


def main() -> None:
    parser = argparse.ArgumentParser(description="Merry Shipmas Fetch.ai uAgent starter")
    parser.add_argument(
        "--local-test",
        type=str,
        default=None,
        help="Run a single query locally and print the structured reply without starting uAgents.",
    )
    args = parser.parse_args()

    if args.local_test is not None:
        output = asyncio.run(handle_user_query(args.local_test, track_usage=False))
        print(output)
        return

    agent = create_uagent()
    port = _int_env("AGENT_PORT", _int_env("PORT", 8001))
    raw_endpoint = os.getenv("AGENT_ENDPOINT", "").strip()
    transport = f"endpoint ({normalize_agent_endpoint(raw_endpoint)})" if raw_endpoint else "mailbox"
    inspector_url = build_inspector_url(str(agent.address), port)
    print(f"Starting Fetch.ai agent: {agent.name}")
    print(f"Agentverse address:    {agent.address}")
    print(f"Transport mode:        {transport}")
    print(f"Local health endpoint: http://127.0.0.1:{port}/health")
    print(f"Agent Inspector URL:   {inspector_url}")
    print(f"Agentverse profile:    https://agentverse.ai/agents/details/{agent.address}/profile")
    agent.run()


if __name__ == "__main__":
    main()
