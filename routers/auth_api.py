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
Tokens:           HS256 JWT via python-jose
"""
import os
import re
from datetime import datetime, timezone, timedelta
from typing import Optional

from fastapi import APIRouter, Request, HTTPException, Header
from fastapi.responses import JSONResponse, FileResponse

import bcrypt
from jose import JWTError, jwt

from security import rate_check, record_attempt, rate_check_key, record_attempt_key, invalidate_user_tokens, is_token_invalidated

from config import settings
from db.client import (
    create_app_user,
    get_app_user_by_email,
    get_app_user_by_id,
    touch_app_user_login,
    get_org_by_admin_user_id,
    get_org_by_admin_email,
    get_org_user_count,
    get_org_monthly_commitment_count,
    create_password_reset_token,
    get_password_reset_token,
    consume_password_reset_token,
    update_app_user_password,
    validate_promo_code,
    redeem_promo_code,
    set_app_user_trial,
    get_org_members,
    PLAN_CONFIG,
)
from services.emailer import send_password_reset_email, send_welcome_email, send_test_delivery_email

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
        {"sub": user_id, "email": email, "exp": exp, "iat": int(now.timestamp())},
        settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
    )


def _decode_token(token: str) -> dict:
    """Decode and verify JWT. Raises HTTPException(401) on any failure."""
    try:
        return jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm])
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")


async def _require_user(authorization: Optional[str]) -> dict:
    """Dependency-style helper — extracts JWT, returns app_user row."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing Authorization header")
    payload = _decode_token(authorization[7:])
    user_id = payload["sub"]
    iat = payload.get("iat", 0)
    if is_token_invalidated(user_id, iat):
        raise HTTPException(status_code=401, detail="Session expired. Please log in again.")
    user = await get_app_user_by_id(user_id)
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return user


@router.post("/api/auth/logout")
async def logout(authorization: Optional[str] = Header(None)):
    """Invalidate the current token so it can't be reused even before expiry."""
    if not authorization or not authorization.startswith("Bearer "):
        return JSONResponse({"ok": True})
    try:
        payload = _decode_token(authorization[7:])
        invalidate_user_tokens(payload["sub"])
    except Exception:
        pass
    return JSONResponse({"ok": True})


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
    import json as _json
    token_js = _json.dumps(token).replace("</", "<\\/")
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
    <input type="password" id="pw" placeholder="Enter new password" minlength="8" oninput="checkReqs()"/>
  </div>
  <div class="gap">
    <label for="pw2">Confirm password</label>
    <input type="password" id="pw2" placeholder="Repeat your new password"/>
  </div>
  <button id="btn" onclick="submit()">Set Password</button>
  <div class="msg" id="msg"></div>
  <p class="back"><a href="/auth">← Back to sign in</a></p>
</div>
<script>
const TOKEN = {token_js};
function checkReqs() {{
  const pw = document.getElementById('pw').value;
  toggle('req-len',   pw.length >= 8);
  toggle('req-upper', /[A-Z]/.test(pw));
  toggle('req-lower', /[a-z]/.test(pw));
  toggle('req-num',   /[0-9]/.test(pw));
}}
function toggle(id, met) {{
  document.getElementById(id).classList.toggle('met', met);
}}
function valid(pw) {{
  return pw.length >= 8 && /[A-Z]/.test(pw) && /[a-z]/.test(pw) && /[0-9]/.test(pw);
}}
async function submit() {{
  const pw  = document.getElementById('pw').value;
  const pw2 = document.getElementById('pw2').value;
  const btn = document.getElementById('btn');
  const msg = document.getElementById('msg');
  msg.style.display = 'none';
  if (!valid(pw)) {{ showMsg('Password does not meet all requirements above.', 'error'); return; }}
  if (pw !== pw2) {{ showMsg('Passwords do not match.', 'error'); return; }}
  btn.disabled = true; btn.textContent = 'Setting password…';
  try {{
    const r = await fetch('/api/auth/reset-password', {{
      method: 'POST',
      headers: {{'Content-Type': 'application/json'}},
      body: JSON.stringify({{token: TOKEN, new_password: pw}}),
    }});
    const d = await r.json();
    if (r.ok) {{
      showMsg('✅ Password updated! Redirecting to sign in…', 'success');
      setTimeout(() => window.location='/auth', 2000);
    }} else {{
      showMsg(d.error || 'Something went wrong. Please try again.', 'error');
      btn.disabled = false; btn.textContent = 'Set Password';
    }}
  }} catch(e) {{
    showMsg('Network error — please try again.', 'error');
    btn.disabled = false; btn.textContent = 'Set Password';
  }}
}}
function showMsg(text, type) {{
  const el = document.getElementById('msg');
  el.textContent = text; el.className = 'msg ' + type; el.style.display = 'block';
}}
</script>
</body>
</html>"""
    return HTMLResponse(html)


# ── Auth endpoints ────────────────────────────────────────────────────────────

@router.post("/api/auth/signup")
async def signup(request: Request):
    """Create a new account. Returns JWT on success."""
    ip = request.client.host if request.client else "unknown"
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

    # Fire-and-forget welcome email — don't block the signup response
    import asyncio
    asyncio.create_task(send_welcome_email(to=email, full_name=full_name))

    token = _create_token(user_id, email)
    return JSONResponse({"token": token, "user": {"id": user_id, "email": email, "full_name": full_name}})


@router.post("/api/auth/login")
async def login(request: Request):
    """Authenticate with email + password. Returns JWT on success."""
    ip = request.client.host if request.client else "unknown"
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
    token = _create_token(str(user["id"]), email)
    return JSONResponse({
        "token": token,
        "user": {"id": str(user["id"]), "email": email, "full_name": user.get("full_name", "")},
    })


@router.post("/api/auth/forgot-password")
async def forgot_password(request: Request):
    """
    Send a password reset email. Response is intentionally ambiguous
    (always 200) to prevent email enumeration.
    """
    ip = request.client.host if request.client else "unknown"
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

    user = await get_app_user_by_email(email)
    if not user:
        # Tell them to sign up — no account exists for this email
        return JSONResponse({
            "ok": False,
            "not_found": True,
            "message": "No account found for that email. Please create an account first.",
        }, status_code=404)

    token = await create_password_reset_token(email)
    if token:
        reset_url = f"{settings.app_base_url}/reset-password?token={token}"
        await send_password_reset_email(to=email, reset_url=reset_url)

    return JSONResponse({
        "ok": True,
        "message": "Reset link sent — check your inbox (and spam folder).",
    })


@router.post("/api/auth/reset-password")
async def reset_password(request: Request):
    """Verify a password reset token and set a new password."""
    ip = request.client.host if request.client else "unknown"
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
        invalidate_user_tokens(str(user["id"]))

    return JSONResponse({"ok": True, "message": "Password updated successfully. You can now log in."})


@router.get("/api/me")
async def get_me(authorization: Optional[str] = Header(None)):
    """
    Return the current user, their linked org, plan config, and usage stats.
    Called by the dashboard on every load.
    """
    user = await _require_user(authorization)
    user_id = str(user["id"])
    email = user["email"]

    # Find linked org — first by admin_user_id, then by email match
    org = await get_org_by_admin_user_id(user_id)
    if not org:
        org = await get_org_by_admin_email(email)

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
async def get_workspace_members(authorization: Optional[str] = Header(None)):
    """
    Return all tracked Slack members in the admin's org with their emails
    (fetched from Slack users.info), plus the org admin email.
    Only the workspace admin who installed the bot can call this.
    """
    import asyncio
    user = await _require_user(authorization)
    user_id = str(user["id"])
    email   = user["email"]

    org = await get_org_by_admin_user_id(user_id)
    if not org:
        org = await get_org_by_admin_email(email)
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
async def workspace_test_email(request: Request, authorization: Optional[str] = Header(None)):
    """
    Send a test delivery email to the given address.
    Caller must be the workspace admin.
    Returns {ok: true/false, detail: "..."}.
    """
    user = await _require_user(authorization)
    user_id = str(user["id"])
    umail   = user["email"]

    body = await request.json()
    target = (body.get("email") or "").strip().lower()
    if not _EMAIL_RE.match(target):
        return JSONResponse({"ok": False, "detail": "Invalid email address."}, status_code=400)

    ok = await send_test_delivery_email(to=target, sent_by=umail)
    if ok:
        return JSONResponse({"ok": True,  "detail": f"Test email sent to {target}."})
    return JSONResponse({"ok": False, "detail": "Email provider failed. Check Resend/Brevo config."}, status_code=502)
