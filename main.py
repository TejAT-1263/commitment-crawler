"""
main.py — Commitment Crawler FastAPI entry point

Run locally:
  uvicorn main:app --reload --port 8000

Channels wired:
  Slack   → POST /webhooks/slack/events + /interact + /commands
  WhatsApp → POST /webhooks/whatsapp/events
  Gmail   → polled every 15 min by scheduler (no inbound webhook needed)

Multi-tenant:
  Each Slack workspace installs via GET /oauth/callback
  Employees connect Google Calendar via GET /connect-calendar
  Admin dashboard at GET /dashboard/{team_id}
"""
import logfire
from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse
from starlette.middleware.base import BaseHTTPMiddleware
from contextlib import asynccontextmanager
import os

from config import settings
from routers.health import router as health_router
from routers.slack import router as slack_router
from routers.whatsapp import router as whatsapp_router
from routers.gmail import router as gmail_router
from routers.oauth import router as oauth_router
from routers.pages import router as pages_router
from routers.waitlist import router as waitlist_router
from routers.admin import router as admin_router
from routers.auth_api import router as auth_router
from routers.billing import router as billing_router
from routers.analytics import router as analytics_router
from services.scheduler import start_scheduler, stop_scheduler


# ── Observability ──────────────────────────────────────────────────────────────
if settings.logfire_token:
    logfire.configure(token=settings.logfire_token)


# ── Lifespan ───────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    print("\n🚀 Commitment Crawler starting  [build: 2026-05-31-v20]")
    print(f"   Env           : {settings.app_env}")
    print(f"   Primary LLM   : {settings.active_llm_provider} ({settings.llm_base_url})")
    print(f"   Primary model : {settings.groq_model}")
    print(f"   Primary key   : {'✓ loaded' if settings.has_primary_llm_credentials else '✗ MISSING'}")
    if settings.primary_uses_openrouter:
        print(f"   OpenRouter    : ✓ primary active (fallbacks: {settings.fallback_model_list})")
    elif settings.openrouter_api_key:
        print(f"   OpenRouter    : ✓ backup active (router: {settings.openrouter_model})")
    else:
        print(f"   OpenRouter    : ✗ not configured (set OPENROUTER_API_KEY to enable)")
    if settings.together_api_key:
        print(f"   Together AI   : ✓ backup active (model: {settings.together_model})")
    else:
        print(f"   Together AI   : ✗ not configured (set TOGETHER_API_KEY to enable)")
    print(f"   Slack secret  : {'✓' if settings.slack_signing_secret else '✗ MISSING'}")
    print(f"   Slack token   : {'✓' if settings.slack_bot_token else '✗ MISSING'}")
    print(f"   Supabase URL  : {settings.supabase_url or '✗ MISSING'}")
    print(f"   Google OAuth  : {'✓' if settings.google_client_id else '✗ MISSING'}")
    print(f"   Paddle        : {'✓' if settings.paddle_webhook_secret else '✗ MISSING'}")
    _DEFAULT_JWT = "change-this-to-a-long-random-secret-in-production"
    jwt_ok     = settings.jwt_secret != _DEFAULT_JWT and len(settings.jwt_secret) >= 32
    admin_ok   = bool(settings.superadmin_email_set)
    print(f"   JWT secret    : {'✓ (custom)' if jwt_ok else '✗ USING DEFAULT'}")
    print(f"   Owner emails  : {'✓ ' + str(settings.superadmin_email_set) if admin_ok else '✗ NOT SET — /admin will be inaccessible'}")
    print(f"   BaseURL       : {settings.app_base_url}\n")

    if settings.is_production:
        # Hard blockers — app cannot function without these
        hard_missing = []
        if not jwt_ok:
            hard_missing.append("JWT_SECRET")
        if not settings.has_primary_llm_credentials:
            hard_missing.append("Primary LLM API key (LLM_API_KEY or provider-specific key)")
        if not settings.supabase_url or not settings.supabase_service_key:
            hard_missing.append("SUPABASE_URL / SUPABASE_SERVICE_KEY")
        # db/client.py silently stores Google OAuth tokens in PLAINTEXT when
        # ENCRYPTION_KEY is unset. /security and the homepage both state that
        # calendar tokens are encrypted at rest, so booting without this key
        # would make a published security claim false. Fail closed instead.
        if not settings.encryption_key:
            hard_missing.append("ENCRYPTION_KEY")
        # Without this, Slack webhook signatures could not be verified.
        if not settings.slack_signing_secret:
            hard_missing.append("SLACK_SIGNING_SECRET")
        if hard_missing:
            raise RuntimeError(
                f"🚨 Production startup blocked — missing or default secrets: {', '.join(hard_missing)}. "
                f"Set these as environment variables before deploying."
            )
        # Soft warnings — app starts but feature is degraded
        if not admin_ok:
            print("⚠️  SUPERADMIN_EMAILS not set (and no ADMIN_EMAILS fallback) — /admin login will reject everyone. Add it to the deployment environment.")

    start_scheduler()

    if settings.indexnow_auto_submit and settings.indexnow_key:
        from routers.pages import public_urls
        from services.indexnow import submit_urls
        import asyncio

        asyncio.create_task(submit_urls(public_urls()))

    yield

    stop_scheduler()

    # Release the shared LLM client connection pools.
    from services.extractor import aclose_client, aclose_openrouter_client, aclose_together_client
    await aclose_client()
    await aclose_openrouter_client()
    await aclose_together_client()

    print("👋 Commitment Crawler shut down cleanly")


# ── App ────────────────────────────────────────────────────────────────────────
app = FastAPI(
    title="Commitment Crawler AI",
    description=(
        "Headless middleware that extracts commitments from Slack, WhatsApp, and Gmail "
        "and secures them on your calendar."
    ),
    version="0.2.0",
    lifespan=lifespan,
)

if settings.logfire_token:
    logfire.instrument_fastapi(app, excluded_urls=["/health"])

_cors_origins = (
    [settings.app_base_url, "https://commitmentcrawler.com", "https://www.commitmentcrawler.com"]
    if settings.is_production
    else ["*"]
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)

# No 'unsafe-inline' for scripts: every page's JavaScript lives in /static/js
# and inline handlers are replaced by data-click/data-input (static/js/actions.js),
# so an injected <script> or onerror="…" will not run.
# (style-src keeps 'unsafe-inline' for the many inline style="" attributes;
# styles cannot execute code.)
_CSP = (
    "default-src 'self'; "
    "script-src 'self' https://cdn.jsdelivr.net https://*.paddle.com https://public.profitwell.com https://grow-or-die.com https://static.cloudflareinsights.com; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://*.paddle.com; "
    "font-src https://fonts.gstatic.com https://*.paddle.com; "
    "img-src 'self' data: https:; "
    "connect-src 'self' https://*.paddle.com https://public.profitwell.com https://checkout-service.paddle.com; "
    "frame-src https://*.paddle.com; "
    "frame-ancestors 'none'; "
    "object-src 'none'; "
    "base-uri 'self'; "
    "form-action 'self'"
)

class WWWRedirectMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        host = request.headers.get("host", "").split(":")[0]
        if host == "commitmentcrawler.com":
            url = str(request.url).replace("://commitmentcrawler.com", "://www.commitmentcrawler.com", 1)
            return RedirectResponse(url=url, status_code=301)
        return await call_next(request)

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"]       = "nosniff"
        response.headers["X-Frame-Options"]               = "DENY"
        response.headers["Referrer-Policy"]               = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"]            = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"]       = _CSP
        response.headers["Strict-Transport-Security"]     = "max-age=31536000; includeSubDomains"
        return response

class SameOriginWriteMiddleware:
    """
    CSRF defence for cookie-authenticated endpoints. Browser requests that
    change state (POST/PUT/PATCH/DELETE) under /api/ and /admin/ must come from
    our own pages. Browsers always send Origin (or Sec-Fetch-Site) on these
    requests, so a cross-site form or fetch is rejected. Server-to-server
    webhooks don't use cookies and are exempt.
    """

    _UNSAFE = {"POST", "PUT", "PATCH", "DELETE"}
    _PREFIXES = ("/api/", "/admin/")
    _EXEMPT = {"/api/billing/webhook"}

    def __init__(self, app):
        self.app = app
        from urllib.parse import urlparse
        allowed = {"https://commitmentcrawler.com", "https://www.commitmentcrawler.com"}
        base = urlparse(settings.app_base_url)
        if base.scheme and base.netloc:
            allowed.add(f"{base.scheme}://{base.netloc}")
        self.allowed = allowed

    def _host_origin(self, scope) -> str:
        headers = dict(scope.get("headers", []))
        host = headers.get(b"host", b"").decode("latin-1")
        proto = headers.get(b"x-forwarded-proto", scope.get("scheme", "http").encode()).decode("latin-1")
        return f"{proto.split(',')[0].strip()}://{host}" if host else ""

    async def __call__(self, scope, receive, send):
        if (
            scope["type"] == "http"
            and scope.get("method") in self._UNSAFE
            and scope.get("path", "").startswith(self._PREFIXES)
            and scope.get("path") not in self._EXEMPT
        ):
            headers = dict(scope.get("headers", []))
            origin = headers.get(b"origin", b"").decode("latin-1")
            fetch_site = headers.get(b"sec-fetch-site", b"").decode("latin-1")
            if origin:
                ok = origin in self.allowed or origin == self._host_origin(scope)
            elif fetch_site:
                ok = fetch_site in ("same-origin", "none")
            else:
                ok = True   # non-browser client: no ambient cookies to abuse
            if not ok:
                from fastapi.responses import JSONResponse as _JR
                return await _JR({"error": "Cross-site request blocked"}, status_code=403)(scope, receive, send)
        return await self.app(scope, receive, send)


_MAX_BODY_BYTES = 1_048_576  # 1 MB


class BodySizeLimitMiddleware:
    """
    Pure-ASGI body limit. Checks Content-Length up front AND counts the bytes
    actually received, so chunked uploads (no Content-Length) can't bypass it,
    and a malformed Content-Length returns 400 instead of crashing.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        from fastapi.responses import JSONResponse as _JR

        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    too_big = int(value) > _MAX_BODY_BYTES
                except ValueError:
                    return await _JR({"error": "Invalid Content-Length"}, status_code=400)(scope, receive, send)
                if too_big:
                    return await _JR({"error": "Request body too large"}, status_code=413)(scope, receive, send)

        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > _MAX_BODY_BYTES:
                    raise _BodyTooLarge()
            return message

        response_started = False

        async def tracking_send(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _BodyTooLarge:
            if not response_started:
                await _JR({"error": "Request body too large"}, status_code=413)(scope, receive, send)


class _BodyTooLarge(Exception):
    pass

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(SameOriginWriteMiddleware)
app.add_middleware(BodySizeLimitMiddleware)
app.add_middleware(WWWRedirectMiddleware)

# ── Routers ────────────────────────────────────────────────────────────────────
app.include_router(health_router)
app.include_router(auth_router)                               # /auth, /app, /api/auth/*, /api/me
app.include_router(billing_router)                            # /api/billing/*
app.include_router(pages_router)                              # /privacy, /terms, /about, /security, /changelog
app.include_router(waitlist_router)                           # /waitlist, /admin/waitlist
app.include_router(admin_router)                              # /admin
app.include_router(analytics_router)                          # /analytics/event
app.include_router(oauth_router)                              # /oauth/callback, /connect-*, /dashboard
app.include_router(slack_router,     prefix="/webhooks/slack")    # /events, /interact, /commands
app.include_router(whatsapp_router,  prefix="/webhooks/whatsapp") # /events
app.include_router(gmail_router)                              # /connect-gmail, /connect-gmail/callback

# ── Static files + page routing ───────────────────────────────────────────────
static_dir = os.path.join(os.path.dirname(__file__), "static")
if os.path.isdir(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    @app.get("/", include_in_schema=False)
    async def landing_page(request: Request):
        from db.client import log_page_view
        import asyncio
        ref = request.headers.get("referer", "")
        ua  = request.headers.get("user-agent", "")
        asyncio.create_task(log_page_view("/", ref, ua))
        return FileResponse(os.path.join(static_dir, "index.html"))

    @app.get("/ads.txt", include_in_schema=False)
    async def ads_txt():
        from fastapi.responses import Response
        return Response(
            content="google.com, pub-9993044037444900, DIRECT, f08c47fec0942fa0",
            media_type="text/plain"
        )

    @app.get("/d0ae673c5fc2b12dbc4203ff8856daf4.txt", include_in_schema=False)
    async def indexnow_key():
        from fastapi.responses import Response
        return Response(
            content="d0ae673c5fc2b12dbc4203ff8856daf4",
            media_type="text/plain"
        )

    @app.get("/product", include_in_schema=False)
    async def product_redirect():
        return RedirectResponse("/", status_code=301)
