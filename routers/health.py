"""
routers/health.py — Liveness + readiness endpoints
Used by Railway / Render health checks and for quick manual verification.
"""
from fastapi import APIRouter, Query, Request, HTTPException
from datetime import datetime, timezone

router = APIRouter(tags=["health"])


def _require_admin(request: Request) -> None:
    """Debug endpoints below can send email or spend LLM credits, so they are
    restricted to platform owners signed in at /admin/login."""
    from routers.admin import _check_admin_cookie
    if not _check_admin_cookie(request):
        raise HTTPException(status_code=404, detail="Not Found")


@router.get("/health", summary="Health check")
async def health():
    return {
        "status": "healthy",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/admin/debug/extraction-stats", summary="Extraction reliability metrics")
async def extraction_stats(request: Request):
    """
    Returns in-process extraction reliability figures.

    total_extraction_failures — count of messages where ALL models in the
      fallback chain failed (API down / quota exhausted). Non-zero means
      is_commitment=False was returned for reasons unrelated to the message
      content. Resets to 0 on every process restart; use the Logfire query
        SELECT count() FROM logfire WHERE message = 'All extraction models failed'
      for a durable count across restarts.

    latency_* — true per-call API latency in milliseconds (excludes rate-limit
      backoff sleeps). Sampled over the last 1000 calls. Use Logfire p95 for
      production SLA claims; this endpoint is for quick local verification.
    """
    _require_admin(request)
    from services.extractor import TOTAL_EXTRACTION_FAILURES, LAST_CALL_LATENCIES_MS
    lats = sorted(LAST_CALL_LATENCIES_MS)
    n = len(lats)
    return {
        "total_extraction_failures": TOTAL_EXTRACTION_FAILURES,
        "latency_samples": n,
        "latency_p50_ms":  round(lats[n // 2], 1)        if n else None,
        "latency_p95_ms":  round(lats[int(n * 0.95)], 1) if n else None,
        "latency_max_ms":  round(lats[-1], 1)             if n else None,
        "note": (
            "Failures reset on restart. Query Logfire for durable count. "
            "Latencies sampled over last 1000 calls; exclude rate-limit backoff."
        ),
    }


@router.get("/admin/debug/pipeline-test", summary="Test commitment extraction for a message")
async def pipeline_test(request: Request, msg: str = Query(..., max_length=2000), tz: str = "Asia/Kolkata"):
    """
    Dry-run the extractor for a given message without touching Slack or DB.
    Usage: GET /admin/debug/pipeline-test?msg=I will send the report by friday eod
    """
    _require_admin(request)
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


@router.get("/admin/debug/email-preview", summary="Preview email templates in browser")
async def email_preview(request: Request, t: str = "reset_password"):
    """
    Render any email template as HTML in the browser — no email sent.
    ?t=reset_password | welcome | upgrade | waitlist | integrity | expiry
    """
    _require_admin(request)
    from fastapi.responses import HTMLResponse
    from services.emailer import _wrap, _h1, _p, _btn, _divider
    from config import settings

    base  = settings.app_base_url
    etype = t.lower().strip()

    if etype == "reset_password":
        body = (
            _h1("Reset your password") +
            _p("We received a request to reset the password for your Commitment Crawler account.") +
            _p("Click the button below to choose a new password. This link expires in <strong>1 hour</strong>.") +
            _btn(base, "Reset Password") +
            _divider() +
            _p("If you didn't request a password reset, you can safely ignore this email — your password won't change.")
        )
        html = _wrap(body, "Reset your password — link expires in 1 hour")

    elif etype == "welcome":
        body = (
            _h1("Welcome, Tej 👋") +
            _p("Your Commitment Crawler account is ready. You can now install the Slack bot for your team, connect your Google Calendar, and start tracking commitments automatically.") +
            _p("<strong>Next step:</strong> Install the Slack bot for your workspace to get started.") +
            _btn(base + "/app", "Go to Dashboard") +
            _divider() +
            _p("Questions? Reply to this email and we'll help you get set up.")
        )
        html = _wrap(body, "Your account is ready — install the Slack bot to get started")

    elif etype == "upgrade":
        body = (
            _h1("You're on Workspace 🎉") +
            _p("Your workspace <strong>Acme Corp</strong> has been upgraded to the <strong>Workspace</strong> plan.") +
            _p("All features are now active for your team. Your calendar blocking, accountability loops, and integrity scores are live.") +
            _btn(base + "/app", "Go to Dashboard") +
            _divider() +
            _p("Thank you for supporting Commitment Crawler. If you ever have questions about your plan, just reply to this email.")
        )
        html = _wrap(body, "Your upgrade to Workspace is confirmed")

    elif etype == "waitlist":
        body = (
            _h1("You're on the list ✅") +
            _p("Thanks for signing up! You're now on the Commitment Crawler early access list.") +
            _p("We're onboarding teams in small batches to make sure every workspace gets a great experience. We'll email you the moment your spot is ready — usually within a few days.") +
            _divider() +
            _p("In the meantime, if you have questions or want to skip the queue, reply to this email and say hi.")
        )
        html = _wrap(body, "You're in — we'll reach out when your spot is ready")

    elif etype == "integrity":
        from services.emailer import _wrap, _h1, _p, _divider
        items_html = "".join(
            f'<li style="margin-bottom:8px;color:#475569;font-size:.9rem">{item}</li>'
            for item in ["Send proposal draft", "Review budget", "Loop in legal"]
        )
        body = (
            _h1("Hey Tej — your weekly integrity score") +
            f'<p style="margin:0 0 16px;font-size:1.1rem;font-weight:700;color:#0f172a">✅ Solid week — 83% follow-through.</p>' +
            _p("You completed <strong>5 out of 6</strong> commitments this week.") +
            f'<p style="margin:16px 0 8px;font-size:.9rem;font-weight:700;color:#0f172a">Open loops:</p>' +
            f'<ul style="margin:0 0 18px;padding-left:20px">{items_html}</ul>' +
            _divider() +
            _p("Use <code style='background:#f1f5f9;padding:2px 6px;border-radius:4px;font-size:.85rem'>/cc status</code> in Slack to see open loops anytime.")
        )
        html = _wrap(body, "83% follow-through this week — 5/6 commitments completed")

    elif etype == "expiry":
        body = (
            _h1("Your plan has expired") +
            _p("Your Commitment Crawler plan for <strong>Acme Corp</strong> has expired.") +
            _p("Your workspace has been moved to the <strong>Free plan</strong> (1 user · 10 commitments/month · no calendar blocking).") +
            _p("To restore full access for your team, renew your plan:") +
            _btn(base + "/app", "Renew Plan") +
            _divider() +
            _p("All your existing commitment data is safe — nothing has been deleted. Renewing restores access immediately.")
        )
        html = _wrap(body, "Your plan expired — renew to restore full access")

    else:
        return {"error": f"Unknown type '{etype}'. Use: reset_password, welcome, upgrade, waitlist, integrity, expiry"}

    return HTMLResponse(content=html)


@router.get("/admin/debug/email-test", summary="Test email delivery")
async def email_test(request: Request, to: str = Query(..., description="Email address to send test to")):
    """
    Sends a test email and reports which provider succeeded or failed.
    Usage: GET /admin/debug/email-test?to=you@example.com
    """
    _require_admin(request)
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
            results["brevo"] = f"✗ exception: {type(exc).__name__}"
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
            results["resend"] = f"✗ exception: {type(exc).__name__}"
    else:
        results["resend"] = "skipped — RESEND_API_KEY not set"

    results["from_email"] = settings.from_email
    results["brevo_from"] = settings.brevo_from_email
    return results
