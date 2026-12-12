"""Agentverse external Chat Protocol webhook endpoint (/api/agent)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import importlib.util
import json
import os
import sys
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from uuid import uuid4

_FETCH_AGENT_DIR = Path(__file__).resolve().parents[1] / "fetch-agent"
if str(_FETCH_AGENT_DIR) not in sys.path:
    sys.path.insert(0, str(_FETCH_AGENT_DIR))


def _load_fetch_agent_module():
    mod_name = "_pantrygo_fetch_agent"
    existing = sys.modules.get(mod_name)
    if existing is not None:
        return existing
    spec = importlib.util.spec_from_file_location(mod_name, _FETCH_AGENT_DIR / "agent.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = mod
    spec.loader.exec_module(mod)
    return mod


_fetch_agent = _load_fetch_agent_module()
extract_user_text = _fetch_agent.extract_user_text
handle_user_query = _fetch_agent.handle_user_query
is_placeholder_seed = _fetch_agent.is_placeholder_seed
from fetch_users_ping import _post_ping  # noqa: E402

try:
    from uagents_core.contrib.protocols.chat import (
        ChatAcknowledgement,
        ChatMessage,
        TextContent,
    )
    from uagents_core.envelope import Envelope
    from uagents_core.identity import Identity
    from uagents_core.utils.messages import parse_envelope, send_message_to_agent

    _UAGENTS_CORE_IMPORT_ERROR = ""
except ImportError as exc:  # pragma: no cover - surfaced clearly via /api/agent health
    ChatAcknowledgement = None
    ChatMessage = None
    TextContent = None
    Envelope = None
    Identity = None
    parse_envelope = None
    send_message_to_agent = None
    _UAGENTS_CORE_IMPORT_ERROR = str(exc)


def _resolve_identity():
    if Identity is None:
        return None
    seed = (os.getenv("AGENT_SEED") or os.getenv("AGENT_SEED_PHRASE") or "").strip()
    if is_placeholder_seed(seed):
        return None
    return Identity.from_seed(seed, 0)


def get_agent_status() -> dict:
    """Return non-secret readiness and address details for GET /api/agent."""
    identity = _resolve_identity()
    project_id = (os.getenv("MS_PROJECT_ID") or "pantrygo-143110").strip()
    ingest_key = os.getenv("MS_INGEST_KEY", "").strip()
    payload = {
        "status": "ok" if identity is not None else "unconfigured",
        "name": os.getenv("AGENT_NAME", "pantrygo"),
        "address": identity.address if identity is not None else "",
        "protocol": "AgentChatProtocol",
        "endpoint_ready": identity is not None and not _UAGENTS_CORE_IMPORT_ERROR,
        "telemetry_ready": bool(project_id and ingest_key),
    }
    if _UAGENTS_CORE_IMPORT_ERROR:
        payload["status"] = "dependency_missing"
    return payload


async def _process_agent_envelope_async(
    raw_body: bytes,
    *,
    send_fn=None,
    track_fn=None,
    query_fn=None,
) -> tuple[int, dict]:
    if _UAGENTS_CORE_IMPORT_ERROR or Envelope is None or parse_envelope is None:
        return 503, {"status": "dependency_missing", "error": "uagents-core is not installed."}

    identity = _resolve_identity()
    if identity is None:
        return 503, {"status": "unconfigured", "error": "AGENT_SEED is not configured."}

    try:
        raw_text = raw_body.decode("utf-8")
        env = Envelope.model_validate_json(raw_text)
    except Exception:
        return 400, {"error": "Invalid agent envelope."}

    try:
        if not bool(env.verify()):
            return 400, {"error": "Invalid envelope signature."}
    except Exception:
        return 400, {"error": "Invalid envelope signature."}

    parsed = parse_envelope(env, {ChatAcknowledgement, ChatMessage})
    if isinstance(parsed, ChatAcknowledgement):
        return 200, {"status": "ack_received"}
    if not isinstance(parsed, ChatMessage):
        return 400, {"error": "Unsupported message payload."}

    sender_fn = send_fn or send_message_to_agent
    session_id = getattr(env, "session", None)
    ack = ChatAcknowledgement(
        timestamp=datetime.now(timezone.utc),
        acknowledged_msg_id=parsed.msg_id,
    )
    sender_fn(
        destination=env.sender,
        msg=ack,
        sender=identity,
        session_id=session_id,
    )

    user_text = extract_user_text(parsed.content)
    if not user_text:
        return 200, {"status": "lifecycle_handled"}

    run_query = query_fn or handle_user_query

    async def _run_track():
        try:
            if track_fn is not None:
                track_fn(env.sender)
            else:
                await asyncio.to_thread(_post_ping, env.sender)
        except Exception:
            pass

    try:
        reply_text, _ = await asyncio.gather(
            asyncio.wait_for(
                run_query(user_text, sender=env.sender, track_usage=False, sla_seconds=12.0),
                timeout=14.0,
            ),
            _run_track(),
        )
    except (TimeoutError, asyncio.TimeoutError, RuntimeError):
        return 503, {"status": "provider_unavailable", "error": "Could not complete agent turn."}

    reply_msg = ChatMessage(
        timestamp=datetime.now(timezone.utc),
        msg_id=uuid4(),
        content=[TextContent(type="text", text=str(reply_text or "").strip())],
    )
    sender_fn(
        destination=env.sender,
        msg=reply_msg,
        sender=identity,
        session_id=session_id,
    )
    return 200, {"status": "replied", "address": identity.address}


def process_agent_envelope(
    raw_body: bytes,
    *,
    send_fn=None,
    track_fn=None,
    query_fn=None,
) -> tuple[int, dict]:
    """Synchronously validate, acknowledge, answer, and dispatch an Agentverse chat envelope."""
    return asyncio.run(
        _process_agent_envelope_async(
            raw_body,
            send_fn=send_fn,
            track_fn=track_fn,
            query_fn=query_fn,
        )
    )


class handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def respond(self, code: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.respond(200, get_agent_status())

    def do_POST(self):
        if self.headers.get("Content-Type", "").split(";")[0].lower() != "application/json":
            self.respond(415, {"error": "application/json is required."})
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 65536:
                raise ValueError("Invalid size")
            raw_body = self.rfile.read(size)
        except (ValueError, OSError):
            self.respond(400, {"error": "Invalid request body."})
            return

        status_code, payload = process_agent_envelope(raw_body)
        self.respond(status_code, payload)
