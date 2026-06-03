"""
routers/health.py — Liveness + readiness endpoints
Used by Railway / Render health checks and for quick manual verification.
"""
from fastapi import APIRouter, Query
from datetime import datetime, timezone

router = APIRouter(tags=["health"])


@router.get("/health", summary="Health check")
async def health():
    return {
        "status": "healthy",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/health/email-test", summary="Test email delivery")
async def email_test(to: str = Query(..., description="Email address to send test to")):
    """
    Sends a test email and reports which provider succeeded or failed.
    Usage: GET /health/email-test?to=you@example.com
    """
    from config import settings
    from services.emailer import _send_via_brevo, _send_via_resend

    results = {}

    if settings.brevo_api_key:
        try:
            ok = await _send_via_brevo(
                to=to,
                subject="Commitment Crawler — email test",
                html="<p>This is a test email from Commitment Crawler. If you see this, Brevo is working.</p>",
            )
            results["brevo"] = "✓ sent" if ok else "✗ failed (check Railway logs for Brevo error)"
        except Exception as exc:
            results["brevo"] = f"✗ exception: {exc}"
    else:
        results["brevo"] = "skipped — BREVO_API_KEY not set"

    if settings.resend_api_key:
        try:
            ok = await _send_via_resend(
                to=to,
                subject="Commitment Crawler — email test (Resend)",
                html="<p>This is a test email from Commitment Crawler. If you see this, Resend is working.</p>",
            )
            results["resend"] = "✓ sent" if ok else "✗ failed (check Railway logs for Resend error)"
        except Exception as exc:
            results["resend"] = f"✗ exception: {exc}"
    else:
        results["resend"] = "skipped — RESEND_API_KEY not set"

    results["from_email"] = settings.from_email
    results["brevo_from"] = settings.brevo_from_email
    return results
