"""
security.py — Shared security utilities.

1. rate_check(ip, bucket, max_requests, window_secs)
   Sliding-window in-memory rate limiter. Returns True if the request
   should be BLOCKED (limit exceeded). Call _record_attempt afterwards
   only when the request proceeds (e.g. on failure, to penalise retries).

   Usage:
     if rate_check(ip, "signup", 5, 3600):
         return JSONResponse({"error": "..."}, status_code=429)

2. make_calendar_token(user_id, team_id) -> str
   HMAC-SHA256 signed, base64url-encoded token with 24-hour expiry.
   Encodes: user_id|team_id|exp_unix_timestamp

   verify_calendar_token(token, user_id, team_id) -> bool
   Returns True only when signature is valid AND token is not expired.
"""
import hmac
import hashlib
import time
import base64
from collections import defaultdict

from config import settings

# ── Rate limiter ──────────────────────────────────────────────────────────────
# In-memory sliding-window limiter. Resets on process restart (deploy), so it is
# not suitable for persistent rate limiting under adversarial conditions.
# For production protection against brute-force attacks, back this with Redis.
# For now the limits are conservative enough that the reset-on-deploy gap is
# acceptable for the MVP.

_buckets: dict[str, list[float]] = {}
_MAX_BUCKETS   = 5_000   # cap memory: ~5 000 IPs × ~8 timestamps each ≈ 320 KB
_CLEANUP_EVERY = 100     # prune stale entries every N calls (was 500 — too infrequent)
_cleanup_counter = 0


def rate_check(ip: str, bucket: str, max_requests: int, window_secs: int) -> bool:
    """Return True if the IP is over the limit for this bucket (BLOCK the request)."""
    global _cleanup_counter
    key = f"{bucket}:{ip}"
    now = time.time()
    cutoff = now - window_secs

    existing = _buckets.get(key, [])
    hits = [t for t in existing if t > cutoff]
    _buckets[key] = hits

    _cleanup_counter += 1
    if _cleanup_counter >= _CLEANUP_EVERY:
        _cleanup_counter = 0
        _prune_buckets()

    return len(hits) >= max_requests


def record_attempt(ip: str, bucket: str) -> None:
    """Record one attempt for this IP+bucket (call unconditionally on every request)."""
    key = f"{bucket}:{ip}"
    if key not in _buckets:
        # If at capacity, evict the largest bucket (most data, least likely still active)
        if len(_buckets) >= _MAX_BUCKETS:
            biggest = max(_buckets, key=lambda k: len(_buckets[k]))
            del _buckets[biggest]
        _buckets[key] = []
    _buckets[key].append(time.time())


def _prune_buckets() -> None:
    """Remove buckets that have had no activity in the last hour."""
    cutoff = time.time() - 3600  # 1 hour (was 24h — way too long)
    stale = [k for k, v in _buckets.items() if not v or v[-1] < cutoff]
    for k in stale:
        del _buckets[k]


# ── Calendar URL tokens ───────────────────────────────────────────────────────

_TOKEN_TTL = 86400  # 24 hours
_SEP = "|"


def _token_signing_key() -> bytes:
    """
    Returns the key used for calendar/OAuth URL token HMAC signatures.
    Uses CALENDAR_TOKEN_SECRET when set (preferred — separate from JWT).
    Falls back to JWT_SECRET so existing deployments keep working.
    """
    key = settings.calendar_token_secret or settings.jwt_secret
    return key.encode()


def _sign(payload: str) -> str:
    return hmac.new(
        _token_signing_key(),
        payload.encode(),
        hashlib.sha256,
    ).hexdigest()


def make_oauth_state(user_id: str, team_id: str) -> str:
    """
    Return a signed, expiring state token for OAuth flows (Gmail, etc.).
    Prevents CSRF and state-forgery attacks on the callback endpoint.
    Same HMAC mechanism as make_calendar_token but uses a dedicated prefix.
    """
    exp = int(time.time()) + _TOKEN_TTL
    payload = f"oauth{_SEP}{user_id}{_SEP}{team_id}{_SEP}{exp}"
    sig = _sign(payload)
    raw = f"{payload}{_SEP}{sig}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def verify_oauth_state(token: str) -> tuple[str, str] | None:
    """
    Verify a signed OAuth state token.
    Returns (user_id, team_id) if valid, None if invalid or expired.
    """
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded).decode()
        parts = raw.split(_SEP)
        if len(parts) != 5 or parts[0] != "oauth":
            return None
        _, t_user, t_team, t_exp, t_sig = parts
        if int(t_exp) < int(time.time()):
            return None
        expected_payload = f"oauth{_SEP}{t_user}{_SEP}{t_team}{_SEP}{t_exp}"
        if not hmac.compare_digest(_sign(expected_payload), t_sig):
            return None
        return t_user, t_team
    except Exception:
        return None


def make_calendar_token(user_id: str, team_id: str) -> str:
    """Return a signed token safe to embed in a /connect-calendar URL."""
    exp = int(time.time()) + _TOKEN_TTL
    payload = f"{user_id}{_SEP}{team_id}{_SEP}{exp}"
    sig = _sign(payload)
    raw = f"{payload}{_SEP}{sig}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def verify_calendar_token(token: str, user_id: str, team_id: str) -> bool:
    """Return True iff signature is valid and token hasn't expired."""
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded).decode()
        parts = raw.split(_SEP)
        if len(parts) != 4:
            return False
        t_user, t_team, t_exp, t_sig = parts
        if t_user != user_id or t_team != team_id:
            return False
        if int(t_exp) < int(time.time()):
            return False
        expected_payload = f"{t_user}{_SEP}{t_team}{_SEP}{t_exp}"
        return hmac.compare_digest(_sign(expected_payload), t_sig)
    except Exception:
        return False
