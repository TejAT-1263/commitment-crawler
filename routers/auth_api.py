"""
routers/auth_api.py — Custom JWT authentication + plan API.

Endpoints
---------
POST /api/auth/signup    — Create a new account (email + password)
POST /api/auth/login     — Login, returns signed JWT
GET  /api/me             — Return current user + linked org + plan (requires JWT)
GET  /api/workspace/members    — Tracked Slack members + emails (admin only)
POST /api/workspace/test-email — Send test email to verify deliverability (admin only)
GET  /auth               — Serve auth.html
GET  /app                — Serve app.html (dashboard)

The JWT is stored in localStorage by the frontend and sent as
  Authorization: Bearer <token>
on every API call.

Password hashing: bcrypt via passlib
Tokens:           HS256 JWT via PyJWT
"""
import os
import re
from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, Request, HTTPException, Header
from fastapi.responses import JSONResponse, FileResponse

import secrets as _secrets
from urllib.parse import urlencode

import bcrypt
import jwt
from jwt import PyJWTError

from security import (
    rate_check, record_attempt, rate_check_key, record_attempt_key,
    invalidate_user_tokens, is_token_invalidated, get_client_ip,
    make_slack_install_state, SLACK_STATE_COOKIE,
    make_email_verify_token, check_email_verify_token,
)

from config import settings
from db.client import (
    create_app_user,
    get_app_user_by_email,
    get_app_user_by_id,
    touch_app_user_login,
    get_org_by_admin_user_id,
    get_org_user_count,
    get_org_monthly_commitment_count,
    create_password_reset_token,
    get_password_reset_token,
    consume_password_reset_token,
    update_app_user_password,
    set_app_user_tokens_invalid_before,
    set_app_user_email_verified,
    validate_promo_code,
    redeem_promo_code,
    set_app_user_trial,
    get_org_members,
    PLAN_CONFIG,
)
from services.emailer import (
    send_password_reset_email, send_welcome_email, send_test_delivery_email,
    send_verification_email,
)

router = APIRouter(tags=["auth"])

_EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")

_STATIC = os.path.join(os.path.dirname(__file__), "..", "static")


# ── Password helpers ───────────────────────────────────────────────────────────

def _hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def _verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))


# ── JWT helpers ────────────────────────────────────────────────────────────────

def _create_token(user_id: str, email: str) -> str:
    now = datetime.now(timezone.utc)
    exp = now + timedelta(days=settings.jwt_expiry_days)
    return jwt.encode(
        # iat_ms: millisecond issue time, so a login right after a logout (same
        # second) isn't caught by that logout's revocation cutoff.
        {"sub": user_id, "email": email, "exp": exp, "iat": int(now.timestamp()),
         "iat_ms": int(now.timestamp() * 1000)},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )


def _decode_token(token: str) -> dict:
    """Decode and verify JWT. Raises HTTPException(401) on any failure."""
    try:
        return jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            options={"require": ["exp", "sub", "iat"]},
        )
    except PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")


def _issued_at(payload: dict) -> float:
    """Token issue time in seconds (float). Older tokens only carry whole-second iat."""
    if isinstance(payload.get("iat_ms"), int):
        return payload["iat_ms"] / 1000.0
    return float(payload.get("iat", 0))


def _persisted_cutoff(user: dict) -> Optional[float]:
    raw = user.get("tokens_invalid_before")
    if not raw:
        return None
    try:
        from dateutil.parser import parse as _parse_dt
        dt = _parse_dt(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return None


async def _revoke_all_sessions(user_id: str) -> None:
    """Invalidate every JWT issued to this user up to now (survives restarts)."""
    invalidate_user_tokens(user_id)
    await set_app_user_tokens_invalid_before(user_id, datetime.now(timezone.utc))


# ── Session cookie ─────────────────────────────────────────────────────────────
# The session JWT lives in an HttpOnly cookie, so page JavaScript (and therefore
# any XSS) can never read it. SameSite=Lax stops other sites from sending it
# on cross-site POSTs; main.py additionally checks Origin on /api writes.

SESSION_COOKIE = "cc_session"


def _set_session_cookie(resp: JSONResponse, token: str) -> None:
    resp.set_cookie(
        SESSION_COOKIE, token,
        max_age=settings.jwt_expiry_days * 86400,
        httponly=True,
        secure=settings.is_production,
        samesite="lax",
        path="/",
    )


def _clear_session_cookie(resp) -> None:
    resp.delete_cookie(SESSION_COOKIE, path="/")


def _session_response(user_id: str, email: str, body: dict) -> JSONResponse:
    resp = JSONResponse(body)
    _set_session_cookie(resp, _create_token(user_id, email))
    return resp


def _is_verified(user: dict) -> bool:
    # None = account predates migration 015 (or column not yet added) → legacy, verified.
    return user.get("email_verified") is not False


def _require_verified(user: dict) -> Optional[JSONResponse]:
    if _is_verified(user):
        return None
    return JSONResponse(
        {"error": "verify_email", "detail": "Please confirm your email address first. Check your inbox for the link."},
        status_code=403,
    )


async def _require_user(request: Request) -> dict:
    """Return the signed-in app_user (from the session cookie) or raise 401."""
    token = request.cookies.get(SESSION_COOKIE, "")
    if not token:
        raise HTTPException(status_code=401, detail="Not signed in")
    payload = _decode_token(token)
    user_id = payload["sub"]
    user = await get_app_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    if is_token_invalidated(user_id, _issued_at(payload), _persisted_cutoff(user)):
        raise HTTPException(status_code=401, detail="Session expired. Please log in again.")
    return user


@router.post("/api/auth/logout")
async def logout(request: Request):
    """Revoke every session for this user and clear the cookie."""
    token = request.cookies.get(SESSION_COOKIE, "")
    if token:
        try:
            payload = _decode_token(token)
            await _revoke_all_sessions(payload["sub"])
        except Exception:
            pass
    resp = JSONResponse({"ok": True})
    _clear_session_cookie(resp)
    return resp


@router.post("/api/auth/session")
async def exchange_legacy_token(authorization: Optional[str] = Header(None)):
    """
    One-time migration for browsers that still hold an old localStorage token
    from before sessions moved to an HttpOnly cookie. The page sends the old
    token once, gets a cookie back, and deletes the localStorage copy.
    """
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing token")
    payload = _decode_token(authorization[7:])
    user = await get_app_user_by_id(payload["sub"])
    if not user or is_token_invalidated(payload["sub"], _issued_at(payload), _persisted_cutoff(user)):
        raise HTTPException(status_code=401, detail="Session expired. Please log in again.")
    return _session_response(str(user["id"]), user["email"], {"ok": True})


# ── Static page routes ────────────────────────────────────────────────────────

@router.get("/auth", include_in_schema=False)
async def auth_page():
    """Serve the sign-in / sign-up HTML page."""
    return FileResponse(os.path.join(_STATIC, "auth.html"))


@router.get("/app", include_in_schema=False)
async def app_page():
    """Serve the authenticated dashboard HTML page."""
    return FileResponse(os.path.join(_STATIC, "app.html"))


@router.get("/reset-password", include_in_schema=False)
async def reset_password_page(token: str = ""):
    """Serve the password reset page."""
    from fastapi.responses import HTMLResponse
    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Reset Password — Commitment Crawler</title>
<link rel="icon" href="/favicon.ico" sizes="any"/>
<link rel="icon" type="image/png" sizes="48x48" href="/static/favicon-48.png"/>
<link rel="icon" type="image/png" sizes="96x96" href="/static/favicon-96.png"/>
<link rel="icon" type="image/png" sizes="192x192" href="/static/favicon-192.png"/>
<link rel="apple-touch-icon" sizes="180x180" href="/apple-touch-icon.png"/>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet"/>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background:#05050f;font-family:'Inter',sans-serif;min-height:100vh;display:flex;flex-direction:column;align-items:center;justify-content:center;padding:24px;-webkit-font-smoothing:antialiased}}
.logo{{margin-bottom:32px}}
.logo img{{width:64px;height:64px;border-radius:14px;display:block}}
.card{{background:#0f172a;border:1px solid rgba(255,255,255,.07);border-radius:20px;padding:40px;max-width:400px;width:100%;box-shadow:0 4px 40px rgba(0,0,0,.5)}}
h1{{font-size:1.45rem;font-weight:800;color:#f8fafc;margin-bottom:8px;letter-spacing:-.03em}}
.sub{{font-size:.9rem;color:#64748b;margin-bottom:28px;line-height:1.6}}
label{{display:block;font-size:.78rem;font-weight:600;color:#475569;margin-bottom:6px;letter-spacing:.04em;text-transform:uppercase}}
input{{width:100%;padding:13px 16px;background:rgba(255,255,255,.05);border:1px solid rgba(255,255,255,.1);border-radius:10px;font-size:.95rem;font-family:'Inter',sans-serif;color:#f8fafc;outline:none;transition:border .15s,background .15s}}
input:focus{{border-color:#6366f1;background:rgba(99,102,241,.07)}}
input::placeholder{{color:#334155}}
.gap{{margin-bottom:18px}}
button{{width:100%;padding:14px;background:linear-gradient(135deg,#6366f1,#7c3aed);color:#fff;border:none;border-radius:10px;font-size:.95rem;font-weight:700;cursor:pointer;margin-top:8px;font-family:'Inter',sans-serif;letter-spacing:-.01em;box-shadow:0 4px 20px rgba(99,102,241,.35);transition:opacity .15s,transform .1s}}
button:hover{{opacity:.9;transform:translateY(-1px)}}
button:disabled{{background:#1e293b;color:#475569;box-shadow:none;cursor:not-allowed;transform:none}}
.msg{{margin-top:16px;padding:12px 16px;border-radius:10px;font-size:.86rem;display:none;line-height:1.5}}
.msg.success{{background:rgba(16,185,129,.1);color:#34d399;border:1px solid rgba(16,185,129,.2)}}
.msg.error{{background:rgba(239,68,68,.1);color:#f87171;border:1px solid rgba(239,68,68,.2)}}
.back{{margin-top:20px;text-align:center;font-size:.82rem;color:#334155}}
.back a{{color:#6366f1;text-decoration:none;font-weight:600}}
.reqs{{list-style:none;margin-bottom:20px;padding:12px 16px;background:rgba(255,255,255,.03);border:1px solid rgba(255,255,255,.07);border-radius:10px}}
.reqs li{{font-size:.82rem;color:#475569;padding:3px 0;padding-left:20px;position:relative;transition:color .2s}}
.reqs li::before{{content:'○';position:absolute;left:0;font-size:.7rem;line-height:1.6}}
.reqs li.met{{color:#34d399}}.reqs li.met::before{{content:'✓'}}
</style>
</head>
<body>
<div class="logo"><img src="/static/logo.png" alt="Commitment Crawler"/></div>
<div class="card">
  <h1>Set a new password</h1>
  <p class="sub">Choose a strong password for your Commitment Crawler account.</p>
  <ul class="reqs" id="reqs">
    <li id="req-len">At least 8 characters</li>
    <li id="req-upper">At least one uppercase letter (A–Z)</li>
    <li id="req-lower">At least one lowercase letter (a–z)</li>
    <li id="req-num">At least one number (0–9)</li>
  </ul>
  <div class="gap">
    <label for="pw">New password</label>
    <input type="password" id="pw" placeholder="Enter new password" minlength="8" data-input="checkReqs"/>
  </div>
  <div class="gap">
    <label for="pw2">Confirm password</label>
    <input type="password" id="pw2" placeholder="Repeat your new password"/>
  </div>
  <button id="btn" data-click="submitReset">Set Password</button>
  <div class="msg" id="msg"></div>
  <p class="back"><a href="/auth">← Back to sign in</a></p>
</div>
<script src="/static/js/actions.js"></script>
<script src="/static/js/reset-password.js"></script>
</body>
</html>"""
    return HTMLResponse(html)


# ── Auth endpoints ────────────────────────────────────────────────────────────

@router.post("/api/auth/signup")
async def signup(request: Request):
    """Create a new account. Returns JWT on success."""
    ip = get_client_ip(request)
    record_attempt(ip, "signup")
    if rate_check(ip, "signup", 5, 3600):
        return JSONResponse({"error": "Too many signup attempts. Please try again later."}, status_code=429)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    email = (body.get("email") or "").strip().lower()

    # Per-email rate limit — prevents account creation spam even with IP rotation
    if email:
        record_attempt_key(email, "signup_email")
        if rate_check_key(email, "signup_email", 3, 3600):
            return JSONResponse({"error": "Too many signup attempts for this email. Try again later."}, status_code=429)
    password = (body.get("password") or "").strip()
    full_name = (body.get("full_name") or "").strip()[:100]
    promo_code_raw = (body.get("promo_code") or "").strip()

    if not _EMAIL_RE.match(email):
        return JSONResponse({"error": "Please enter a valid email address."}, status_code=400)
    if len(password) < 8:
        return JSONResponse({"error": "Password must be at least 8 characters."}, status_code=400)
    if not full_name:
        return JSONResponse({"error": "Please enter your name."}, status_code=400)

    # Validate promo code before creating the user (fail fast)
    promo_row = None
    if promo_code_raw:
        is_valid, err_msg, promo_row = await validate_promo_code(promo_code_raw)
        if not is_valid:
            return JSONResponse({"error": err_msg}, status_code=400)

    hashed = _hash_password(password)
    user = await create_app_user(email=email, full_name=full_name, hashed_password=hashed)

    if user is None:
        return JSONResponse({"error": "An account with this email already exists."}, status_code=409)

    user_id = str(user["id"])

    # Apply promo trial if a valid code was provided
    if promo_row:
        import asyncio as _asyncio
        trial_days = promo_row.get("trial_days", 30)
        trial_ends_at = datetime.now(timezone.utc) + timedelta(days=trial_days)
        # Redeem code and set trial (fire in parallel, failures are non-fatal)
        redeemed = await redeem_promo_code(promo_row["id"], user_id)
        if redeemed:
            await set_app_user_trial(user_id, trial_ends_at)
        else:
            # Code was already redeemed (race) — still create the account, just no trial
            import logfire as _logfire
            _logfire.warn("promo code redemption conflict", code=promo_code_raw, user_id=user_id)

    # Fire-and-forget verification email — don't block the signup response.
    # (The welcome email goes out once the address is confirmed.)
    import asyncio
    asyncio.create_task(_send_verification(user_id, email, full_name))

    return _session_response(user_id, email, {
        "user": {"id": user_id, "email": email, "full_name": full_name, "email_verified": False},
    })


@router.post("/api/auth/login")
async def login(request: Request):
    """Authenticate with email + password. Returns JWT on success."""
    ip = get_client_ip(request)
    if rate_check(ip, "login", 10, 900):
        return JSONResponse(
            {"error": "Too many login attempts. Please wait 15 minutes before trying again."},
            status_code=429,
        )

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    email = (body.get("email") or "").strip().lower()
    password = (body.get("password") or "").strip()

    if not email or not password:
        return JSONResponse({"error": "Email and password are required."}, status_code=400)

    # Per-email rate limit — can't be bypassed by IP rotation
    if rate_check_key(email, "login_email", 10, 900):
        return JSONResponse(
            {"error": "Too many login attempts for this account. Please wait 15 minutes."},
            status_code=429,
        )

    user = await get_app_user_by_email(email)
    if not user or not _verify_password(password, user["hashed_password"]):
        record_attempt(ip, "login")
        record_attempt_key(email, "login_email")
        return JSONResponse({"error": "Incorrect email or password."}, status_code=401)

    await touch_app_user_login(str(user["id"]))
    return _session_response(str(user["id"]), email, {
        "user": {
            "id": str(user["id"]), "email": email, "full_name": user.get("full_name", ""),
            "email_verified": _is_verified(user),
        },
    })


@router.post("/api/auth/forgot-password")
async def forgot_password(request: Request):
    """
    Send a password reset email. Response is intentionally ambiguous
    (always 200) to prevent email enumeration.
    """
    ip = get_client_ip(request)
    record_attempt(ip, "forgot_password")
    if rate_check(ip, "forgot_password", 3, 3600):
        return JSONResponse({"error": "Too many requests. Please try again later."}, status_code=429)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    email = (body.get("email") or "").strip().lower()
    if not _EMAIL_RE.match(email):
        return JSONResponse({"error": "Please enter a valid email address."}, status_code=400)

    # Per-email rate limit — 3 reset requests per hour per email address
    record_attempt_key(email, "forgot_email")
    if rate_check_key(email, "forgot_email", 3, 3600):
        return JSONResponse({"error": "Too many reset requests for this email. Try again later."}, status_code=429)

    # Same response whether or not the account exists, so this endpoint
    # cannot be used to discover which emails are registered.
    user = await get_app_user_by_email(email)
    if user:
        token = await create_password_reset_token(email)
        if token:
            reset_url = f"{settings.app_base_url}/reset-password?token={token}"
            await send_password_reset_email(to=email, reset_url=reset_url)

    return JSONResponse({
        "ok": True,
        "message": "If an account exists for that email, a reset link is on its way. Check your inbox (and spam folder).",
    })


@router.post("/api/auth/reset-password")
async def reset_password(request: Request):
    """Verify a password reset token and set a new password."""
    ip = get_client_ip(request)
    if rate_check(ip, "reset_password", 5, 900):
        return JSONResponse({"error": "Too many attempts. Please try again later."}, status_code=429)
    record_attempt(ip, "reset_password")

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    token    = (body.get("token") or "").strip()
    password = (body.get("new_password") or "").strip()

    if not token:
        return JSONResponse({"error": "Reset token is required."}, status_code=400)

    import re as _re
    pw_errors = []
    if len(password) < 8:            pw_errors.append("at least 8 characters")
    if not _re.search(r"[A-Z]", password): pw_errors.append("an uppercase letter (A–Z)")
    if not _re.search(r"[a-z]", password): pw_errors.append("a lowercase letter (a–z)")
    if not _re.search(r"[0-9]", password): pw_errors.append("a number (0–9)")
    if pw_errors:
        return JSONResponse({"error": "Password must include: " + ", ".join(pw_errors) + "."}, status_code=400)

    record = await get_password_reset_token(token)
    if not record:
        return JSONResponse({"error": "This reset link is invalid or has expired."}, status_code=400)

    hashed = _hash_password(password)
    await update_app_user_password(record["email"], hashed)
    await consume_password_reset_token(token)

    # Invalidate all existing tokens for this user — stolen tokens can't be reused
    user = await get_app_user_by_email(record["email"])
    if user:
        await _revoke_all_sessions(str(user["id"]))

    return JSONResponse({"ok": True, "message": "Password updated successfully. You can now log in."})


@router.get("/api/me")
async def get_me(request: Request):
    """
    Return the current user, their linked org, plan config, and usage stats.
    Called by the dashboard on every load.
    """
    user = await _require_user(request)
    user_id = str(user["id"])
    email = user["email"]

    # Orgs are linked by admin_user_id only. (Matching on email would let
    # anyone who registers an admin's address see that workspace.)
    org = await get_org_by_admin_user_id(user_id)

    # Check active promo trial on the user account
    trial_ends_at_raw = user.get("trial_ends_at")
    trial_active = False
    trial_ends_str = None
    if trial_ends_at_raw:
        try:
            from dateutil.parser import parse as _parse_dt
            _trial_end = _parse_dt(trial_ends_at_raw)
            if _trial_end.tzinfo is None:
                _trial_end = _trial_end.replace(tzinfo=timezone.utc)
            if _trial_end > datetime.now(timezone.utc):
                trial_active = True
                trial_ends_str = _trial_end.date().isoformat()
        except Exception:
            pass

    # Build response — trial overrides org plan when active
    if trial_active:
        plan_key = "trial"
    else:
        plan_key = (org.get("plan") or "sandbox") if org else "sandbox"
    plan_cfg = PLAN_CONFIG.get(plan_key, PLAN_CONFIG["sandbox"])

    org_data = None
    if org:
        user_count = await get_org_user_count(org["id"])
        monthly_commitments = await get_org_monthly_commitment_count(org["id"])
        org_data = {
            "id": str(org["id"]),
            "slack_team_id": org.get("slack_team_id", ""),
            "slack_team_name": org.get("slack_team_name", ""),
            "plan": plan_key,
            "plan_status": org.get("plan_status", "active"),
            "user_count": user_count,
            "user_limit": plan_cfg["user_limit"],
            "monthly_commitments": monthly_commitments,
            "monthly_limit": plan_cfg["monthly_commitment_limit"],
            "paid_seats": org.get("paid_seats"),
            "has_subscription": bool(org.get("subscription_id")),
        }

    return JSONResponse({
        "user": {
            "id": user_id,
            "email": email,
            "full_name": user.get("full_name", ""),
            "created_at": (user.get("created_at") or "")[:10],
            "email_verified": _is_verified(user),
        },
        "org": org_data,
        "plan": {
            "key": plan_key,
            "display_name": plan_cfg["display_name"],
            "price_display": plan_cfg["price_display"],
            "user_min": plan_cfg.get("user_min"),
            "calendar_blocking": plan_cfg["calendar_blocking"],
            "follow_ups": plan_cfg["follow_ups"],
            "integrity_scores": plan_cfg["integrity_scores"],
            "admin_dashboard": plan_cfg["admin_dashboard"],
            "trial_active": trial_active,
            "trial_ends": trial_ends_str,  # "YYYY-MM-DD" or null
        },
    })


@router.get("/api/workspace/members")
async def get_workspace_members(request: Request):
    """
    Return all tracked Slack members in the admin's org with their emails
    (fetched from Slack users.info), plus the org admin email.
    Only the workspace admin who installed the bot can call this.
    """
    import asyncio
    user = await _require_user(request)
    user_id = str(user["id"])
    email   = user["email"]

    org = await get_org_by_admin_user_id(user_id)
    if not org:
        return JSONResponse({"admin_email": None, "members": []})

    org_id    = str(org["id"])
    bot_token = org.get("bot_token", "")
    admin_email = org.get("admin_email", "") or email

    members_raw = await get_org_members(org_id)

    # Fetch Slack emails in parallel
    async def _slack_email(slack_uid: str) -> str:
        if not bot_token or not slack_uid:
            return ""
        try:
            from slack_sdk.web.async_client import AsyncWebClient
            sc = AsyncWebClient(token=bot_token)
            res = await sc.users_info(user=slack_uid)
            profile = (res.get("user") or {}).get("profile") or {}
            return profile.get("email", "")
        except Exception:
            return ""

    emails = await asyncio.gather(*[_slack_email(m["slack_user_id"]) for m in members_raw])

    members_out = []
    for m, em in zip(members_raw, emails):
        members_out.append({
            "slack_user_id":    m["slack_user_id"],
            "display_name":     m.get("display_name") or m["slack_user_id"],
            "email":            em,
            "calendar_connected": bool(m.get("calendar_connected")),
            "is_blocked":       bool(m.get("is_blocked_by_admin")),
        })

    return JSONResponse({"admin_email": admin_email, "members": members_out})


@router.post("/api/workspace/test-email")
async def workspace_test_email(request: Request):
    """
    Send a test delivery email to the given address.
    Caller must be the workspace admin.
    Returns {ok: true/false, detail: "..."}.
    """
    user = await _require_user(request)
    if (blocked := _require_verified(user)):
        return blocked
    user_id = str(user["id"])
    umail   = user["email"]

    # Only the admin of a connected workspace may use this, and only to
    # addresses that belong to that workspace — otherwise any free account
    # could use our mail domain to send to arbitrary people.
    org = await get_org_by_admin_user_id(user_id)
    if not org:
        return JSONResponse({"ok": False, "detail": "Only workspace admins can send test emails."}, status_code=403)

    if rate_check_key(user_id, "test_email", 10, 3600):
        return JSONResponse({"ok": False, "detail": "Too many test emails. Try again later."}, status_code=429)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "detail": "Invalid JSON"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"ok": False, "detail": "Invalid JSON"}, status_code=400)
    target = (body.get("email") or "").strip().lower()
    if not _EMAIL_RE.match(target):
        return JSONResponse({"ok": False, "detail": "Invalid email address."}, status_code=400)

    allowed = {umail.lower(), (org.get("admin_email") or "").lower()}
    if target not in allowed:
        allowed |= {e.lower() for e in await _workspace_member_emails(org) if e}
    if target not in allowed:
        return JSONResponse({"ok": False, "detail": "That address is not a member of your workspace."}, status_code=403)

    record_attempt_key(user_id, "test_email")

    ok = await send_test_delivery_email(to=target, sent_by=umail)
    if ok:
        return JSONResponse({"ok": True,  "detail": f"Test email sent to {target}."})
    return JSONResponse({"ok": False, "detail": "Email provider failed. Check Resend/Brevo config."}, status_code=502)


async def _workspace_member_emails(org: dict) -> list[str]:
    """Slack profile emails of an org's tracked members (used to scope test emails)."""
    import asyncio
    bot_token = org.get("bot_token", "")
    if not bot_token:
        return []
    members_raw = await get_org_members(str(org["id"]))
    from slack_sdk.web.async_client import AsyncWebClient
    sc = AsyncWebClient(token=bot_token)

    async def _one(uid: str) -> str:
        try:
            res = await sc.users_info(user=uid)
            return ((res.get("user") or {}).get("profile") or {}).get("email", "")
        except Exception:
            return ""

    return await asyncio.gather(*[_one(m["slack_user_id"]) for m in members_raw if m.get("slack_user_id")])


# ── Slack install link (server-generated, CSRF-safe OAuth state) ──────────────

_SLACK_SCOPES = (
    "app_mentions:read,channels:history,channels:read,chat:write,groups:history,"
    "groups:read,im:history,im:read,im:write,mpim:history,mpim:read,mpim:write,"
    "users:read,users:read.email,commands"
)


@router.get("/api/slack/install-url")
async def slack_install_url(request: Request):
    """
    Return an "Add to Slack" URL whose state is signed, expires in 10 minutes,
    and is bound to an HttpOnly cookie in this browser. /oauth/callback rejects
    any state that doesn't match the cookie, so a link generated by one person
    can't be used to install a workspace into their account from someone
    else's browser.
    """
    user = await _require_user(request)
    if (blocked := _require_verified(user)):
        return blocked
    if not settings.slack_client_id:
        return JSONResponse({"error": "Slack is not configured"}, status_code=503)
    nonce = _secrets.token_urlsafe(24)
    state = make_slack_install_state(str(user["id"]), nonce)
    url = "https://slack.com/oauth/v2/authorize?" + urlencode({
        "client_id": settings.slack_client_id,
        "scope": _SLACK_SCOPES,
        "redirect_uri": f"{settings.app_base_url}/oauth/callback",
        "state": state,
    })
    resp = JSONResponse({"url": url})
    resp.set_cookie(
        SLACK_STATE_COOKIE, nonce,
        max_age=600, httponly=True, samesite="lax",
        secure=settings.is_production, path="/oauth",
    )
    return resp


# ── Email verification ────────────────────────────────────────────────────────

async def _send_verification(user_id: str, email: str, full_name: str) -> None:
    token = make_email_verify_token(user_id, email)
    verify_url = f"{settings.app_base_url}/verify-email?token={token}"
    try:
        await send_verification_email(to=email, full_name=full_name, verify_url=verify_url)
    except Exception as exc:  # noqa: BLE001
        import logfire as _logfire
        _logfire.error("verification email failed", error=type(exc).__name__)


@router.get("/verify-email", include_in_schema=False)
async def verify_email(token: str = ""):
    """Landing page for the link in the verification email."""
    from fastapi.responses import RedirectResponse
    decoded = check_email_verify_token(token)
    if not decoded:
        return RedirectResponse(url="/app?verified=invalid", status_code=303)
    user_id, email = decoded
    user = await get_app_user_by_id(user_id)
    if not user or (user.get("email") or "").lower() != email.lower():
        return RedirectResponse(url="/app?verified=invalid", status_code=303)
    if user.get("email_verified") is False:
        if await set_app_user_email_verified(user_id, user["email"]):
            import asyncio
            asyncio.create_task(send_welcome_email(to=user["email"], full_name=user.get("full_name", "")))
    return RedirectResponse(url="/app?verified=1", status_code=303)


@router.post("/api/auth/resend-verification")
async def resend_verification(request: Request):
    user = await _require_user(request)
    if _is_verified(user):
        return JSONResponse({"ok": True, "already_verified": True})
    user_id = str(user["id"])
    if rate_check_key(user_id, "resend_verify", 3, 3600):
        return JSONResponse({"ok": False, "detail": "Too many requests. Try again in an hour."}, status_code=429)
    record_attempt_key(user_id, "resend_verify")
    await _send_verification(user_id, user["email"], user.get("full_name", ""))
    return JSONResponse({"ok": True})
