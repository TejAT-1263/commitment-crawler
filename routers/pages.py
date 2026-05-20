"""
routers/pages.py — Serves static HTML pages for legal/info routes.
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

@router.get("/privacy",   include_in_schema=False)
async def privacy():   return _page("privacy.html")

@router.get("/terms",     include_in_schema=False)
async def terms():     return _page("terms.html")

@router.get("/about",     include_in_schema=False)
async def about():     return _page("about.html")

@router.get("/security",  include_in_schema=False)
async def security():  return _page("security.html")

@router.get("/changelog", include_in_schema=False)
async def changelog(): return _page("changelog.html")
