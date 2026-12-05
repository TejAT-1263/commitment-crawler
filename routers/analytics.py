"""
routers/analytics.py — Frontend engagement event collection.

POST /analytics/event   — receives scroll depth, CTA clicks, session duration
                          from the landing page JS tracker. Fire-and-forget.

GET  /api/stats          — returns public trust counters (commitments tracked,
                           active workspaces). Cached 5 min to avoid hammering
                           Supabase on every homepage load.

Events are stored in the analytics_events table (003_analytics.sql).
No auth required — session_id is an anonymous client-side UUID.
"""
import re
import time
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from db.client import log_analytics_event
from security import rate_check, record_attempt

router = APIRouter(tags=["analytics"])

# ── Stats cache ────────────────────────────────────────────────────────────────
# Simple in-process cache so homepage loads don't hammer Supabase.
_stats_cache: dict = {}
_STATS_TTL = 300  # 5 minutes


async def _fetch_stats() -> dict:
    """Query Supabase for public trust counters."""
    from db.client import _get_client
    try:
        client = _get_client()
        commitments_res = client.table("commitments").select("id", count="exact").execute()
        orgs_res = client.table("organizations").select("id", count="exact").execute()
        return {
            "commitments": commitments_res.count or 0,
            "workspaces": orgs_res.count or 0,
        }
    except Exception as exc:
        import logfire
        logfire.error("stats_fetch_failed", error=str(exc))
        return {"commitments": 0, "workspaces": 0}


@router.get("/api/stats", include_in_schema=False)
async def public_stats():
    """
    Public endpoint — returns live commitment + workspace counts for homepage counter.
    Cached 5 min. CORS not needed; fetched same-origin.
    """
    now = time.time()
    if _stats_cache.get("ts", 0) + _STATS_TTL < now:
        data = await _fetch_stats()
        _stats_cache["data"] = data
        _stats_cache["ts"] = now
    return JSONResponse(_stats_cache.get("data", {"commitments": 0, "workspaces": 0}))

# Allowed event types — reject anything else to prevent junk writes
_ALLOWED_EVENTS = {"scroll_depth", "cta_click", "session_end", "section_view"}
_BOT_UA_MARKERS = (
    "bot",
    "spider",
    "crawler",
    "headlesschrome",
    "lighthouse",
    "pagespeed",
    "pingdom",
    "applebot",
    "bingbot",
    "googlebot",
)

# Simple UUID-ish check (not strict — just prevents injection of huge strings)
_SESSION_RE = re.compile(r"^[a-zA-Z0-9_\-]{8,64}$")


def _looks_like_bot(ua: str) -> bool:
    ua_lower = ua.lower()
    return any(marker in ua_lower for marker in _BOT_UA_MARKERS)


@router.post("/analytics/event", include_in_schema=False)
async def track_event(request: Request):
    """
    Receives a single engagement event from the landing page.
    Silently drops malformed or rate-limited requests — never returns errors
    that could break the page JS.
    """
    from security import get_client_ip
    ip = get_client_ip(request)
    record_attempt(ip, "analytics")
    # Allow up to 120 events per IP per hour (generous — one heavy session is ~30 events)
    if rate_check(ip, "analytics", 120, 3600):
        return JSONResponse({"ok": False}, status_code=429)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"ok": False}, status_code=400)

    session_id  = str(body.get("session_id") or "").strip()
    event_type  = str(body.get("event_type") or "").strip()
    event_value = str(body.get("event_value") or "").strip()[:200]
    page        = str(body.get("page") or "/").strip()[:200]

    # Validate
    if not _SESSION_RE.match(session_id):
        return JSONResponse({"ok": False}, status_code=400)
    if event_type not in _ALLOWED_EVENTS:
        return JSONResponse({"ok": False}, status_code=400)

    referrer = request.headers.get("referer", "")[:500]
    ua       = request.headers.get("user-agent", "")[:300]
    if _looks_like_bot(ua):
        return JSONResponse({"ok": True})

    import asyncio
    asyncio.create_task(
        log_analytics_event(session_id, event_type, event_value, page, referrer, ua)
    )

    return JSONResponse({"ok": True})
