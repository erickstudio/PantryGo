"""
ASI:One / Nebius Token Factory / OpenAI-compatible client for the Fetch.ai & web agent.
Prioritizes ASI:One when ASI_ONE_API_KEY is set, then Nebius Token Factory,
then OpenAI. Never hardcodes secrets and enforces a hard HTTP timeout.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from typing import Any

from rate_limiter import gemini_enabled, set_gemini_cooldown

DEFAULT_GEMINI_MODEL = "gemini-3.1-flash-lite"
DEFAULT_GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_MAX_OUTPUT_TOKENS = 384
GEMINI_MAX_TIMEOUT_SECONDS = 8.0

DEFAULT_ASI_ONE_BASE_URL = "https://api.asi1.ai/v1"
DEFAULT_ASI_ONE_MODEL = "asi1-mini"
DEFAULT_NEBIUS_BASE_URL = "https://api.tokenfactory.nebius.com/v1"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_OPENAI_MODEL = "gpt-4o-mini"
DEFAULT_SYSTEM_PROMPT = (
    "You are a fast, specialized Agentverse agent on ASI:One. "
    "Complete the user's request with concrete steps or structured output in under 120 words."
)

_PLACEHOLDERS = {
    "your-gemini-api-key",
    "your-asi-one-api-key",
    "your-nebius-api-key",
    "your-active-nebius-model-id",
    "your-openai-api-key",
}


class GeminiRateLimitError(RuntimeError):
    """Raised when Google AI returns HTTP 429; triggers shared cooldown."""

    def __init__(self, retry_after: int = 60, *, daily_exhausted: bool = False) -> None:
        self.retry_after = max(60, int(retry_after or 60))
        self.daily_exhausted = bool(daily_exhausted)
        super().__init__("Gemini quota limit reached")


def _find_env_ci(*names: str) -> str:
    for name in names:
        val = os.getenv(name, "").strip()
        if val and val not in _PLACEHOLDERS:
            return val
    wanted = {name.upper() for name in names}
    for key, val in os.environ.items():
        cleaned = str(val or "").strip()
        if key.strip().upper() in wanted and cleaned and cleaned not in _PLACEHOLDERS:
            return cleaned
    return ""


def _clean_env(name: str, default: str = "") -> str:
    val = os.getenv(name, "").strip()
    if not val or val in _PLACEHOLDERS:
        return default
    return val


def _float_env(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        parsed = float(raw)
        return parsed if parsed > 0 else default
    except ValueError:
        return default


def resolve_gemini_config() -> dict[str, Any]:
    """Resolve Google AI Studio / Gemini config from GEMINI_API_KEY or GEMINI_AI."""
    return {
        "provider": "gemini",
        "enabled": gemini_enabled(),
        "api_key": _find_env_ci("GEMINI_API_KEY", "GEMINI_AI"),
        "model_id": _clean_env("GEMINI_MODEL", DEFAULT_GEMINI_MODEL),
        "base_url": _clean_env("GEMINI_BASE_URL", DEFAULT_GEMINI_BASE_URL).rstrip("/"),
    }


def resolve_llm_config() -> dict[str, str]:
    forced = _clean_env("LLM_PROVIDER").lower()
    if forced == "gemini" or (gemini_enabled() and _find_env_ci("GEMINI_API_KEY", "GEMINI_AI")):
        gcfg = resolve_gemini_config()
        return {
            "provider": "gemini",
            "api_key": str(gcfg["api_key"]),
            "base_url": str(gcfg["base_url"]),
            "model_id": str(gcfg["model_id"]),
        }

    asi_key = _clean_env("ASI_ONE_API_KEY")
    nebius_key = _clean_env("NEBIUS_API_KEY")
    openai_key = _clean_env("OPENAI_API_KEY")

    if asi_key:
        base_url = _clean_env("ASI_ONE_BASE_URL", DEFAULT_ASI_ONE_BASE_URL).rstrip("/")
        model_id = _clean_env("ASI_ONE_MODEL", DEFAULT_ASI_ONE_MODEL)
        return {
            "provider": "asi1",
            "api_key": asi_key,
            "base_url": base_url,
            "model_id": model_id,
        }

    if nebius_key:
        base_url = _clean_env("NEBIUS_BASE_URL", DEFAULT_NEBIUS_BASE_URL).rstrip("/")
        model_id = _clean_env("NEBIUS_MODEL_ID") or _clean_env("NEBIUS_MODEL")
        return {
            "provider": "nebius-token-factory",
            "api_key": nebius_key,
            "base_url": base_url,
            "model_id": model_id,
        }

    if openai_key:
        base_url = _clean_env("OPENAI_BASE_URL", DEFAULT_OPENAI_BASE_URL).rstrip("/")
        model_id = _clean_env("OPENAI_MODEL", DEFAULT_OPENAI_MODEL)
        return {
            "provider": "openai",
            "api_key": openai_key,
            "base_url": base_url,
            "model_id": model_id,
        }

    return {
        "provider": "local-stub",
        "api_key": "",
        "base_url": DEFAULT_ASI_ONE_BASE_URL,
        "model_id": (
            _clean_env("ASI_ONE_MODEL")
            or _clean_env("NEBIUS_MODEL_ID")
            or _clean_env("NEBIUS_MODEL")
            or _clean_env("OPENAI_MODEL")
        ),
    }


def resolve_nebius_config() -> dict[str, str]:
    """Backward-compatible alias for resolve_llm_config()."""
    return resolve_llm_config()


def _is_reasoning_model(model_id: str) -> bool:
    lower = model_id.lower()
    return lower.startswith(("o1", "o3", "o4", "gpt-5"))


def complete_sync(
    user_text: str,
    *,
    system_prompt: str = DEFAULT_SYSTEM_PROMPT,
    history: list[dict[str, str]] | None = None,
    timeout_seconds: float | None = None,
) -> dict[str, Any]:
    """Run a chat completion against ASI:One, Nebius Token Factory, or OpenAI."""
    started = time.perf_counter()
    cfg = resolve_llm_config()
    timeout = timeout_seconds if timeout_seconds is not None else _float_env("LLM_TIMEOUT_SECONDS", 12.0)
    clean_prompt = (user_text or "").strip()

    if not cfg["api_key"] or not cfg["model_id"]:
        latency_ms = max(1, int((time.perf_counter() - started) * 1000))
        return {
            "text": (
                f'Stub reply for "{clean_prompt or "hello"}". '
                "Set ASI_ONE_API_KEY (or NEBIUS_API_KEY / OPENAI_API_KEY) in .env to run live inference."
            ),
            "model": cfg["model_id"] or "unconfigured (set ASI_ONE_API_KEY or OPENAI_API_KEY)",
            "provider": "local-stub",
            "latency_ms": latency_ms,
        }

    messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
    if history:
        messages.extend(history)
    messages.append({"role": "user", "content": clean_prompt or "hello"})

    body: dict[str, Any] = {
        "model": cfg["model_id"],
        "messages": messages,
    }
    if cfg["provider"] == "openai" and _is_reasoning_model(cfg["model_id"]):
        body["max_completion_tokens"] = 320
    else:
        body["temperature"] = 0.2
        body["max_tokens"] = 320

    payload = json.dumps(body).encode("utf-8")
    req = urllib.request.Request(
        f'{cfg["base_url"]}/chat/completions',
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f'Bearer {cfg["api_key"]}',
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:200]
        except Exception:
            pass
        raise RuntimeError(f"LLM HTTP {exc.code} ({cfg['provider']}): {err_body}") from exc

    latency_ms = max(1, int((time.perf_counter() - started) * 1000))
    choices = data.get("choices") or []
    content = ""
    if choices:
        content = ((choices[0].get("message") or {}).get("content") or "").strip()

    return {
        "text": content or "Done. Reply with a follow-up task if you need another step.",
        "model": data.get("model") or cfg["model_id"],
        "provider": cfg["provider"],
        "latency_ms": latency_ms,
    }


def complete_gemini_sync(
    prompt_text: str,
    *,
    system_prompt: str,
    timeout_seconds: float | None = None,
    max_output_tokens: int = GEMINI_MAX_OUTPUT_TOKENS,
) -> dict[str, Any]:
    """Single-turn text-only generateContent call to Google Gemini (no tools, no retries)."""
    started = time.perf_counter()
    cfg = resolve_gemini_config()
    if not cfg["enabled"] or not cfg["api_key"]:
        raise RuntimeError("Gemini is not enabled or configured")

    timeout = min(
        GEMINI_MAX_TIMEOUT_SECONDS,
        max(1.0, float(timeout_seconds if timeout_seconds is not None else GEMINI_MAX_TIMEOUT_SECONDS)),
    )
    capped_tokens = min(GEMINI_MAX_OUTPUT_TOKENS, max(32, int(max_output_tokens)))
    body = {
        "systemInstruction": {"parts": [{"text": str(system_prompt or "").strip()}]},
        "contents": [{"role": "user", "parts": [{"text": str(prompt_text or "").strip()}]}],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": capped_tokens,
            "thinkingConfig": {"thinkingLevel": "minimal"},
        },
    }
    url = f"{cfg['base_url']}/models/{cfg['model_id']}:generateContent"
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": str(cfg["api_key"]),
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            pass
        if exc.code == 429:
            retry_header = ""
            try:
                retry_header = str(exc.headers.get("Retry-After") or "").strip() if exc.headers else ""
            except Exception:
                retry_header = ""
            try:
                retry_after = max(60, int(float(retry_header))) if retry_header else 60
            except ValueError:
                retry_after = 60
            lower_err = err_body.lower()
            daily_exhausted = any(tok in lower_err for tok in ("per_day", "per day", "rpd", "daily"))
            set_gemini_cooldown(retry_after, daily_exhausted=daily_exhausted)
            raise GeminiRateLimitError(retry_after, daily_exhausted=daily_exhausted) from exc
        raise RuntimeError(f"Gemini HTTP {exc.code}") from exc

    latency_ms = max(1, int((time.perf_counter() - started) * 1000))
    candidates = data.get("candidates") or []
    text_parts: list[str] = []
    if candidates:
        parts = ((candidates[0].get("content") or {}).get("parts") or [])
        for part in parts:
            if isinstance(part, dict) and not part.get("thought") and isinstance(part.get("text"), str):
                text_parts.append(part["text"])

    content = "\n".join(text_parts).strip()
    return {
        "text": content,
        "model": str(cfg["model_id"]),
        "provider": "gemini",
        "latency_ms": latency_ms,
    }
