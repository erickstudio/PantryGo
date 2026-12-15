"""Shared inbound/outbound rate limiter, token budgeter, and feature-flag guards.

Standard-library only. Supports:
- Atomic Upstash Redis REST (EVAL) when UPSTASH_REDIS_REST_URL + UPSTASH_REDIS_REST_TOKEN are set
- Fail-closed behavior if Redis errors/times out
- Thread-safe in-memory backend for local development and offline tests
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import math
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Mapping
from uuid import uuid4
from zoneinfo import ZoneInfo

_PACIFIC_TZ = ZoneInfo("America/Los_Angeles")
_PROCESS_HMAC_SECRET = secrets.token_hex(32)
_BLOCKED_GEMINI_COUNTRIES = {
    # EEA + Switzerland + UK (free tier restrictions per Google AI Studio terms)
    "AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR",
    "HU", "IS", "IE", "IT", "LV", "LI", "LT", "LU", "MT", "NL", "NO", "PL",
    "PT", "RO", "SK", "SI", "ES", "SE", "CH", "GB", "UK",
}

_INBOUND_LIMITS = {
    "chat": (4, 30),
    "recipes": (8, 60),
    "products": (6, 40),
    "nutrition": (3, 10),
    "agent": (6, 40),
}

_PROVIDER_LIMITS = {
    "themealdb": {"rpm": 12, "rpd": 200},
    "openfoodfacts": {"rpm_search": 6, "rpm_barcode": 20, "rpd": 100},
    "edamam": {"rpm": 5, "rpd": 25, "period_limit": 200},
}


def flag_enabled(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    return raw in {"1", "true", "yes", "on"}


def _int_env(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        parsed = int(raw)
        return parsed if parsed >= 0 else default
    except ValueError:
        return default


_KEY_PLACEHOLDERS = {
    "your-gemini-api-key",
    "your-rapidapi-key",
    "your-asi-one-api-key",
    "your-nebius-api-key",
    "your-openai-api-key",
}


def _has_real_key(*names: str) -> bool:
    wanted = {name.upper() for name in names}
    for name in names:
        val = os.getenv(name, "").strip()
        if val and val not in _KEY_PLACEHOLDERS:
            return True
    for key, raw in os.environ.items():
        cleaned = str(raw or "").strip()
        if key.strip().upper() in wanted and cleaned and cleaned not in _KEY_PLACEHOLDERS:
            return True
    return False


def gemini_enabled() -> bool:
    if os.getenv("GEMINI_ENABLED", "").strip():
        return flag_enabled("GEMINI_ENABLED", False)
    return _has_real_key("GEMINI_API_KEY", "GEMINI_AI")


def gemini_agent_enabled() -> bool:
    return flag_enabled("GEMINI_AGENT_ENABLED", False)


def edamam_recipes_enabled() -> bool:
    return flag_enabled("EDAMAM_RECIPES_ENABLED", False)


def edamam_nutrition_enabled() -> bool:
    if os.getenv("EDAMAM_NUTRITION_ENABLED", "").strip():
        return flag_enabled("EDAMAM_NUTRITION_ENABLED", False)
    return _has_real_key("RAPIDAPI_KEY")


def utc_day_key(now: datetime | None = None) -> tuple[str, int]:
    """Return (YYYY-MM-DD in UTC, seconds until next UTC midnight)."""
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    next_day = datetime(current.year, current.month, current.day, tzinfo=timezone.utc) + timedelta(days=1)
    ttl = max(1, int((next_day - current).total_seconds()))
    return current.strftime("%Y-%m-%d"), ttl


def gemini_day_key(now: datetime | None = None) -> tuple[str, int]:
    """Return (YYYY-MM-DD in America/Los_Angeles, exact seconds until next Pacific midnight)."""
    current_utc = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    local = current_utc.astimezone(_PACIFIC_TZ)
    next_local_midnight = datetime(local.year, local.month, local.day, tzinfo=_PACIFIC_TZ) + timedelta(days=1)
    next_utc_midnight = next_local_midnight.astimezone(timezone.utc)
    ttl = max(1, int((next_utc_midnight - current_utc).total_seconds()))
    return local.strftime("%Y-%m-%d"), ttl


def edamam_period_key(now: datetime | None = None) -> tuple[str, int]:
    current = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    override = os.getenv("EDAMAM_PERIOD_KEY", "").strip()
    key = override or current.strftime("%Y-%m")
    # 35 days max retention for billing period keys
    return key, 35 * 86400


def _header_get(headers: Mapping[str, str] | Any, target: str) -> str:
    if headers is None:
        return ""
    if hasattr(headers, "items"):
        lowered = target.lower()
        for k, v in headers.items():
            if str(k).lower() == lowered:
                return str(v or "").strip()
    if hasattr(headers, "get"):
        return str(headers.get(target) or "").strip()
    return ""


def extract_client_ip(headers: Mapping[str, str] | Any) -> str:
    """Prefer Vercel's trusted edge forwarding header; never accept form fields."""
    vercel_ip = _header_get(headers, "x-vercel-forwarded-for")
    if vercel_ip:
        return vercel_ip.split(",", 1)[0].strip() or "local"
    xff = _header_get(headers, "x-forwarded-for")
    if xff:
        return xff.split(",", 1)[0].strip() or "local"
    return "local"


def hash_identifier(raw: str, scope: str = "ip") -> str:
    secret = (
        os.getenv("RATE_LIMIT_SECRET")
        or os.getenv("AGENT_SEED_PHRASE")
        or os.getenv("AGENT_SEED")
        or _PROCESS_HMAC_SECRET
    ).strip()
    cleaned = str(raw or "").strip() or "anonymous"
    digest = hmac.new(
        secret.encode("utf-8"),
        f"{scope}:{cleaned}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return digest[:24]


def estimate_tokens(text: str) -> int:
    """Conservative input token estimator without external API calls."""
    cleaned = str(text or "")
    if not cleaned:
        return 0
    return math.ceil(len(cleaned) / 3) + 24


def is_gemini_region_allowed(headers: Mapping[str, str] | Any = None) -> bool:
    """Block EEA, Switzerland, and UK for Gemini free tier; allow optional country allowlist."""
    country = _header_get(headers, "x-vercel-ip-country").upper()
    if not country:
        return not flag_enabled("GEMINI_REQUIRE_COUNTRY_HEADER", False)
    if country in _BLOCKED_GEMINI_COUNTRIES:
        return False
    allowed_raw = os.getenv("GEMINI_ALLOWED_COUNTRIES", "").strip()
    if allowed_raw:
        allowed = {code.strip().upper() for code in allowed_raw.split(",") if code.strip()}
        return country in allowed
    return True


_LUA_SLIDING_AND_DAILY = """
local win_key = KEYS[1]
local day_key = KEYS[2]
local now_ms = tonumber(ARGV[1])
local win_ms = tonumber(ARGV[2])
local rpm_limit = tonumber(ARGV[3])
local day_limit = tonumber(ARGV[4])
local day_ttl = tonumber(ARGV[5])
local member = ARGV[6]

redis.call('ZREMRANGEBYSCORE', win_key, '-inf', now_ms - win_ms)
local win_count = redis.call('ZCARD', win_key)
if win_count >= rpm_limit then
    local oldest = redis.call('ZRANGE', win_key, 0, 0, 'WITHSCORES')
    local retry = 60
    if oldest and oldest[2] then
        retry = math.max(1, math.ceil((tonumber(oldest[2]) + win_ms - now_ms) / 1000))
    end
    return {0, 'rpm_exceeded', retry}
end

local day_count = tonumber(redis.call('GET', day_key) or '0')
if day_count >= day_limit then
    return {0, 'daily_exceeded', day_ttl}
end

redis.call('ZADD', win_key, now_ms, member)
redis.call('PEXPIRE', win_key, win_ms + 5000)
local new_day = redis.call('INCR', day_key)
if new_day == 1 then
    redis.call('EXPIRE', day_key, day_ttl)
end
return {1, 'ok', 0}
"""

_LUA_PROVIDER_RESERVE = """
local win_key = KEYS[1]
local day_key = KEYS[2]
local period_key = KEYS[3]
local now_ms = tonumber(ARGV[1])
local win_ms = tonumber(ARGV[2])
local rpm_limit = tonumber(ARGV[3])
local day_limit = tonumber(ARGV[4])
local day_ttl = tonumber(ARGV[5])
local period_limit = tonumber(ARGV[6])
local period_ttl = tonumber(ARGV[7])
local member = ARGV[8]

redis.call('ZREMRANGEBYSCORE', win_key, '-inf', now_ms - win_ms)
if redis.call('ZCARD', win_key) >= rpm_limit then
    return {0, 'provider_rpm', 15}
end
local day_count = tonumber(redis.call('GET', day_key) or '0')
if day_count >= day_limit then
    return {0, 'provider_daily', day_ttl}
end
if period_limit > 0 then
    local period_count = tonumber(redis.call('GET', period_key) or '0')
    if period_count >= period_limit then
        return {0, 'provider_period', 3600}
    end
end

redis.call('ZADD', win_key, now_ms, member)
redis.call('PEXPIRE', win_key, win_ms + 5000)
local new_day = redis.call('INCR', day_key)
if new_day == 1 then
    redis.call('EXPIRE', day_key, day_ttl)
end
if period_limit > 0 then
    local new_period = redis.call('INCR', period_key)
    if new_period == 1 then
        redis.call('EXPIRE', period_key, period_ttl)
    end
end
return {1, 'ok', 0}
"""

_LUA_GEMINI_RESERVE = """
local cooldown_key = KEYS[1]
local rpm_key = KEYS[2]
local rpd_key = KEYS[3]
local tpm_key = KEYS[4]
local conc_key = KEYS[5]
local ip_rpd_key = KEYS[6]
local sess_rpd_key = KEYS[7]

local now_ms = tonumber(ARGV[1])
local win_ms = tonumber(ARGV[2])
local input_tokens = tonumber(ARGV[3])
local rpm_limit = tonumber(ARGV[4])
local rpd_limit = tonumber(ARGV[5])
local tpm_limit = tonumber(ARGV[6])
local max_conc = tonumber(ARGV[7])
local ip_rpd_limit = tonumber(ARGV[8])
local sess_rpd_limit = tonumber(ARGV[9])
local pac_ttl = tonumber(ARGV[10])
local lease_id = ARGV[11]
local lease_ttl_ms = tonumber(ARGV[12])

local cd_ttl = redis.call('TTL', cooldown_key)
if cd_ttl and cd_ttl > 0 then
    return {0, 'gemini_cooldown', cd_ttl}
end

redis.call('ZREMRANGEBYSCORE', rpm_key, '-inf', now_ms - win_ms)
redis.call('ZREMRANGEBYSCORE', tpm_key, '-inf', now_ms - win_ms)
redis.call('ZREMRANGEBYSCORE', conc_key, '-inf', now_ms - lease_ttl_ms)

if redis.call('ZCARD', rpm_key) >= rpm_limit then
    return {0, 'gemini_rpm', 30}
end

if tonumber(redis.call('GET', rpd_key) or '0') >= rpd_limit then
    return {0, 'gemini_daily', pac_ttl}
end

if tonumber(redis.call('GET', ip_rpd_key) or '0') >= ip_rpd_limit then
    return {0, 'gemini_ip_daily', pac_ttl}
end

if tonumber(redis.call('GET', sess_rpd_key) or '0') >= sess_rpd_limit then
    return {0, 'gemini_session_daily', pac_ttl}
end

if redis.call('ZCARD', conc_key) >= max_conc then
    return {0, 'gemini_concurrency', 5}
end

local tpm_items = redis.call('ZRANGE', tpm_key, 0, -1)
local used_tokens = 0
for _, item in ipairs(tpm_items) do
    local sep = string.find(item, ':')
    if sep then
        used_tokens = used_tokens + (tonumber(string.sub(item, sep + 1)) or 0)
    end
end
if (used_tokens + input_tokens) > tpm_limit then
    return {0, 'gemini_tpm', 30}
end

redis.call('ZADD', rpm_key, now_ms, lease_id)
redis.call('PEXPIRE', rpm_key, win_ms + 5000)

redis.call('ZADD', tpm_key, now_ms, lease_id .. ':' .. tostring(input_tokens))
redis.call('PEXPIRE', tpm_key, win_ms + 5000)

redis.call('ZADD', conc_key, now_ms, lease_id)
redis.call('PEXPIRE', conc_key, lease_ttl_ms + 5000)

local new_rpd = redis.call('INCR', rpd_key)
if new_rpd == 1 then redis.call('EXPIRE', rpd_key, pac_ttl) end

local new_ip = redis.call('INCR', ip_rpd_key)
if new_ip == 1 then redis.call('EXPIRE', ip_rpd_key, pac_ttl) end

local new_sess = redis.call('INCR', sess_rpd_key)
if new_sess == 1 then redis.call('EXPIRE', sess_rpd_key, pac_ttl) end

return {1, 'ok', 0}
"""


class _InMemoryLimiter:
    """Thread-safe local limiter matching Upstash Lua semantics for local runs & offline tests."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._windows: dict[str, deque[float]] = {}
        self._token_windows: deque[tuple[float, int]] = deque()
        self._counters: dict[str, tuple[int, float]] = {}
        self._concurrency: dict[str, float] = {}
        self._cooldown_until: float = 0.0
        self._edamam_remaining_cap: int | None = None
        self._now_fn = time.time

    def reset(self) -> None:
        with self._lock:
            self._windows.clear()
            self._token_windows.clear()
            self._counters.clear()
            self._concurrency.clear()
            self._cooldown_until = 0.0
            self._edamam_remaining_cap = None

    def set_now_fn(self, fn) -> None:
        with self._lock:
            self._now_fn = fn or time.time

    def _now(self) -> float:
        return float(self._now_fn())

    def _prune_window(self, key: str, now_s: float, win_s: float = 60.0) -> deque[float]:
        dq = self._windows.setdefault(key, deque())
        cutoff = now_s - win_s
        while dq and dq[0] <= cutoff:
            dq.popleft()
        return dq

    def _get_counter(self, key: str, now_s: float) -> int:
        val, exp = self._counters.get(key, (0, 0.0))
        if exp and now_s >= exp:
            self._counters.pop(key, None)
            return 0
        return val

    def _incr_counter(self, key: str, now_s: float, ttl_s: int) -> int:
        val = self._get_counter(key, now_s) + 1
        existing_exp = self._counters.get(key, (0, 0.0))[1]
        exp = existing_exp if (existing_exp and existing_exp > now_s) else (now_s + ttl_s)
        self._counters[key] = (val, exp)
        return val

    def check_sliding_and_daily(self, win_key: str, day_key: str, rpm: int, rpd: int, day_ttl: int) -> dict[str, Any]:
        with self._lock:
            now_s = self._now()
            dq = self._prune_window(win_key, now_s)
            if len(dq) >= rpm:
                retry = max(1, math.ceil((dq[0] + 60.0) - now_s))
                return {"allowed": False, "reason": "rpm_exceeded", "retry_after": retry}
            if self._get_counter(day_key, now_s) >= rpd:
                return {"allowed": False, "reason": "daily_exceeded", "retry_after": day_ttl}
            dq.append(now_s)
            self._incr_counter(day_key, now_s, day_ttl)
            return {"allowed": True, "reason": "ok", "retry_after": 0}

    def reserve_provider(
        self,
        *,
        provider: str,
        win_key: str,
        day_key: str,
        period_key: str,
        rpm: int,
        rpd: int,
        day_ttl: int,
        period_limit: int,
        period_ttl: int,
    ) -> dict[str, Any]:
        with self._lock:
            now_s = self._now()
            dq = self._prune_window(win_key, now_s)
            if len(dq) >= rpm:
                retry = max(1, math.ceil((dq[0] + 60.0) - now_s))
                return {"allowed": False, "reason": "provider_rpm", "retry_after": retry}
            if self._get_counter(day_key, now_s) >= rpd:
                return {"allowed": False, "reason": "provider_daily", "retry_after": day_ttl}
            if period_limit > 0:
                if self._get_counter(period_key, now_s) >= period_limit:
                    return {"allowed": False, "reason": "provider_period", "retry_after": 3600}
            if provider == "edamam" and self._edamam_remaining_cap is not None and self._edamam_remaining_cap <= 0:
                return {"allowed": False, "reason": "provider_period", "retry_after": 3600}
            dq.append(now_s)
            self._incr_counter(day_key, now_s, day_ttl)
            if period_limit > 0:
                self._incr_counter(period_key, now_s, period_ttl)
            if provider == "edamam" and self._edamam_remaining_cap is not None:
                self._edamam_remaining_cap = max(0, self._edamam_remaining_cap - 1)
            return {"allowed": True, "reason": "ok", "retry_after": 0}

    def record_edamam_remaining(self, remaining: int) -> None:
        with self._lock:
            self._edamam_remaining_cap = max(0, int(remaining))

    def reserve_gemini(
        self,
        *,
        rpm_key: str,
        rpd_key: str,
        ip_rpd_key: str,
        sess_rpd_key: str,
        input_tokens: int,
        rpm: int,
        rpd: int,
        tpm: int,
        max_conc: int,
        ip_rpd: int,
        sess_rpd: int,
        pac_ttl: int,
    ) -> dict[str, Any]:
        with self._lock:
            now_s = self._now()
            if self._cooldown_until > now_s:
                return {
                    "allowed": False,
                    "reason": "gemini_cooldown",
                    "retry_after": max(1, math.ceil(self._cooldown_until - now_s)),
                }

            dq = self._prune_window(rpm_key, now_s)
            if len(dq) >= rpm:
                return {"allowed": False, "reason": "gemini_rpm", "retry_after": 30}
            if self._get_counter(rpd_key, now_s) >= rpd:
                return {"allowed": False, "reason": "gemini_daily", "retry_after": pac_ttl}
            if self._get_counter(ip_rpd_key, now_s) >= ip_rpd:
                return {"allowed": False, "reason": "gemini_ip_daily", "retry_after": pac_ttl}
            if self._get_counter(sess_rpd_key, now_s) >= sess_rpd:
                return {"allowed": False, "reason": "gemini_session_daily", "retry_after": pac_ttl}

            # Prune expired concurrency leases
            expired = [lid for lid, exp in self._concurrency.items() if exp <= now_s]
            for lid in expired:
                self._concurrency.pop(lid, None)
            if len(self._concurrency) >= max_conc:
                return {"allowed": False, "reason": "gemini_concurrency", "retry_after": 5}

            cutoff = now_s - 60.0
            while self._token_windows and self._token_windows[0][0] <= cutoff:
                self._token_windows.popleft()
            used_tokens = sum(tok for _, tok in self._token_windows)
            if (used_tokens + input_tokens) > tpm:
                return {"allowed": False, "reason": "gemini_tpm", "retry_after": 30}

            lease_id = uuid4().hex
            dq.append(now_s)
            self._token_windows.append((now_s, input_tokens))
            self._concurrency[lease_id] = now_s + 30.0
            self._incr_counter(rpd_key, now_s, pac_ttl)
            self._incr_counter(ip_rpd_key, now_s, pac_ttl)
            self._incr_counter(sess_rpd_key, now_s, pac_ttl)
            return {"allowed": True, "reason": "ok", "retry_after": 0, "lease_id": lease_id}

    def release_concurrency(self, lease_id: str) -> None:
        if not lease_id:
            return
        with self._lock:
            self._concurrency.pop(lease_id, None)

    def set_cooldown(self, seconds: int) -> None:
        with self._lock:
            now_s = self._now()
            self._cooldown_until = max(self._cooldown_until, now_s + max(1, int(seconds)))


_MEMORY_LIMITER = _InMemoryLimiter()


def _redis_configured() -> tuple[str, str]:
    url = os.getenv("UPSTASH_REDIS_REST_URL", "").strip().rstrip("/")
    token = os.getenv("UPSTASH_REDIS_REST_TOKEN", "").strip()
    return (url, token) if (url and token) else ("", "")


def _redis_prefix() -> str:
    return (os.getenv("RATE_LIMIT_PREFIX") or "pantrygo").strip() or "pantrygo"


def _redis_eval(script: str, keys: list[str], args: list[Any]) -> list[Any]:
    url, token = _redis_configured()
    cmd = ["EVAL", script, str(len(keys)), *keys, *[str(a) for a in args]]
    req = urllib.request.Request(
        url,
        data=json.dumps(cmd).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=2.0) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if isinstance(data, dict) and data.get("error"):
        raise RuntimeError(str(data["error"]))
    result = data.get("result") if isinstance(data, dict) else data
    if not isinstance(result, list) or len(result) < 3:
        raise ValueError("Unexpected Redis EVAL response")
    return result


def _redis_cmd(*parts: str) -> Any:
    url, token = _redis_configured()
    req = urllib.request.Request(
        url,
        data=json.dumps(list(parts)).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=2.0) as resp:
        return json.loads(resp.read().decode("utf-8"))


def reset_limiter() -> None:
    """Reset the in-memory limiter (used in offline tests)."""
    _MEMORY_LIMITER.reset()


def set_time_provider(fn) -> None:
    """Override clock in memory backend for deterministic tests."""
    _MEMORY_LIMITER.set_now_fn(fn)


def check_inbound_limit(route: str, client_id: str, *, now: datetime | None = None) -> dict[str, Any]:
    """Check and consume 1 inbound request slot for route/client_id."""
    rpm, rpd = _INBOUND_LIMITS.get(route, (8, 60))
    prefix = _redis_prefix()
    day_str, day_ttl = utc_day_key(now)
    win_key = f"{prefix}:in:{route}:w:{client_id}"
    day_key = f"{prefix}:in:{route}:d:{day_str}:{client_id}"

    if _redis_configured()[0]:
        try:
            now_ms = int((now.timestamp() if now else time.time()) * 1000)
            allowed_i, reason, retry = _redis_eval(
                _LUA_SLIDING_AND_DAILY,
                [win_key, day_key],
                [now_ms, 60000, rpm, rpd, day_ttl, uuid4().hex],
            )
            return {"allowed": bool(int(allowed_i)), "reason": str(reason), "retry_after": int(retry)}
        except Exception:
            return {"allowed": False, "reason": "limiter_unavailable", "retry_after": 60}

    return _MEMORY_LIMITER.check_sliding_and_daily(win_key, day_key, rpm, rpd, day_ttl)


def reserve_provider_call(
    provider: str,
    *,
    mode: str = "search",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Atomically reserve an outbound provider call slot BEFORE issuing network I/O."""
    limits = _PROVIDER_LIMITS.get(provider)
    if not limits:
        return {"allowed": True, "reason": "ok", "retry_after": 0}

    prefix = _redis_prefix()
    day_str, day_ttl = utc_day_key(now)
    period_str, period_ttl = edamam_period_key(now)

    if provider == "openfoodfacts":
        rpm = _int_env("OFF_BARCODE_RPM", limits["rpm_barcode"]) if mode == "barcode" else _int_env("OFF_SEARCH_RPM", limits["rpm_search"])
        rpd = _int_env("OFF_RPD_LIMIT", limits["rpd"])
        win_key = f"{prefix}:prov:off:w:{mode}"
        day_key = f"{prefix}:prov:off:d:{day_str}"
        period_key = f"{prefix}:prov:off:unused"
        period_limit = 0
    elif provider == "edamam":
        rpm = _int_env("EDAMAM_RPM_LIMIT", limits["rpm"])
        rpd = _int_env("EDAMAM_RPD_LIMIT", limits["rpd"])
        period_limit = _int_env("EDAMAM_PERIOD_LIMIT", limits["period_limit"])
        win_key = f"{prefix}:prov:edamam:w"
        day_key = f"{prefix}:prov:edamam:d:{day_str}"
        period_key = f"{prefix}:prov:edamam:p:{period_str}"
    else:
        rpm = _int_env("THEMEALDB_RPM_LIMIT", limits["rpm"])
        rpd = _int_env("THEMEALDB_RPD_LIMIT", limits["rpd"])
        win_key = f"{prefix}:prov:mealdb:w"
        day_key = f"{prefix}:prov:mealdb:d:{day_str}"
        period_key = f"{prefix}:prov:mealdb:unused"
        period_limit = 0

    if _redis_configured()[0]:
        try:
            now_ms = int((now.timestamp() if now else time.time()) * 1000)
            allowed_i, reason, retry = _redis_eval(
                _LUA_PROVIDER_RESERVE,
                [win_key, day_key, period_key],
                [now_ms, 60000, rpm, rpd, day_ttl, period_limit, period_ttl, uuid4().hex],
            )
            return {"allowed": bool(int(allowed_i)), "reason": str(reason), "retry_after": int(retry)}
        except Exception:
            return {"allowed": False, "reason": "limiter_unavailable", "retry_after": 60}

    return _MEMORY_LIMITER.reserve_provider(
        provider=provider,
        win_key=win_key,
        day_key=day_key,
        period_key=period_key,
        rpm=rpm,
        rpd=rpd,
        day_ttl=day_ttl,
        period_limit=period_limit,
        period_ttl=period_ttl,
    )


def record_rapidapi_remaining(remaining: int | str | None) -> None:
    """Update remaining Edamam subscription cap when RapidAPI reports a low balance."""
    if remaining is None:
        return
    try:
        parsed = int(str(remaining).strip())
    except ValueError:
        return
    if parsed >= 0:
        _MEMORY_LIMITER.record_edamam_remaining(parsed)


def reserve_gemini_call(
    *,
    ip_hash: str,
    session_hash: str,
    input_tokens: int,
    max_input_tokens: int = 1200,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Reserve global, per-IP, per-session, TPM, and concurrency budget for 1 Gemini call."""
    if input_tokens > max_input_tokens:
        return {"allowed": False, "reason": "budget_exceeded", "retry_after": 0}

    prefix = _redis_prefix()
    day_str, pac_ttl = gemini_day_key(now)
    rpm = _int_env("GEMINI_RPM_LIMIT", 2)
    rpd = _int_env("GEMINI_RPD_LIMIT", 30)
    tpm = _int_env("GEMINI_TPM_LIMIT", 2400)
    max_conc = _int_env("GEMINI_MAX_CONCURRENCY", 2)
    ip_rpd = _int_env("GEMINI_IP_RPD_LIMIT", 12)
    sess_rpd = _int_env("GEMINI_SESSION_RPD_LIMIT", 3)

    cooldown_key = f"{prefix}:gem:cooldown"
    rpm_key = f"{prefix}:gem:rpm"
    rpd_key = f"{prefix}:gem:rpd:{day_str}"
    tpm_key = f"{prefix}:gem:tpm"
    conc_key = f"{prefix}:gem:conc"
    ip_rpd_key = f"{prefix}:gem:ip:{day_str}:{ip_hash}"
    sess_rpd_key = f"{prefix}:gem:sess:{day_str}:{session_hash}"
    lease_id = uuid4().hex

    if _redis_configured()[0]:
        try:
            now_ms = int((now.timestamp() if now else time.time()) * 1000)
            allowed_i, reason, retry = _redis_eval(
                _LUA_GEMINI_RESERVE,
                [cooldown_key, rpm_key, rpd_key, tpm_key, conc_key, ip_rpd_key, sess_rpd_key],
                [now_ms, 60000, input_tokens, rpm, rpd, tpm, max_conc, ip_rpd, sess_rpd, pac_ttl, lease_id, 30000],
            )
            return {
                "allowed": bool(int(allowed_i)),
                "reason": str(reason),
                "retry_after": int(retry),
                "lease_id": lease_id if int(allowed_i) else "",
            }
        except Exception:
            return {"allowed": False, "reason": "limiter_unavailable", "retry_after": 60, "lease_id": ""}

    return _MEMORY_LIMITER.reserve_gemini(
        rpm_key=rpm_key,
        rpd_key=rpd_key,
        ip_rpd_key=ip_rpd_key,
        sess_rpd_key=sess_rpd_key,
        input_tokens=input_tokens,
        rpm=rpm,
        rpd=rpd,
        tpm=tpm,
        max_conc=max_conc,
        ip_rpd=ip_rpd,
        sess_rpd=sess_rpd,
        pac_ttl=pac_ttl,
    )


def release_gemini_concurrency(lease_id: str) -> None:
    if not lease_id:
        return
    if _redis_configured()[0]:
        try:
            _redis_cmd("ZREM", f"{_redis_prefix()}:gem:conc", lease_id)
        except Exception:
            pass
        return
    _MEMORY_LIMITER.release_concurrency(lease_id)


def set_gemini_cooldown(
    retry_after_seconds: int = 60,
    *,
    daily_exhausted: bool = False,
    now: datetime | None = None,
) -> None:
    """Open shared cooldown >= 60s (or until Pacific midnight on daily exhaustion)."""
    _, pac_ttl = gemini_day_key(now)
    seconds = pac_ttl if daily_exhausted else max(60, int(retry_after_seconds or 60))
    if _redis_configured()[0]:
        try:
            _redis_cmd("SET", f"{_redis_prefix()}:gem:cooldown", "1", "EX", str(seconds))
        except Exception:
            pass
        return
    _MEMORY_LIMITER.set_cooldown(seconds)
