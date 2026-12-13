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
from urllib.parse import urlsplit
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


def _is_placeholder_seed_fallback(seed: str) -> bool:
    cleaned = (seed or "").strip()
    return cleaned in {
        "",
        "replace-with-a-unique-random-seed-phrase",
        "replace-with-a-random-seed-phrase",
        "shipmas-dev-seed-change-me",
    } or cleaned.startswith("replace-with-")


_AGENT_LOAD_ERROR = ""
try:
    _fetch_agent = _load_fetch_agent_module()
    extract_user_text = _fetch_agent.extract_user_text
    handle_user_query = _fetch_agent.handle_user_query
    is_placeholder_seed = _fetch_agent.is_placeholder_seed
    from fetch_users_ping import _post_ping  # noqa: E402
    from rate_limiter import check_inbound_limit, hash_identifier  # noqa: E402
except Exception as exc:  # pragma: no cover - surfaced safely via GET /api/agent
    extract_user_text = None
    handle_user_query = None
    is_placeholder_seed = _is_placeholder_seed_fallback
    _post_ping = None
    check_inbound_limit = None
    hash_identifier = None
    _AGENT_LOAD_ERROR = f"{type(exc).__name__}: {exc}"[:200]

try:
    import uagents_core.logger as _uagents_logger

    _orig_get_logger = _uagents_logger.get_logger

    def _stdout_only_get_logger(logger_name=None, level=20, log_file=None):
        return _orig_get_logger(logger_name=logger_name, level=level, log_file=None)

    _uagents_logger.get_logger = _stdout_only_get_logger

    from uagents_core.contrib.protocols.chat import (
        ChatAcknowledgement,
        ChatMessage,
        TextContent,
    )
    from uagents_core.envelope import Envelope
    from uagents_core.identity import Identity
    from uagents_core.utils.messages import parse_envelope, send_message_to_agent
    from uagents_core.utils.registration import (
        RegistrationRequestCredentials,
        register_chat_agent,
    )

    _UAGENTS_CORE_IMPORT_ERROR = ""
except Exception as exc:  # pragma: no cover - surfaced safely via GET /api/agent
    ChatAcknowledgement = None
    ChatMessage = None
    TextContent = None
    Envelope = None
    Identity = None
    parse_envelope = None
    send_message_to_agent = None
    RegistrationRequestCredentials = None
    register_chat_agent = None
    _UAGENTS_CORE_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"[:200]

_DEFAULT_AGENT_ENDPOINT = "https://pantry-go-ochre.vercel.app/api/agent"
_DESCRIPTION = (
    "PantryGo matches ingredients you already have at home against real recipes, "
    "clearly showing matched and missing ingredients in ES, EN, PT, and FR."
)
_AGENTVERSE_REGISTERED = False


def _find_env_ci(*names: str) -> str:
    """Look up environment variables by exact name first, then case-insensitively."""
    for name in names:
        val = os.getenv(name, "").strip()
        if val:
            return val
    wanted = {name.upper() for name in names}
    for key, val in os.environ.items():
        if key.strip().upper() in wanted and str(val).strip():
            return str(val).strip()
    return ""


def _resolve_agent_name() -> str:
    return "Pantry" if _AGENT_LOAD_ERROR else _fetch_agent.agent_display_name()


def _resolve_identity():
    if Identity is None:
        return None
    seed = _find_env_ci("AGENT_SEED", "AGENT_SEED_PHRASE")
    if is_placeholder_seed(seed):
        return None
    return Identity.from_seed(seed, 0)


def register_agent_on_agentverse(*, force: bool = False, register_fn=None) -> dict:
    """Idempotently register this external /api/agent Chat Protocol endpoint on Agentverse."""
    global _AGENTVERSE_REGISTERED
    seed = _find_env_ci("AGENT_SEED", "AGENT_SEED_PHRASE")
    api_key = _find_env_ci("AGENTVERSE_KEY", "AGENTVERSE_API_KEY")
    endpoint_url = (os.getenv("AGENT_ENDPOINT") or _DEFAULT_AGENT_ENDPOINT).strip().rstrip("/")

    if is_placeholder_seed(seed) or not api_key:
        return {"registered": False, "attempted": False, "endpoint": endpoint_url, "error": ""}
    if register_fn is None and (register_chat_agent is None or RegistrationRequestCredentials is None):
        return {"registered": False, "attempted": False, "endpoint": endpoint_url, "error": ""}
    if _AGENTVERSE_REGISTERED and not force:
        return {"registered": True, "attempted": False, "endpoint": endpoint_url, "error": ""}

    readme_file = _FETCH_AGENT_DIR / "README.md"
    readme_text = readme_file.read_text(encoding="utf-8") if readme_file.is_file() else _DESCRIPTION
    fn = register_fn or register_chat_agent
    try:
        credentials = RegistrationRequestCredentials(
            agentverse_api_key=api_key,
            agent_seed_phrase=seed,
        )
        ok = fn(
            name=_resolve_agent_name(),
            endpoint=endpoint_url,
            active=True,
            credentials=credentials,
            description=_DESCRIPTION,
            readme=readme_text,
        )
        _AGENTVERSE_REGISTERED = bool(ok)
        return {
            "registered": _AGENTVERSE_REGISTERED,
            "attempted": True,
            "endpoint": endpoint_url,
            "error": "" if _AGENTVERSE_REGISTERED else "Registration returned False.",
        }
    except Exception as exc:  # pragma: no cover - external network errors sanitized
        return {
            "registered": False,
            "attempted": True,
            "endpoint": endpoint_url,
            "error": f"{type(exc).__name__}: {exc}"[:200],
        }


def get_agent_status(*, attempt_register: bool = False, force_register: bool = False) -> dict:
    """Return non-secret readiness and address details for GET /api/agent."""
    identity = None
    identity_error = ""
    try:
        identity = _resolve_identity()
    except Exception as exc:  # pragma: no cover
        identity_error = f"{type(exc).__name__}: {exc}"[:200]

    project_id = (os.getenv("MS_PROJECT_ID") or "pantrygo-143110").strip()
    ingest_key = os.getenv("MS_INGEST_KEY", "").strip()
    agentverse_key = _find_env_ci("AGENTVERSE_KEY", "AGENTVERSE_API_KEY")
    endpoint_url = (os.getenv("AGENT_ENDPOINT") or _DEFAULT_AGENT_ENDPOINT).strip().rstrip("/")
    endpoint_ready = (
        identity is not None
        and not _AGENT_LOAD_ERROR
        and not _UAGENTS_CORE_IMPORT_ERROR
        and not identity_error
    )
    payload = {
        "status": "ok" if identity is not None else "unconfigured",
        "name": _resolve_agent_name(),
        "address": identity.address if identity is not None else "",
        "protocol": "AgentChatProtocol",
        "python": sys.version.split()[0],
        "endpoint": endpoint_url,
        "endpoint_ready": endpoint_ready,
        "telemetry_ready": bool(project_id and ingest_key),
        "agentverse_key_configured": bool(agentverse_key),
        "agentverse_registered": bool(_AGENTVERSE_REGISTERED),
    }
    if _AGENT_LOAD_ERROR:
        payload["status"] = "error"
        payload["endpoint_ready"] = False
        payload["error_stage"] = "fetch_agent_load"
        payload["error_detail"] = _AGENT_LOAD_ERROR
    elif _UAGENTS_CORE_IMPORT_ERROR:
        payload["status"] = "dependency_missing"
        payload["endpoint_ready"] = False
        payload["error_stage"] = "uagents_core_import"
        payload["error_detail"] = _UAGENTS_CORE_IMPORT_ERROR
    elif identity_error:
        payload["status"] = "error"
        payload["endpoint_ready"] = False
        payload["error_stage"] = "identity_derive"
        payload["error_detail"] = identity_error
    elif (attempt_register or force_register) and endpoint_ready and agentverse_key:
        reg = register_agent_on_agentverse(force=force_register)
        payload["agentverse_registered"] = bool(reg.get("registered"))
        if reg.get("error"):
            payload["registration_error"] = reg["error"]
    return payload


async def _process_agent_envelope_async(
    raw_body: bytes,
    *,
    send_fn=None,
    track_fn=None,
    query_fn=None,
) -> tuple[int, dict]:
    if _AGENT_LOAD_ERROR or extract_user_text is None or handle_user_query is None:
        return 503, {"status": "error", "error": "fetch-agent loader failed."}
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

    if check_inbound_limit is not None and hash_identifier is not None:
        sender_hash = hash_identifier(env.sender, "agent")
        inbound = check_inbound_limit("agent", sender_hash)
        if not inbound["allowed"]:
            return 429, {
                "status": "rate_limited",
                "error": "Agent identity rate limit exceeded.",
                "retry_after": int(max(1, inbound["retry_after"])),
            }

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

    def respond(self, code: int, payload: dict, extra_headers=None):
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
        try:
            self.respond(200, get_agent_status(attempt_register=False, force_register=False))
        except Exception as exc:  # pragma: no cover
            self.respond(500, {"status": "error", "error_type": type(exc).__name__})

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
        extra_headers = None
        if status_code == 429 and isinstance(payload, dict) and payload.get("retry_after"):
            extra_headers = {"Retry-After": str(payload["retry_after"])}
        self.respond(status_code, payload, extra_headers=extra_headers)
