"""
routers/waitlist.py — Email waitlist capture + admin view.

POST /waitlist                      — saves email to Supabase
GET  /admin/waitlist?token=TOKEN    — admin table of all signups

Supabase table (run once):
  CREATE TABLE waitlist (
    id         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email      TEXT UNIQUE NOT NULL,
    source     TEXT DEFAULT 'landing',
    created_at TIMESTAMPTZ DEFAULT now()
  );
"""
import re
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, HTMLResponse

from db.client import save_waitlist_email, get_waitlist_signups
from config import settings
from security import rate_check, record_attempt
from services.emailer import send_waitlist_confirmation

router = APIRouter()

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@router.post("/waitlist")
async def join_waitlist(request: Request):
    from security import get_client_ip
    ip = get_client_ip(request)
    record_attempt(ip, "waitlist")
    if rate_check(ip, "waitlist", 5, 3600):
        return JSONResponse({"error": "Too many requests. Please try again later."}, status_code=429)

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    email  = (body.get("email")  or "").strip().lower()
    source = (body.get("source") or "landing").strip()[:64]

    if not _EMAIL_RE.match(email):
        return JSONResponse({"error": "Invalid email address"}, status_code=400)

    saved = await save_waitlist_email(email, source)
    if saved:
        import asyncio
        asyncio.create_task(send_waitlist_confirmation(to=email))
    return JSONResponse({"ok": True, "message": "You're on the list! We'll reach out soon."})


@router.get("/waitlist/count")
async def waitlist_count():
    """Public endpoint — returns number of signups (no auth needed, no PII)."""
    rows = await get_waitlist_signups()
    return JSONResponse({"count": len(rows)}, headers={"X-Robots-Tag": "noindex, nofollow"})


def _check_admin_cookie(request: Request) -> bool:
    from routers.admin import _check_admin_cookie as _admin_check
    return _admin_check(request)


@router.get("/admin/waitlist", include_in_schema=False)
async def admin_waitlist(request: Request):
    from fastapi.responses import RedirectResponse
    if not _check_admin_cookie(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    rows = await get_waitlist_signups()

    source_counts: dict[str, int] = {}
    for r in rows:
        s = r.get("source", "unknown")
        source_counts[s] = source_counts.get(s, 0) + 1

    def badge(src: str) -> str:
        import html as _html
        safe = _html.escape(src)
        colors = {"hero": "#6366f1", "mid": "#8b5cf6", "bottom": "#06b6d4", "landing": "#10b981"}
        c = colors.get(src, "#475569")
        return f'<span style="background:{c}22;color:{c};border:1px solid {c}44;padding:2px 8px;border-radius:4px;font-size:.7rem;font-weight:700">{safe}</span>'

    import html as _html
    rows_html = "".join(
        f"""<tr>
          <td style="padding:14px 16px;color:#f8fafc;font-size:.88rem">{_html.escape(r.get("email",""))}</td>
          <td style="padding:14px 16px">{badge(r.get("source",""))}</td>
          <td style="padding:14px 16px;color:#94a3b8;font-size:.82rem">{(r.get("created_at","")[:19] or "").replace("T"," ")}</td>
        </tr>"""
        for r in rows
    )

    source_pills = "".join(
        f'<span style="display:inline-flex;align-items:center;gap:6px;background:rgba(255,255,255,.04);border:1px solid rgba(255,255,255,.08);border-radius:8px;padding:8px 14px;font-size:.82rem;color:#94a3b8"><b style="color:#f8fafc">{v}</b>&nbsp;{k}</span>'
        for k, v in source_counts.items()
    )

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/><meta name="viewport" content="width=device-width,initial-scale=1"/>
<title>Waitlist — {len(rows)} signups</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet"/>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
body{{background:#05050f;color:#f8fafc;font-family:'Inter',sans-serif;padding:40px 32px;-webkit-font-smoothing:antialiased}}
.top{{display:flex;align-items:flex-start;justify-content:space-between;flex-wrap:wrap;gap:16px;margin-bottom:36px}}
.title{{font-size:1.6rem;font-weight:800;letter-spacing:-.03em}}
.count{{font-size:3rem;font-weight:900;background:linear-gradient(135deg,#818cf8,#22d3ee);-webkit-background-clip:text;-webkit-text-fill-color:transparent;background-clip:text;line-height:1}}
.count-label{{font-size:.8rem;color:#475569;margin-top:4px;font-weight:500}}
.pills{{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:32px}}
table{{width:100%;border-collapse:collapse;background:rgba(255,255,255,.02);border:1px solid rgba(255,255,255,.07);border-radius:12px;overflow:hidden}}
thead tr{{background:rgba(255,255,255,.04);border-bottom:1px solid rgba(255,255,255,.07)}}
th{{padding:12px 16px;text-align:left;font-size:.72rem;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:#475569}}
tbody tr{{border-bottom:1px solid rgba(255,255,255,.04);transition:background .15s}}
tbody tr:hover{{background:rgba(255,255,255,.03)}}
tbody tr:last-child{{border-bottom:none}}
.empty{{padding:48px;text-align:center;color:#475569;font-size:.9rem}}
.export{{margin-top:24px;display:flex;gap:12px;align-items:center}}
.export a{{padding:9px 18px;background:rgba(99,102,241,.15);border:1px solid rgba(99,102,241,.3);color:#818cf8;border-radius:8px;text-decoration:none;font-size:.82rem;font-weight:600}}
.export a:hover{{background:rgba(99,102,241,.25)}}
</style>
</head>
<body>
<div class="top">
  <div>
    <div class="title">Waitlist</div>
    <div style="color:#475569;font-size:.82rem;margin-top:4px">commitment<wbr/>crawler.com</div>
  </div>
  <div style="text-align:right">
    <div class="count">{len(rows)}</div>
    <div class="count-label">total signups</div>
  </div>
</div>

<div class="pills">{source_pills}</div>

<table>
  <thead><tr><th>Email</th><th>Source</th><th>Signed up</th></tr></thead>
  <tbody>{"" if not rows_html else rows_html}<tr class="empty" style="{"display:none" if rows else ""}"><td colspan="3" class="empty">No signups yet.</td></tr></tbody>
</table>

<div class="export">
  <span style="font-size:.78rem;color:#475569">Export:</span>
  <a href="/admin/waitlist/csv">Download CSV</a>
</div>

</body></html>"""

    return HTMLResponse(html)


@router.get("/admin/waitlist/csv", include_in_schema=False)
async def admin_waitlist_csv(request: Request):
    from fastapi.responses import RedirectResponse
    if not _check_admin_cookie(request):
        return RedirectResponse(url="/admin/login", status_code=303)

    rows = await get_waitlist_signups()
    lines = ["email,source,created_at"] + [
        f"{_csv_cell(r.get('email',''))},{_csv_cell(r.get('source',''))},{_csv_cell((r.get('created_at') or '')[:19])}"
        for r in rows
    ]
    from fastapi.responses import Response
    return Response(
        content="\n".join(lines),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=waitlist.csv"},
    )


def _csv_cell(value) -> str:
    """Quote a CSV cell and neutralise spreadsheet formula injection
    (cells starting with = + - @ are executed by Excel/Sheets)."""
    v = str(value or "")
    if v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        v = "'" + v
    return '"' + v.replace('"', '""') + '"'
