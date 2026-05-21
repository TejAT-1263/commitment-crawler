"""
services/onboarder.py — All first-contact DM logic.

Two flows:
  1. Admin welcome DM — sent when an org installs the Slack app
  2. Employee intro DM — sent the first time we detect a new user in a workspace
  3. Calendar connected DM — sent when a user successfully links Google Calendar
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
    team_id: str = "",
) -> None:
    """
    Sent to the workspace admin immediately after install.
    Explains the product, gives setup instructions, and links the dashboard.
    """
    client = AsyncWebClient(token=bot_token)

    dashboard_url = (
        f"{settings.app_base_url}/dashboard/{team_id}?token={settings.dashboard_token}"
        if team_id else settings.app_base_url
    )

    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*Welcome to Commitment Crawler, {team_name}!*\n\n"
                    "I'm now active in your workspace. Every time someone on your team "
                    "makes a commitment in Slack, I'll catch it and send them a private "
                    "one-tap confirmation — only visible to them, never to the channel."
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
                    "I only monitor channels I've been invited to. Go to each channel "
                    "you want tracked and type:\n"
                    "`/invite @CommitmentCrawler`\n\n"
                    "*Step 2 — Your team connects their calendars:*\n"
                    "Each person connects Google Calendar once (30 seconds). After that, "
                    "every confirmed commitment auto-blocks focus time for them — no manual entry ever.\n\n"
                    "*Step 3 — Watch the culture shift:*\n"
                    "Every Sunday evening your team receives their personal integrity score. "
                    "You'll see the org-wide view in your admin dashboard."
                ),
            },
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Open Dashboard"},
                    "style": "primary",
                    "action_id": "open_dashboard",
                    "url": dashboard_url,
                },
            ],
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    "*Privacy — what we do and don't do with your data:*\n"
                    "• I only see messages in channels I've been explicitly invited to\n"
                    "• Messages are analyzed by Groq AI (groq.com) — Groq does not train on customer data\n"
                    "• I store the commitment *summary* only — not your team's full message content\n"
                    "• Every workspace's data is fully isolated — nothing is shared between organizations\n"
                    "• Any user can delete their data with `/cc delete`\n"
                    f"• Full privacy policy: {settings.app_base_url}/privacy"
                ),
            },
        },
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": (
                        "Commitment Crawler · You're the workspace admin. "
                        "Your team will be onboarded automatically as their first commitment is detected."
                    ),
                }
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
    snippet = commitment_snippet[:120] + "…" if len(commitment_snippet) > 120 else commitment_snippet

    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*Hey — I just caught something you said in #{channel_name}:*\n"
                    f"_\"{snippet}\"_\n\n"
                    "That sounds like a commitment. I'm *Commitment Crawler* — I track "
                    "promises your team makes in Slack and automatically block time on "
                    "your calendar so nothing slips through."
                ),
            },
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    "*One-time setup — takes 30 seconds:*\n"
                    "Connect your Google Calendar so I can automatically block focus time "
                    "for every commitment you confirm. You'll only need to do this once."
                ),
            },
            "accessory": {
                "type": "button",
                "text": {"type": "plain_text", "text": "Connect Google Calendar"},
                "style": "primary",
                "url": calendar_link,
                "action_id": "connect_calendar",
            },
        },
        {"type": "divider"},
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": (
                        "*Your privacy:* I only see channels I've been invited to. "
                        "I store commitment summaries only — not your full messages. "
                        "Your data never leaves your workspace's isolated storage. "
                        "Type `/cc privacy` for full details or `/cc delete` to remove your data."
                    ),
                }
            ],
        },
    ]

    try:
        await client.chat_postMessage(
            channel=user_id,
            text="Hey — I caught a commitment you made in Slack.",
            blocks=blocks,
        )
        logfire.info("Employee intro DM sent", user=user_id)
    except Exception as exc:  # noqa: BLE001
        logfire.error("Employee intro DM failed", user=user_id, error=str(exc))


# ── Calendar connected DM ─────────────────────────────────────────────────────

async def send_calendar_connected_dm(
    user_id: str,
    bot_token: str,
) -> None:
    """
    Sent immediately after a user successfully connects their Google Calendar.
    Confirms the connection and sets expectations.
    """
    client = AsyncWebClient(token=bot_token)
    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    "*Google Calendar connected!*\n\n"
                    "From now on, every commitment you confirm in Slack will "
                    "automatically get a focus block on your calendar — no extra steps.\n\n"
                    "Any commitments you've already confirmed have been retroactively "
                    "scheduled as well. You're all set."
                ),
            },
        },
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": "Commitment Crawler · Type `/cc status` to see your open commitments.",
                }
            ],
        },
    ]

    try:
        await client.chat_postMessage(
            channel=user_id,
            text="Your Google Calendar is now connected to Commitment Crawler.",
            blocks=blocks,
        )
        logfire.info("Calendar connected DM sent", user=user_id)
    except Exception as exc:  # noqa: BLE001
        logfire.error("Calendar connected DM failed", user=user_id, error=str(exc))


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
