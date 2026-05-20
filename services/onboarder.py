"""
services/onboarder.py — All first-contact DM logic.

Two flows:
  1. Admin welcome DM — sent when an org installs the Slack app
  2. Employee intro DM — sent the first time we detect a new user in a workspace
"""
import logfire
from slack_sdk.web.async_client import AsyncWebClient
from datetime import datetime, timezone, timedelta

from config import settings


# ── Admin welcome DM ──────────────────────────────────────────────────────────

async def send_admin_welcome_dm(
    admin_user_id: str,
    team_name: str,
    bot_token: str,
) -> None:
    """
    Sent to the workspace admin immediately after install.
    Explains the product and links to the dashboard.
    """
    client = AsyncWebClient(token=bot_token)
    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"👋 *Welcome to Commitment Crawler, {team_name}!*\n\n"
                    "I'm now silently watching your workspace. Every time someone on "
                    "your team makes a commitment in a message, I'll catch it and help "
                    "them follow through — no dashboards, no manual entry."
                ),
            },
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    "*Step 1 — Invite me to your channels:*\n"
                    "I only monitor channels I've been invited to. In each channel you want tracked, type:\n"
                    "`/invite @CommitmentCrawler`\n\n"
                    "*What happens next:*\n"
                    "• The moment someone makes a commitment in a monitored channel, they get a private popup — only they see it\n"
                    "• Employees connect their Google Calendar once — then every confirmed commitment auto-blocks their calendar\n"
                    "• Every Sunday I send your team their weekly integrity score\n\n"
                    f"*Your admin dashboard:*\n"
                    f"`{settings.app_base_url}/dashboard/YOUR_TEAM_ID?token={settings.dashboard_token}`"
                ),
            },
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "📊 Open Dashboard"},
                    "style": "primary",
                    "action_id": "open_dashboard",
                    "url": f"{settings.app_base_url}/dashboard/{admin_user_id}?token={settings.dashboard_token}",
                },
            ],
        },
        {
            "type": "context",
            "elements": [
                {"type": "mrkdwn", "text": "Commitment Crawler AI · Personal Integrity Layer"}
            ],
        },
    ]

    try:
        await client.chat_postMessage(
            channel=admin_user_id,
            text=f"Welcome to Commitment Crawler, {team_name}!",
            blocks=blocks,
        )
        logfire.info("Admin welcome DM sent", admin=admin_user_id, team=team_name)
    except Exception as exc:  # noqa: BLE001
        logfire.error("Admin welcome DM failed", error=str(exc))


# ── Employee intro DM ─────────────────────────────────────────────────────────

async def send_employee_intro_dm(
    user_id: str,
    team_id: str,
    channel_name: str,
    commitment_snippet: str,
    bot_token: str,
) -> None:
    """
    Sent the very first time we detect a commitment from a new employee.
    Introduces the bot naturally in context of the commitment just detected.
    """
    client = AsyncWebClient(token=bot_token)
    calendar_link = (
        f"{settings.app_base_url}/connect-calendar?user={user_id}&org={team_id}"
    )
    snippet = commitment_snippet[:100] + "…" if len(commitment_snippet) > 100 else commitment_snippet

    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"👋 *Hey! I'm Commitment Crawler.*\n\n"
                    f"I just caught something you said in *#{channel_name}*:\n"
                    f"_\"{snippet}\"_\n\n"
                    "That sounds like a commitment. I help you carry your word — "
                    "I track promises you make across Slack and automatically block "
                    "time on your calendar so nothing slips."
                ),
            },
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    "*One-time setup (30 seconds):*\n"
                    "Connect your Google Calendar so I can block focus time for you automatically. "
                    "You'll never have to do this again."
                ),
            },
            "accessory": {
                "type": "button",
                "text": {"type": "plain_text", "text": "📅 Connect Google Calendar"},
                "style": "primary",
                "url": calendar_link,
                "action_id": "connect_calendar",
            },
        },
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": (
                        "I'll still track this commitment even without calendar access. "
                        "Connect anytime to unlock automatic scheduling."
                    ),
                }
            ],
        },
    ]

    try:
        await client.chat_postMessage(
            channel=user_id,
            text="Hey! I'm Commitment Crawler — I just caught a commitment you made.",
            blocks=blocks,
        )
        logfire.info("Employee intro DM sent", user=user_id)
    except Exception as exc:  # noqa: BLE001
        logfire.error("Employee intro DM failed", user=user_id, error=str(exc))


async def should_resend_calendar_prompt(last_reminded_at: str | None) -> bool:
    """
    Throttle calendar re-prompts to once per week so we're not annoying.
    Returns True if it's been more than 7 days since we last asked.
    """
    if not last_reminded_at:
        return True
    try:
        last = datetime.fromisoformat(last_reminded_at.replace("Z", "+00:00"))
        return datetime.now(timezone.utc) - last > timedelta(days=7)
    except ValueError:
        return True
