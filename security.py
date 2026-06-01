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

_buckets: dict[str, list[float]] = defaultdict(list)
_CLEANUP_EVERY = 500          # prune stale entries every N calls
_cleanup_counter = 0


def rate_check(ip: str, bucket: str, max_requests: int, window_secs: int) -> bool:
    """Return True if the IP is over the limit for this bucket (BLOCK the request)."""
    global _cleanup_counter
    key = f"{bucket}:{ip}"
    now = time.time()
    cutoff = now - window_secs
    hits = [t for t in _buckets[key] if t > cutoff]
    _buckets[key] = hits

    _cleanup_counter += 1
    if _cleanup_counter >= _CLEANUP_EVERY:
        _cleanup_counter = 0
        _prune_buckets()

    return len(hits) >= max_requests


def rate_check_key(key: str, bucket: str, max_requests: int, window_secs: int) -> bool:
    """Same as rate_check but accepts an arbitrary string key (e.g. email address).
    Use this alongside IP-based rate_check so IP rotation cannot bypass limits."""
    full_key = f"{bucket}:key:{key}"
    now = time.time()
    cutoff = now - window_secs
    hits = [t for t in _buckets[full_key] if t > cutoff]
    _buckets[full_key] = hits
    return len(hits) >= max_requests


def record_attempt(ip: str, bucket: str) -> None:
    """Record one attempt for this IP+bucket (call unconditionally on every request)."""
    key = f"{bucket}:{ip}"
    _buckets[key].append(time.time())


def record_attempt_key(key: str, bucket: str) -> None:
    """Record one attempt for an arbitrary key (e.g. email). Use alongside record_attempt."""
    full_key = f"{bucket}:key:{key}"
    _buckets[full_key].append(time.time())


def _prune_buckets() -> None:
    cutoff = time.time() - 86400  # drop anything older than 24 h
    stale = [k for k, v in _buckets.items() if not v or v[-1] < cutoff]
    for k in stale:
        del _buckets[k]


# ── Calendar URL tokens ───────────────────────────────────────────────────────

_TOKEN_TTL = 86400  # 24 hours
_SEP = "|"


def _sign(payload: str) -> str:
    return hmac.new(
        settings.jwt_secret.encode(),
        payload.encode(),
        hashlib.sha256,
    ).hexdigest()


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


# ── Token invalidation (logout / password reset) ──────────────────────────────
# Maps user_id → Unix timestamp: tokens issued BEFORE this time are rejected.
# Survives within a process; resets on restart (acceptable — 30-day JWT window
# means worst-case exposure after restart is until token natural expiry).
_invalidated_before: dict[str, float] = {}


def invalidate_user_tokens(user_id: str) -> None:
    """Mark all tokens for this user issued before now as invalid."""
    _invalidated_before[user_id] = time.time()


def is_token_invalidated(user_id: str, issued_at: float) -> bool:
    """Return True if this token was issued before the last invalidation."""
    cutoff = _invalidated_before.get(user_id)
    if cutoff is None:
        return False
    return issued_at <= cutoff


def decode_calendar_token(token: str) -> tuple[str, str] | None:
    """
    Decode and verify a calendar token without knowing user_id/team_id upfront.
    Returns (user_id, team_id) if valid and unexpired, else None.
    Lets callers build URLs with only ?token= (no &user= &org= needed).
    """
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded).decode()
        parts = raw.split(_SEP)
        if len(parts) != 4:
            return None
        t_user, t_team, t_exp, t_sig = parts
        if int(t_exp) < int(time.time()):
            return None
        expected_payload = f"{t_user}{_SEP}{t_team}{_SEP}{t_exp}"
        if not hmac.compare_digest(_sign(expected_payload), t_sig):
            return None
        return t_user, t_team
    except Exception:
        return None
