"""
routers/pages.py — Static HTML pages.

Public:  /privacy  /terms  /security  /support  /static/logo.svg
"""
import os
from fastapi import APIRouter
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse

router = APIRouter(tags=["pages"])

STATIC = os.path.join(os.path.dirname(__file__), "..", "static")


def _page(filename: str):
    path = os.path.join(STATIC, filename)
    if os.path.exists(path):
        return FileResponse(path, media_type="text/html")
    return HTMLResponse("<h1>Page not found</h1>", status_code=404)


@router.get("/static/logo.svg", include_in_schema=False)
async def logo():
    path = os.path.join(STATIC, "logo.svg")
    if os.path.exists(path):
        return FileResponse(path, media_type="image/svg+xml")
    return HTMLResponse("", status_code=404)

@router.get("/sitemap.xml", include_in_schema=False)
async def sitemap():
    return FileResponse(os.path.join(STATIC, "sitemap.xml"), media_type="application/xml")

@router.get("/robots.txt", include_in_schema=False)
async def robots():
    return FileResponse(os.path.join(STATIC, "robots.txt"), media_type="text/plain")

@router.get("/llms.txt", include_in_schema=False)
async def llms():
    return FileResponse(os.path.join(STATIC, "llms.txt"), media_type="text/plain")

@router.get("/.well-known/security.txt", include_in_schema=False)
async def well_known_security():
    return FileResponse(os.path.join(STATIC, "well-known-security.txt"), media_type="text/plain")

# ── Legal pages — always public ───────────────────────────────────────────────
@router.get("/privacy",  include_in_schema=False)
async def privacy():  return _page("privacy.html")

@router.get("/terms",    include_in_schema=False)
async def terms():    return _page("terms.html")

@router.get("/security", include_in_schema=False)
async def security(): return _page("security.html")

@router.get("/refund",   include_in_schema=False)
async def refund():   return _page("refund.html")

@router.get("/support",  include_in_schema=False)
async def support():  return _page("support.html")

# ── SEO / comparison pages ────────────────────────────────────────────────────
@router.get("/vs-slack-reminders", include_in_schema=False)
async def vs_slack(): return _page("vs-slack-reminders.html")

@router.get("/slack-promises-disappear", include_in_schema=False)
async def slack_promises(): return _page("slack-promises-disappear.html")

# ── About and changelog — serve actual pages ─────────────────────────────────
@router.get("/about",     include_in_schema=False)
async def about():     return _page("about.html")

@router.get("/changelog", include_in_schema=False)
async def changelog(): return _page("changelog.html")
