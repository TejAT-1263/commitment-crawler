"""
routers/waitlist.py — Email waitlist capture.

POST /waitlist  — saves email to Supabase waitlist table.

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
from fastapi.responses import JSONResponse

from db.client import save_waitlist_email

router = APIRouter()

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@router.post("/waitlist")
async def join_waitlist(request: Request):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    email = (body.get("email") or "").strip().lower()
    source = (body.get("source") or "landing").strip()[:64]

    if not _EMAIL_RE.match(email):
        return JSONResponse({"error": "Invalid email address"}, status_code=400)

    await save_waitlist_email(email, source)
    return JSONResponse({"ok": True, "message": "You're on the list! We'll reach out soon."})
