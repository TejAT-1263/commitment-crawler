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


@router.get("/health/pipeline-test", summary="Test commitment extraction for a message")
async def pipeline_test(msg: str, tz: str = "Asia/Kolkata"):
    """
    Dry-run the extractor for a given message without touching Slack or DB.
    Usage: GET /health/pipeline-test?msg=I will send the report by friday eod
    """
    from services.extractor import extract_commitment
    from datetime import datetime, timezone as tz_mod
    result = await extract_commitment(
        message_text=msg,
        sender_name="TestUser",
        user_tz=tz,
        current_dt=datetime.now(tz_mod.utc),
    )
    return {
        "is_commitment":  result.is_commitment,
        "is_meeting":     result.is_meeting,
        "task_owner":     result.task_owner,
        "confidence":     round(result.confidence_score, 2),
        "deadline":       result.deadline.isoformat() if result.deadline else None,
        "task_summary":   result.task_summary,
        "recipient":      result.recipient_identity,
        "urgency":        result.urgency_classification.value,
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
