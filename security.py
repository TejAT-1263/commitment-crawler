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


# ── Client IP (behind a reverse proxy) ────────────────────────────────────────

def get_client_ip(request) -> str:
    """
    Return the real client IP for rate limiting.

    In production the app sits behind exactly one reverse proxy (Railway's edge
    or Caddy), so request.client.host is the proxy's address and every visitor
    would share one rate-limit bucket. The proxy appends the address it saw to
    X-Forwarded-For; the RIGHTMOST entry is therefore the one our proxy wrote
    and cannot be forged by the client (anything the client sends ends up to
    the left of it).
    """
    xff = request.headers.get("x-forwarded-for", "")
    if xff:
        last = xff.split(",")[-1].strip()
        if last:
            return last[:64]
    return request.client.host if request.client else "unknown"


# ── Slack install OAuth state ─────────────────────────────────────────────────
# Signed, short-lived, and bound to a browser cookie (nonce) so an attacker
# cannot hand someone else an "Add to Slack" link that installs into the
# attacker's account (OAuth login-CSRF).

_SLACK_STATE_TTL = 600  # 10 minutes
SLACK_STATE_COOKIE = "cc_slack_oauth"


def make_slack_install_state(user_id: str, nonce: str) -> str:
    exp = int(time.time()) + _SLACK_STATE_TTL
    payload = f"slack-install{_SEP}{user_id}{_SEP}{nonce}{_SEP}{exp}"
    raw = f"{payload}{_SEP}{_sign(payload)}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def verify_slack_install_state(state: str, cookie_nonce: str) -> str | None:
    """Return the user_id if the state is authentic, unexpired and matches the cookie nonce."""
    try:
        padded = state + "=" * (-len(state) % 4)
        parts = base64.urlsafe_b64decode(padded).decode().split(_SEP)
        if len(parts) != 5 or parts[0] != "slack-install":
            return None
        _, user_id, nonce, exp, sig = parts
        if int(exp) < int(time.time()):
            return None
        payload = f"slack-install{_SEP}{user_id}{_SEP}{nonce}{_SEP}{exp}"
        if not hmac.compare_digest(_sign(payload), sig):
            return None
        if not cookie_nonce or not hmac.compare_digest(nonce, cookie_nonce):
            return None
        return user_id
    except Exception:
        return None


# ── Email verification tokens ─────────────────────────────────────────────────

_EMAIL_VERIFY_TTL = 48 * 3600


def make_email_verify_token(user_id: str, email: str) -> str:
    exp = int(time.time()) + _EMAIL_VERIFY_TTL
    payload = f"verify-email{_SEP}{user_id}{_SEP}{email}{_SEP}{exp}"
    raw = f"{payload}{_SEP}{_sign(payload)}"
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def check_email_verify_token(token: str) -> tuple[str, str] | None:
    """Return (user_id, email) for an authentic, unexpired verification token."""
    try:
        padded = token + "=" * (-len(token) % 4)
        parts = base64.urlsafe_b64decode(padded).decode().split(_SEP)
        if len(parts) != 5 or parts[0] != "verify-email":
            return None
        _, user_id, email, exp, sig = parts
        if int(exp) < int(time.time()):
            return None
        payload = f"verify-email{_SEP}{user_id}{_SEP}{email}{_SEP}{exp}"
        if not hmac.compare_digest(_sign(payload), sig):
            return None
        return user_id, email
    except Exception:
        return None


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
    """Mark all tokens for this user issued before now as invalid (this process).

    Callers should also persist the cutoff with
    db.client.set_app_user_tokens_invalid_before so it survives restarts.
    """
    _invalidated_before[user_id] = time.time()


def is_token_invalidated(user_id: str, issued_at: float, persisted_cutoff: float | None = None) -> bool:
    """Return True if this token was issued before the last invalidation.

    persisted_cutoff is the tokens_invalid_before value stored on app_users
    (as a Unix timestamp), which survives process restarts.
    """
    cutoffs = [c for c in (_invalidated_before.get(user_id), persisted_cutoff) if c]
    if not cutoffs:
        return False
    return issued_at <= max(cutoffs)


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
