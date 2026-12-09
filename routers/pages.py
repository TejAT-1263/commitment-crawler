"""
routers/pages.py — Static HTML pages.

Public:  /privacy  /subprocessors  /terms  /security  /support
         /slack-admin-review  /team-member-guide
Assets:  /static/logo.svg  /favicon.ico  /apple-touch-icon.png  /robots.txt
         /.well-known/security.txt
"""
import os
from fastapi import APIRouter
from fastapi.responses import FileResponse, HTMLResponse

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


@router.get("/robots.txt", include_in_schema=False)
async def robots():
    return FileResponse(os.path.join(STATIC, "robots.txt"), media_type="text/plain")


# ── Root icon paths ───────────────────────────────────────────────────────────
# Browsers request /favicon.ico at the domain root regardless of what
# <link rel="icon"> says, so serve it from the root as well as /static.

@router.get("/favicon.ico", include_in_schema=False)
async def favicon_ico():
    for name, mime in (("favicon.ico", "image/x-icon"),
                       ("favicon-48.png", "image/png"),
                       ("favicon.png", "image/png")):
        path = os.path.join(STATIC, name)
        if os.path.exists(path):
            return FileResponse(path, media_type=mime,
                                headers={"Cache-Control": "public, max-age=86400"})
    return HTMLResponse("", status_code=404)


@router.get("/apple-touch-icon.png", include_in_schema=False)
@router.get("/apple-touch-icon-precomposed.png", include_in_schema=False)
async def apple_touch_icon():
    """iOS probes both of these at the root before reading any link tag."""
    for name in ("apple-touch-icon.png", "favicon-192.png", "favicon.png"):
        path = os.path.join(STATIC, name)
        if os.path.exists(path):
            return FileResponse(path, media_type="image/png",
                                headers={"Cache-Control": "public, max-age=86400"})
    return HTMLResponse("", status_code=404)


@router.get("/.well-known/security.txt", include_in_schema=False)
async def well_known_security():
    return FileResponse(os.path.join(STATIC, "well-known-security.txt"), media_type="text/plain")


# ── Legal / trust pages — always public ───────────────────────────────────────
@router.get("/privacy",  include_in_schema=False)
async def privacy():  return _page("privacy.html")

@router.get("/subprocessors", include_in_schema=False)
async def subprocessors(): return _page("subprocessors.html")

@router.get("/terms",    include_in_schema=False)
async def terms():    return _page("terms.html")

@router.get("/security", include_in_schema=False)
async def security(): return _page("security.html")

@router.get("/support",  include_in_schema=False)
async def support():  return _page("support.html")

# ── Product docs linked from the app, support and security pages ─────────────
@router.get("/slack-admin-review", include_in_schema=False)
async def slack_admin_review(): return _page("slack-admin-review.html")

@router.get("/team-member-guide", include_in_schema=False)
async def team_member_guide(): return _page("team-member-guide.html")
