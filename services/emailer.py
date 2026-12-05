"""
services/emailer.py — Transactional email via Resend (primary) + Brevo (fallback).

Resend:  3,000 emails/month, 100/day — requires verified domain
Brevo:   9,000 emails/month, 300/day — works with Gmail address, no domain needed
"""
import html as _html

import logfire
import httpx
from config import settings

RESEND_API = "https://api.resend.com/emails"
BREVO_API  = "https://api.brevo.com/v3/smtp/email"

# ── Base template ──────────────────────────────────────────────────────────────

# n_logo.png is 2020×779 (wide horizontal) — display at 200px wide, auto height
_LOGO_URL = "https://www.commitmentcrawler.com/static/n_logo.png"

def _wrap(body_html: str, preview_text: str = "") -> str:
    """Wrap content matching the commitmentcrawler.com light theme exactly."""
    preview = (
        f'<div style="display:none;max-height:0;overflow:hidden;mso-hide:all;'
        f'font-size:1px;color:#ffffff;line-height:1px">{preview_text}&nbsp;</div>'
        if preview_text else ""
    )
    return f"""<!DOCTYPE html>
<html lang="en" xmlns="http://www.w3.org/1999/xhtml">
<head>
<meta charset="UTF-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1"/>
<meta http-equiv="X-UA-Compatible" content="IE=edge"/>
<title>Commitment Crawler</title>
</head>
<body style="margin:0;padding:0;background:#f8fafc;font-family:-apple-system,BlinkMacSystemFont,'Inter','Segoe UI',Roboto,Helvetica,Arial,sans-serif;-webkit-font-smoothing:antialiased">
{preview}

<!-- Outer wrapper -->
<table width="100%" cellpadding="0" cellspacing="0" role="presentation"
       style="background:#f8fafc;padding:48px 20px 64px">
  <tr><td align="center">
    <table width="580" cellpadding="0" cellspacing="0" role="presentation"
           style="max-width:580px;width:100%">

      <!-- Logo -->
      <tr><td style="padding-bottom:32px;text-align:center">
        <a href="{settings.app_base_url}" style="text-decoration:none;display:inline-block">
          <img src="{_LOGO_URL}" alt="Commitment Crawler"
               width="200" height="77"
               style="display:block;margin:0 auto;border:0"/>
        </a>
      </td></tr>

      <!-- Card — white, matches site cards -->
      <tr><td style="background:#ffffff;border-radius:16px;
                     border:1px solid #e2e8f0;
                     box-shadow:0 4px 24px rgba(15,23,42,.06);
                     padding:48px 48px 44px">
        {body_html}
      </td></tr>

      <!-- Footer -->
      <tr><td style="padding:28px 0 0;text-align:center;
                     font-size:.78rem;color:#94a3b8;line-height:2">
        <strong style="color:#64748b;letter-spacing:.04em;font-size:.72rem">
          COMMITMENT CRAWLER
        </strong><br/>
        Accountability built into Slack &middot;
        <a href="{settings.app_base_url}"
           style="color:#4f46e5;text-decoration:none;font-weight:500">
          commitmentcrawler.com</a><br/>
        <span style="font-size:.7rem;color:#cbd5e1">
          You're receiving this because you have a Commitment Crawler account.
        </span>
      </td></tr>

    </table>
  </td></tr>
</table>
</body>
</html>"""


def _btn(url: str, label: str) -> str:
    # Centred button — matches .btn-primary from the website
    return (
        f'<table cellpadding="0" cellspacing="0" role="presentation"'
        f' width="100%" style="margin-top:32px">'
        f'<tr><td align="center">'
        f'<table cellpadding="0" cellspacing="0" role="presentation">'
        f'<tr><td style="background:#4f46e5;border-radius:10px;'
        f'box-shadow:0 2px 8px rgba(79,70,229,.35)">'
        f'<a href="{url}" style="display:inline-block;color:#ffffff;font-weight:700;'
        f'font-size:.95rem;text-decoration:none;padding:15px 36px;'
        f'letter-spacing:-.01em">{label} →</a>'
        f'</td></tr></table>'
        f'</td></tr></table>'
    )


def _h1(text: str) -> str:
    # Matches site h1/h2 style — dark text, tight tracking
    return (
        f'<h1 style="margin:0 0 14px;font-size:1.65rem;font-weight:800;'
        f'color:#0f172a;letter-spacing:-.03em;line-height:1.2">{text}</h1>'
    )


def _p(text: str) -> str:
    # Matches site p — #475569, 1.7 line-height
    return (
        f'<p style="margin:0 0 18px;font-size:.97rem;line-height:1.75;'
        f'color:#475569">{text}</p>'
    )


def _divider() -> str:
    return '<div style="border-top:1px solid #e2e8f0;margin:28px 0"></div>'


# ── Core sender ────────────────────────────────────────────────────────────────

async def _send_via_resend(to: str, subject: str, html: str) -> bool:
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            RESEND_API,
            headers={"Authorization": f"Bearer {settings.resend_api_key}", "Content-Type": "application/json"},
            json={"from": settings.from_email, "to": [to], "subject": subject, "html": html},
            timeout=10,
        )
    if resp.status_code in (200, 201):
        logfire.info("Email sent via Resend", to=to, subject=subject)
        return True
    logfire.error("Resend failed", to=to, status=resp.status_code, body=resp.text)
    return False


async def _send_via_brevo(to: str, subject: str, html: str) -> bool:
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            BREVO_API,
            headers={"api-key": settings.brevo_api_key, "Content-Type": "application/json"},
            json={
                "sender": {"name": settings.brevo_from_name, "email": settings.brevo_from_email},
                "to": [{"email": to}],
                "subject": subject,
                "htmlContent": html,
            },
            timeout=10,
        )
    if resp.status_code in (200, 201):
        logfire.info("Email sent via Brevo", to=to, subject=subject)
        return True
    logfire.error("Brevo failed", to=to, status=resp.status_code, body=resp.text)
    return False


async def send_email(to: str, subject: str, html: str) -> bool:
    """
    Send a transactional email. Tries Brevo first, falls back to Resend.
    Returns True on success, False if both fail. Never raises.
    """
    if settings.brevo_api_key:
        try:
            if await _send_via_brevo(to, subject, html):
                return True
        except Exception as exc:
            logfire.error("Brevo error", to=to, error=str(exc))

    if settings.resend_api_key:
        try:
            return await _send_via_resend(to, subject, html)
        except Exception as exc:
            logfire.error("Resend error", to=to, error=str(exc))

    logfire.warn("No email provider configured", to=to, subject=subject)
    return False


# ── Templates ──────────────────────────────────────────────────────────────────

async def send_password_reset_email(to: str, reset_url: str) -> bool:
    body = (
        _h1("Reset your password") +
        _p("We received a request to reset the password for your Commitment Crawler account.") +
        _p("Click the button below to choose a new password. This link expires in <strong>1 hour</strong>.") +
        _btn(reset_url, "Reset Password") +
        _divider() +
        _p("If you didn't request a password reset, you can safely ignore this email — "
           "your password won't change.")
    )
    return await send_email(
        to=to,
        subject="Reset your Commitment Crawler password",
        html=_wrap(body, preview_text="Reset your password — link expires in 1 hour"),
    )


async def send_welcome_email(to: str, full_name: str) -> bool:
    # User-controlled text is escaped so it can't inject links/HTML into email.
    name = _html.escape(full_name.split()[0]) if full_name else "there"
    body = (
        _h1(f"Welcome, {name} 👋") +
        _p("Your Commitment Crawler account is ready. "
           "You can now install the Slack bot for your team, connect your Google Calendar, "
           "and start tracking commitments automatically.") +
        _p("<strong>Next step:</strong> Install the Slack bot for your workspace to get started.") +
        _btn(f"{settings.app_base_url}/app", "Go to Dashboard") +
        _divider() +
        _p("Questions? Reply to this email and we'll help you get set up.")
    )
    return await send_email(
        to=to,
        subject="Welcome to Commitment Crawler",
        html=_wrap(body, preview_text="Your account is ready — install the Slack bot to get started"),
    )


async def send_verification_email(to: str, full_name: str, verify_url: str) -> bool:
    name = _html.escape(full_name.split()[0]) if full_name else "there"
    body = (
        _h1(f"Confirm your email, {name}") +
        _p("Thanks for creating a Commitment Crawler account. Please confirm this is your "
           "email address. The link expires in <strong>48 hours</strong>.") +
        _btn(verify_url, "Confirm email") +
        _divider() +
        _p("If you didn't create this account, you can ignore this email — "
           "nothing will be connected without a confirmed address.")
    )
    return await send_email(
        to=to,
        subject="Confirm your Commitment Crawler email",
        html=_wrap(body, preview_text="Confirm your email to finish setting up Commitment Crawler"),
    )


async def send_waitlist_confirmation(to: str) -> bool:
    body = (
        _h1("You're on the list ✅") +
        _p("Thanks for signing up! You're now on the Commitment Crawler early access list.") +
        _p("We're onboarding teams in small batches to make sure every workspace gets a "
           "great experience. We'll email you the moment your spot is ready — "
           "usually within a few days.") +
        _divider() +
        _p("In the meantime, if you have questions or want to skip the queue, "
           'reply to this email and say hi.')
    )
    return await send_email(
        to=to,
        subject="You're on the Commitment Crawler waitlist",
        html=_wrap(body, preview_text="You're in — we'll reach out when your spot is ready"),
    )


async def send_plan_upgrade_email(to: str, plan_name: str, workspace_name: str) -> bool:
    body = (
        _h1(f"You're on {plan_name} 🎉") +
        _p(f"Your workspace <strong>{workspace_name}</strong> has been upgraded to the "
           f"<strong>{plan_name}</strong> plan.") +
        _p("All features are now active for your team. "
           "Your calendar blocking, accountability loops, and integrity scores are live.") +
        _btn(f"{settings.app_base_url}/app", "Go to Dashboard") +
        _divider() +
        _p("Thank you for supporting Commitment Crawler. "
           "If you ever have questions about your plan, just reply to this email.")
    )
    return await send_email(
        to=to,
        subject=f"You're now on the {plan_name} plan",
        html=_wrap(body, preview_text=f"Your upgrade to {plan_name} is confirmed"),
    )


async def send_plan_expiry_email(
    to: str,
    workspace_name: str,
    renew_url: str,
) -> bool:
    body = (
        _h1("Your plan has expired") +
        _p(f"Your Commitment Crawler plan for <strong>{workspace_name}</strong> has expired.") +
        _p("Your workspace has been moved to the <strong>Sandbox plan</strong> "
           "(1 user · 10 commitments/month · no calendar blocking).") +
        _p("To restore full access for your team, renew your plan:") +
        _btn(renew_url, "Renew Plan") +
        _divider() +
        _p("All your existing commitment data is safe — nothing has been deleted. "
           "Renewing restores access immediately.")
    )
    return await send_email(
        to=to,
        subject=f"Your Commitment Crawler plan for {workspace_name} has expired",
        html=_wrap(body, preview_text="Your plan expired — renew to restore full access"),
    )


async def send_test_delivery_email(to: str, sent_by: str = "") -> bool:
    """Verification email sent when an admin clicks 'Send test' in the dashboard."""
    body = (
        _h1("Email delivery confirmed ✓") +
        _p("This is a test message from Commitment Crawler. "
           "If you're reading this, emails from Commitment Crawler reach your inbox successfully.") +
        _divider() +
        _p(f"Sent by: <strong>{_html.escape(sent_by or 'workspace admin')}</strong> via the Commitment Crawler dashboard.") +
        _p("You can ignore this message — no action is needed.")
    )
    return await send_email(
        to=to,
        subject="Commitment Crawler — email delivery test",
        html=_wrap(body, preview_text="Email delivery confirmed — your inbox is receiving CC notifications"),
    )


async def send_integrity_digest_email(
    to: str,
    full_name: str,
    score: int,
    completed: int,
    total: int,
    open_loops: list[str],
) -> bool:
    # User-controlled text is escaped so it can't inject links/HTML into email.
    name = _html.escape(full_name.split()[0]) if full_name else "there"

    if score >= 95:
        headline = f"🏆 Outstanding — {score}% follow-through this week."
    elif score >= 80:
        headline = f"✅ Solid week — {score}% follow-through."
    elif score >= 60:
        headline = f"⚠️ Room to improve — {score}% follow-through."
    else:
        headline = f"🔴 Tough week — {score}% follow-through. Fresh start next week."

    open_text = ""
    if open_loops:
        items = "".join(
            f'<li style="margin-bottom:6px">{_html.escape(str(loop))}</li>'
            for loop in open_loops[:5]
        )
        extra = f"<li style='color:#94a3b8'>+{len(open_loops)-5} more</li>" if len(open_loops) > 5 else ""
        open_text = (
            f'<p style="margin:16px 0 8px;font-size:.9rem;font-weight:700;color:#0f172a">Open loops:</p>'
            f'<ul style="margin:0;padding-left:20px;font-size:.9rem;color:#475569;line-height:1.8">'
            f'{items}{extra}</ul>'
        )

    body = (
        _h1(f"Hey {name} — your weekly integrity score") +
        f'<p style="margin:0 0 16px;font-size:1.1rem;font-weight:700;color:#0f172a">{headline}</p>' +
        _p(f"You completed <strong>{completed} out of {total}</strong> commitments this week.") +
        open_text +
        _divider() +
        _p("Use <code style='background:#f1f5f9;padding:2px 6px;border-radius:4px'>/cc status</code> "
           "in Slack to see open loops anytime.")
    )
    return await send_email(
        to=to,
        subject=f"Your weekly integrity score: {score}%",
        html=_wrap(body, preview_text=f"{score}% follow-through this week — {completed}/{total} commitments completed"),
    )
