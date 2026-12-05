"""
tests/test_security_hardening.py — Regression tests for the December 2026
security fixes. No network or database access: DB calls are monkeypatched.
"""
import hashlib
import hmac
import time

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


# ── Client IP ────────────────────────────────────────────────────────────────

class _Req:
    def __init__(self, headers=None, host="10.0.0.1"):
        self.headers = headers or {}
        self.client = type("C", (), {"host": host})()


def test_client_ip_uses_rightmost_forwarded_entry():
    from security import get_client_ip
    req = _Req({"x-forwarded-for": "6.6.6.6, 203.0.113.9"})
    assert get_client_ip(req) == "203.0.113.9"


def test_client_ip_falls_back_to_socket():
    from security import get_client_ip
    assert get_client_ip(_Req()) == "10.0.0.1"


# ── Slack install state ──────────────────────────────────────────────────────

def test_slack_state_roundtrip_and_binding():
    from security import make_slack_install_state, verify_slack_install_state
    state = make_slack_install_state("user-1", "nonce-abc")
    assert verify_slack_install_state(state, "nonce-abc") == "user-1"
    # Wrong browser (cookie nonce mismatch) is rejected
    assert verify_slack_install_state(state, "other-nonce") is None
    assert verify_slack_install_state(state, "") is None
    # Bare user id (the old format) is rejected
    assert verify_slack_install_state("user-1", "nonce-abc") is None


def test_slack_state_tamper_rejected():
    import base64
    from security import make_slack_install_state, verify_slack_install_state
    state = make_slack_install_state("user-1", "n")
    raw = base64.urlsafe_b64decode(state + "=" * (-len(state) % 4)).decode()
    forged = raw.replace("user-1", "user-2")
    forged_b64 = base64.urlsafe_b64encode(forged.encode()).decode().rstrip("=")
    assert verify_slack_install_state(forged_b64, "n") is None


def test_calendar_token_is_not_a_valid_slack_state():
    from security import make_calendar_token, verify_slack_install_state
    assert verify_slack_install_state(make_calendar_token("u", "t"), "t") is None


# ── Token invalidation ───────────────────────────────────────────────────────

def test_persisted_cutoff_revokes_older_tokens():
    from security import is_token_invalidated
    now = time.time()
    assert is_token_invalidated("someone-new", now - 100, persisted_cutoff=now - 50)
    assert not is_token_invalidated("someone-new-2", now, persisted_cutoff=now - 50)


# ── Webhook signatures ───────────────────────────────────────────────────────

def test_slack_signature_rejects_empty_secret(monkeypatch):
    from routers import slack as slack_router
    monkeypatch.setattr(slack_router.settings, "slack_signing_secret", "")
    ts = str(int(time.time()))
    body = b"payload"
    sig = "v0=" + hmac.new(b"", f"v0:{ts}:payload".encode(), hashlib.sha256).hexdigest()
    assert slack_router._verify_slack_signature(body, ts, sig) is False


def test_slack_signature_bad_timestamp_is_false_not_crash():
    from routers import slack as slack_router
    assert slack_router._verify_slack_signature(b"x", "", "v0=abc") is False
    assert slack_router._verify_slack_signature(b"x", "notanumber", "v0=abc") is False


def test_whatsapp_signature_rejects_empty_secret(monkeypatch):
    from routers import whatsapp as wa
    monkeypatch.setattr(wa.settings, "whatsapp_app_secret", "")
    body = b"{}"
    sig = "sha256=" + hmac.new(b"", body, hashlib.sha256).hexdigest()
    assert wa._verify_whatsapp_signature(body, sig) is False


def _paddle_sig(secret: str, ts: int, body: bytes) -> str:
    h1 = hmac.new(secret.encode(), f"{ts}:{body.decode()}".encode(), hashlib.sha256).hexdigest()
    return f"ts={ts};h1={h1}"


def test_paddle_signature_fresh_ok_stale_rejected(monkeypatch):
    from routers import billing
    monkeypatch.setattr(billing.settings, "paddle_webhook_secret", "whsec")
    body = b'{"event_type":"x"}'
    assert billing._verify_paddle_signature(body, _paddle_sig("whsec", int(time.time()), body))
    stale = int(time.time()) - 3600
    assert not billing._verify_paddle_signature(body, _paddle_sig("whsec", stale, body))


# ── CSV formula injection ────────────────────────────────────────────────────

def test_csv_cell_neutralises_formulas():
    from routers.waitlist import _csv_cell
    assert _csv_cell("=HYPERLINK(\"x\")") == '"\'=HYPERLINK(""x"")"'
    assert _csv_cell("a@b.com") == '"a@b.com"'


# ── Debug endpoints require admin ────────────────────────────────────────────

@pytest.fixture
def health_client():
    from routers.health import router
    app = FastAPI()
    app.include_router(router)
    return TestClient(app)


@pytest.mark.parametrize("path", [
    # old public URLs are gone
    "/health/email-test?to=victim@example.com",
    "/health/pipeline-test?msg=hello",
    "/health/email-preview",
    "/health/extraction-stats",
    # new URLs need the admin cookie
    "/admin/debug/email-test?to=victim@example.com",
    "/admin/debug/pipeline-test?msg=hello",
    "/admin/debug/email-preview",
    "/admin/debug/extraction-stats",
])
def test_debug_endpoints_hidden_without_admin(health_client, path):
    assert health_client.get(path).status_code == 404


def test_plain_health_still_public(health_client):
    assert health_client.get("/health").status_code == 200


# ── Body size limit ──────────────────────────────────────────────────────────

@pytest.fixture
def limited_client():
    from main import BodySizeLimitMiddleware
    from fastapi import Request
    app = FastAPI()

    @app.post("/echo")
    async def echo(request: Request):
        return {"n": len(await request.body())}

    app.add_middleware(BodySizeLimitMiddleware)
    return TestClient(app)


def test_body_limit_content_length(limited_client):
    assert limited_client.post("/echo", content=b"x" * 2_000_000).status_code == 413


def test_body_limit_chunked(limited_client):
    def gen():
        for _ in range(3):
            yield b"x" * 600_000
    assert limited_client.post("/echo", content=gen()).status_code == 413


def test_body_limit_bad_content_length(limited_client):
    r = limited_client.post("/echo", content=b"hi", headers={"content-length": "abc"})
    assert r.status_code in (400, 413)


def test_body_limit_small_ok(limited_client):
    r = limited_client.post("/echo", content=b"hello")
    assert r.status_code == 200 and r.json() == {"n": 5}


# ── Auth API ─────────────────────────────────────────────────────────────────

@pytest.fixture
def auth_client(monkeypatch):
    from routers import auth_api
    app = FastAPI()
    app.include_router(auth_api.router)
    sent = []

    async def fake_get_user_by_email(email):
        return {"id": "u1", "email": email} if email == "real@example.com" else None

    async def fake_create_token(email):
        return "tok"

    async def fake_send(to, reset_url):
        sent.append(to)

    monkeypatch.setattr(auth_api, "get_app_user_by_email", fake_get_user_by_email)
    monkeypatch.setattr(auth_api, "create_password_reset_token", fake_create_token)
    monkeypatch.setattr(auth_api, "send_password_reset_email", fake_send)
    return TestClient(app), sent, auth_api


def test_forgot_password_same_response_for_unknown_email(auth_client):
    client, sent, _ = auth_client
    r1 = client.post("/api/auth/forgot-password", json={"email": "real@example.com"},
                     headers={"x-forwarded-for": "198.51.100.1"})
    r2 = client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"},
                     headers={"x-forwarded-for": "198.51.100.2"})
    assert r1.status_code == r2.status_code == 200
    assert r1.json() == r2.json()
    assert sent == ["real@example.com"]


def test_jwt_roundtrip_and_tamper(auth_client):
    _, _, auth_api = auth_client
    from fastapi import HTTPException
    tok = auth_api._create_token("u1", "a@b.com")
    assert auth_api._decode_token(tok)["sub"] == "u1"
    with pytest.raises(HTTPException):
        auth_api._decode_token(tok[:-2] + ("AA" if not tok.endswith("AA") else "BB"))
    import jwt as pyjwt
    none_tok = pyjwt.encode({"sub": "u1", "exp": int(time.time()) + 60, "iat": int(time.time())},
                            key="", algorithm="none")
    with pytest.raises(HTTPException):
        auth_api._decode_token(none_tok)


def test_test_email_requires_workspace_admin(auth_client, monkeypatch):
    client, _, auth_api = auth_client

    async def fake_require_user(authorization):
        return {"id": "u1", "email": "a@b.com"}

    async def no_org(uid):
        return None

    monkeypatch.setattr(auth_api, "_require_user", fake_require_user)
    monkeypatch.setattr(auth_api, "get_org_by_admin_user_id", no_org)
    r = client.post("/api/workspace/test-email", json={"email": "victim@example.com"},
                    headers={"Authorization": "Bearer x"})
    assert r.status_code == 403


def test_test_email_rejects_non_member_address(auth_client, monkeypatch):
    client, _, auth_api = auth_client
    sent = []

    async def fake_require_user(authorization):
        return {"id": "u2", "email": "admin@corp.com"}

    async def org(uid):
        return {"id": "o1", "admin_email": "admin@corp.com", "bot_token": ""}

    async def fake_send(to, sent_by):
        sent.append(to)
        return True

    monkeypatch.setattr(auth_api, "_require_user", fake_require_user)
    monkeypatch.setattr(auth_api, "get_org_by_admin_user_id", org)
    monkeypatch.setattr(auth_api, "send_test_delivery_email", fake_send)
    r = client.post("/api/workspace/test-email", json={"email": "random@spam.com"},
                    headers={"Authorization": "Bearer x"})
    assert r.status_code == 403 and sent == []
    r = client.post("/api/workspace/test-email", json={"email": "admin@corp.com"},
                    headers={"Authorization": "Bearer x"})
    assert r.status_code == 200 and sent == ["admin@corp.com"]


def test_slack_install_url_sets_bound_cookie(auth_client, monkeypatch):
    client, _, auth_api = auth_client
    from security import verify_slack_install_state, SLACK_STATE_COOKIE
    from urllib.parse import urlparse, parse_qs

    async def fake_require_user(authorization):
        return {"id": "u9", "email": "a@b.com"}

    monkeypatch.setattr(auth_api, "_require_user", fake_require_user)
    monkeypatch.setattr(auth_api.settings, "slack_client_id", "cid")
    r = client.get("/api/slack/install-url", headers={"Authorization": "Bearer x"})
    assert r.status_code == 200
    state = parse_qs(urlparse(r.json()["url"]).query)["state"][0]
    nonce = r.cookies.get(SLACK_STATE_COOKIE)
    assert nonce and verify_slack_install_state(state, nonce) == "u9"


# ── OAuth callbacks reject forged state ──────────────────────────────────────

def test_slack_callback_rejects_bare_uuid_state():
    from routers.oauth import router
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    r = c.get("/oauth/callback?code=abc&state=123e4567-e89b-12d3-a456-426614174000")
    assert r.status_code == 401


def test_gmail_callback_rejects_unsigned_state():
    from routers.gmail import router
    app = FastAPI()
    app.include_router(router)
    c = TestClient(app)
    r = c.get("/connect-gmail/callback?code=abc&state=U123|T456")
    assert r.status_code == 403


def test_debug_endpoint_works_with_admin_cookie(health_client, monkeypatch):
    from routers import admin
    monkeypatch.setattr(admin.settings, "superadmin_emails", "owner@example.com")
    cookie = admin._make_session_value("owner@example.com")
    r = health_client.get("/admin/debug/extraction-stats",
                          headers={"cookie": f"{admin._ADMIN_COOKIE}={cookie}"})
    assert r.status_code == 200


# ── Session cookie auth ──────────────────────────────────────────────────────

def _login_client(monkeypatch, user_extra=None):
    from routers import auth_api
    app = FastAPI()
    app.include_router(auth_api.router)
    hashed = auth_api._hash_password("Correct-horse1")
    user = {"id": "u1", "email": "a@b.com", "full_name": "A", "hashed_password": hashed}
    user.update(user_extra or {})

    async def by_email(email):
        return user if email == "a@b.com" else None

    async def by_id(uid):
        return user if uid == "u1" else None

    async def noop(*a, **k):
        return None

    async def no_org(uid):
        return None

    monkeypatch.setattr(auth_api, "get_app_user_by_email", by_email)
    monkeypatch.setattr(auth_api, "get_app_user_by_id", by_id)
    monkeypatch.setattr(auth_api, "touch_app_user_login", noop)
    monkeypatch.setattr(auth_api, "get_org_by_admin_user_id", no_org)
    return TestClient(app), auth_api


def test_login_sets_httponly_cookie_and_no_token_in_body(monkeypatch):
    client, auth_api = _login_client(monkeypatch)
    r = client.post("/api/auth/login", json={"email": "a@b.com", "password": "Correct-horse1"},
                    headers={"x-forwarded-for": "198.51.100.10"})
    assert r.status_code == 200
    assert "token" not in r.json()
    set_cookie = r.headers.get("set-cookie", "")
    assert auth_api.SESSION_COOKIE in set_cookie
    assert "httponly" in set_cookie.lower()
    assert "samesite=lax" in set_cookie.lower()


def test_me_works_with_cookie_and_rejects_bearer(monkeypatch):
    client, auth_api = _login_client(monkeypatch)
    token = auth_api._create_token("u1", "a@b.com")
    # Bearer header alone is no longer accepted (tokens never live in JS now)
    assert TestClient(client.app).get("/api/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    c2 = TestClient(client.app, cookies={auth_api.SESSION_COOKIE: token})
    r = c2.get("/api/me")
    assert r.status_code == 200 and r.json()["user"]["email"] == "a@b.com"


def test_legacy_token_exchange_sets_cookie(monkeypatch):
    client, auth_api = _login_client(monkeypatch)
    token = auth_api._create_token("u1", "a@b.com")
    r = client.post("/api/auth/session", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    assert auth_api.SESSION_COOKIE in r.headers.get("set-cookie", "")


def test_logout_clears_cookie(monkeypatch):
    client, auth_api = _login_client(monkeypatch)
    import routers.auth_api as aa

    async def noop(*a, **k):
        return True

    monkeypatch.setattr(aa, "set_app_user_tokens_invalid_before", noop)
    token = auth_api._create_token("u1", "a@b.com")
    c2 = TestClient(client.app, cookies={auth_api.SESSION_COOKIE: token})
    r = c2.post("/api/auth/logout")
    assert r.status_code == 200
    assert 'cc_session=""' in r.headers.get("set-cookie", "") or "Max-Age=0" in r.headers.get("set-cookie", "")


def test_session_lifetime_is_seven_days():
    from config import Settings
    assert Settings(_env_file=None).jwt_expiry_days == 7


# ── Email verification ───────────────────────────────────────────────────────

def test_email_verify_token_roundtrip_and_purpose():
    from security import make_email_verify_token, check_email_verify_token, make_slack_install_state
    t = make_email_verify_token("u1", "a@b.com")
    assert check_email_verify_token(t) == ("u1", "a@b.com")
    assert check_email_verify_token(make_slack_install_state("u1", "n")) is None
    assert check_email_verify_token("garbage") is None


def test_unverified_user_cannot_get_slack_install_url(monkeypatch):
    client, auth_api = _login_client(monkeypatch, {"email_verified": False})
    monkeypatch.setattr(auth_api.settings, "slack_client_id", "cid")
    token = auth_api._create_token("u1", "a@b.com")
    c2 = TestClient(client.app, cookies={auth_api.SESSION_COOKIE: token})
    r = c2.get("/api/slack/install-url")
    assert r.status_code == 403 and r.json()["error"] == "verify_email"


def test_legacy_user_without_column_counts_as_verified():
    from routers.auth_api import _is_verified
    assert _is_verified({"id": "x"}) is True
    assert _is_verified({"email_verified": True}) is True
    assert _is_verified({"email_verified": False}) is False


def test_verify_email_link_marks_verified(monkeypatch):
    client, auth_api = _login_client(monkeypatch, {"email_verified": False})
    calls = []

    async def mark(uid, email):
        calls.append((uid, email))
        return True

    async def noop(*a, **k):
        return True

    monkeypatch.setattr(auth_api, "set_app_user_email_verified", mark)
    monkeypatch.setattr(auth_api, "send_welcome_email", noop)
    from security import make_email_verify_token
    r = client.get("/verify-email?token=" + make_email_verify_token("u1", "a@b.com"), follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("verified=1")
    assert calls == [("u1", "a@b.com")]
    r = client.get("/verify-email?token=bad", follow_redirects=False)
    assert r.headers["location"].endswith("verified=invalid")


def test_emails_escape_user_controlled_names():
    import asyncio
    from services import emailer
    sent = {}

    async def fake_send(to, subject, html):
        sent["html"] = html
        return True

    orig = emailer.send_email
    emailer.send_email = fake_send
    try:
        asyncio.run(emailer.send_welcome_email("v@x.com", '<a href="https://evil">Click</a>'))
        assert '<a href="https://evil">' not in sent["html"]
        asyncio.run(emailer.send_verification_email("v@x.com", "<script>x</script>", "https://ok"))
        assert "<script>x</script>" not in sent["html"]
    finally:
        emailer.send_email = orig


# ── Cross-site write protection ──────────────────────────────────────────────

@pytest.fixture
def origin_client():
    from main import SameOriginWriteMiddleware
    app = FastAPI()

    @app.post("/api/thing")
    async def thing():
        return {"ok": True}

    @app.post("/api/billing/webhook")
    async def hook():
        return {"ok": True}

    app.add_middleware(SameOriginWriteMiddleware)
    return TestClient(app, base_url="https://www.commitmentcrawler.com")


def test_cross_site_post_blocked(origin_client):
    assert origin_client.post("/api/thing", headers={"origin": "https://evil.example"}).status_code == 403
    assert origin_client.post("/api/thing", headers={"sec-fetch-site": "cross-site"}).status_code == 403


def test_same_site_post_allowed(origin_client):
    assert origin_client.post("/api/thing", headers={"origin": "https://www.commitmentcrawler.com"}).status_code == 200
    assert origin_client.post("/api/thing", headers={"sec-fetch-site": "same-origin"}).status_code == 200


def test_webhook_exempt_from_origin_check(origin_client):
    assert origin_client.post("/api/billing/webhook", headers={"origin": "https://paddle.com"}).status_code == 200


# ── CSP: no inline JavaScript anywhere ───────────────────────────────────────

def test_csp_has_no_unsafe_inline_scripts():
    import main
    script_src = [d for d in main._CSP.split(";") if d.strip().startswith("script-src")][0]
    assert "'unsafe-inline'" not in script_src
    assert "'unsafe-eval'" not in script_src
    assert "object-src 'none'" in main._CSP


def test_no_inline_scripts_or_handlers_in_pages():
    """Regression guard: inline JS would be blocked by the CSP (and is an XSS risk)."""
    import glob
    import re
    inline_script = re.compile(r"<script(?![^>]*\bsrc=)(?![^>]*application/(ld\+)?json)[^>]*>\s*\S", re.I)
    handler = re.compile(r"""<[a-z][^>]*\son[a-z]+\s*=\s*["']""", re.I)
    offenders = []
    files = glob.glob("static/**/*.html", recursive=True) + glob.glob("routers/*.py")
    for f in files:
        text = open(f, encoding="utf-8", errors="ignore").read()
        if inline_script.search(text) or handler.search(text):
            offenders.append(f)
    for f in glob.glob("static/js/*.js"):
        text = open(f, encoding="utf-8").read()
        if handler.search(text):
            offenders.append(f)
    assert offenders == []


def test_login_right_after_logout_is_valid(monkeypatch):
    """Revocation cutoff must not catch a token issued after it in the same second."""
    import time as _t
    from security import invalidate_user_tokens, is_token_invalidated
    from routers.auth_api import _create_token, _decode_token, _issued_at
    invalidate_user_tokens("same-second-user")
    _t.sleep(0.005)
    payload = _decode_token(_create_token("same-second-user", "a@b.com"))
    assert not is_token_invalidated("same-second-user", _issued_at(payload))
