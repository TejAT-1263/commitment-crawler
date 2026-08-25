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
from security import make_calendar_token


# ── Admin welcome DM ──────────────────────────────────────────────────────────

async def send_admin_welcome_dm(
    admin_user_id: str,
    team_name: str,
    bot_token: str,
    team_id: str = "",
    plan: str = "sandbox",
) -> None:
    """
    Sent to the workspace admin immediately after install.
    Copy is honest about what the current plan includes.
    Dashboard link goes to /app — no tokens in DMs.
    """
    client = AsyncWebClient(token=bot_token)
    dashboard_url = f"{settings.app_base_url}/app"

    is_paid = plan not in ("sandbox", "")

    step2 = (
        "*Step 2 — Your team connects their calendars:*\n"
        "Each person connects Google Calendar once (30 seconds). After that, "
        "every confirmed commitment auto-blocks focus time for them — no manual entry ever."
        if is_paid else
        "*Step 2 — Your team confirms their commitments:*\n"
        "Each person gets a private in-channel popup when they make a commitment. "
        "One tap to confirm — nobody else in the channel sees it."
    )

    step3 = (
        "*Step 3 — Watch the culture shift:*\n"
        "Every Sunday evening your team gets a personal integrity score. "
        "You'll see the org-wide view in your dashboard."
        if is_paid else
        "*Step 3 — Upgrade for the full experience:*\n"
        "Calendar auto-blocking, accountability follow-ups, and weekly integrity scores "
        f"are available on paid plans. <{settings.app_base_url}/app|Upgrade from your dashboard →>"
    )

    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*Welcome to Commitment Crawler, {team_name}!* 👋\n\n"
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
                    f"{step2}\n\n"
                    f"{step3}"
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
                    "• Messages are analyzed by our AI extraction layer using OpenAI-compatible providers for reliability\n"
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
                        "Your team will be onboarded automatically as their first commitment is detected. "
                        "Type `/cc help` for available commands."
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
    calendar_available: bool = True,
) -> None:
    """
    Sent the very first time we detect a commitment from a new employee.
    Introduces the bot naturally in context of the commitment just detected.
    """
    client = AsyncWebClient(token=bot_token)
    token = make_calendar_token(user_id, team_id)
    calendar_link = f"{settings.app_base_url}/connect-calendar?token={token}"
    snippet = commitment_snippet[:120] + "…" if len(commitment_snippet) > 120 else commitment_snippet

    intro_text = (
        f"*Hey — I just caught something you said in #{channel_name}:*\n"
        f"_\"{snippet}\"_\n\n"
        "That sounds like a commitment. I'm *Commitment Crawler* — I track "
        "promises your team makes in Slack and automatically block time on "
        "your calendar so nothing slips through."
        if calendar_available else
        f"*Hey — I just caught something you said in #{channel_name}:*\n"
        f"_\"{snippet}\"_\n\n"
        "That sounds like a commitment. I'm *Commitment Crawler* — I silently track "
        "promises your team makes in Slack and send you a private one-tap confirmation. "
        "Only you see it. Nobody else in the channel knows."
    )

    setup_block: dict
    if calendar_available:
        setup_block = {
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
        }
    else:
        setup_block = {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    "*How it works:*\n"
                    "When you make a commitment, I'll send you a private in-channel popup. "
                    "Tap *Got it* to confirm — I'll track it for you.\n\n"
                    "Type `/cc status` any time to see your open commitments."
                ),
            },
        }

    blocks = [
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": intro_text},
        },
        {"type": "divider"},
        setup_block,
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


# ── App Home tab ─────────────────────────────────────────────────────────────

async def publish_app_home(
    user_id: str,
    team_id: str,
    bot_token: str,
    calendar_connected: bool = False,
    open_commitment_count: int = 0,
) -> None:
    """
    Publish a rich Home tab view when a user opens the app in Slack's left rail.
    Personalised with their calendar status and open commitment count.
    """
    client = AsyncWebClient(token=bot_token)
    dashboard_url = f"{settings.app_base_url}/app"
    token = make_calendar_token(user_id, team_id)
    calendar_url = f"{settings.app_base_url}/connect-calendar?token={token}"

    # ── Status card ───────────────────────────────────────────────────────────
    cal_status  = "✅ Connected" if calendar_connected else "❌ Not connected"
    commit_text = (
        f"{open_commitment_count} open" if open_commitment_count > 0
        else "None — clean slate"
    )
    status_text = f"*Calendar:* {cal_status}    |    *Open commitments:* {commit_text}"

    # ── CTA buttons ───────────────────────────────────────────────────────────
    cta_elements: list[dict] = [
        {
            "type": "button",
            "text": {"type": "plain_text", "text": "Open Dashboard", "emoji": False},
            "style": "primary",
            "action_id": "home_open_dashboard",
            "url": dashboard_url,
        },
    ]
    if not calendar_connected:
        cta_elements.append({
            "type": "button",
            "text": {"type": "plain_text", "text": "Connect Google Calendar", "emoji": False},
            "action_id": "home_connect_calendar",
            "url": calendar_url,
        })

    blocks: list[dict] = [
        # Header
        {
            "type": "header",
            "text": {"type": "plain_text", "text": "Commitment Crawler", "emoji": True},
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "Accountability built into Slack — no extra tools, no workflow changes.",
            },
        },
        {"type": "divider"},
        # Personal status
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"*Your status*\n{status_text}"},
        },
        {"type": "divider"},
        # How it works — 3 steps
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": "*How commitment tracking works*",
            },
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    "*1️⃣  Someone says something in Slack*\n"
                    "No special syntax — just talk naturally:\n"
                    "> _\"I'll send the proposal by end of week\"_\n"
                    "> _\"I'm going to review the PR by tomorrow EOD\"_\n"
                    "> _\"I'll set up the kick-off meeting this Thursday\"_"
                ),
            },
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    "*2️⃣  You get a private one-tap confirmation*\n"
                    "Only you see it — nobody else in the channel. "
                    "One tap confirms the commitment."
                ),
            },
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    "*3️⃣  Your calendar gets blocked automatically*\n"
                    "Focus time is reserved so the commitment doesn't slip. "
                    "Connect Google Calendar once — every future commitment is auto-blocked."
                ),
            },
        },
        {"type": "divider"},
        # Slash commands
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    "*Slash commands*\n"
                    "`/cc status` — your open commitments\n"
                    "`/cc week` — integrity score this week\n"
                    "`/cc connect` — link Google Calendar\n"
                    "`/cc done [task]` — mark something complete\n"
                    "`/cc dismiss [task]` — remove a commitment\n"
                    "`/cc help` — full command reference"
                ),
            },
        },
        {"type": "divider"},
        # CTA
        {"type": "actions", "elements": cta_elements},
        # Footer
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": (
                        "I only monitor channels I've been invited to  ·  "
                        "I store commitment summaries only — not full message text  ·  "
                        "`/cc privacy` for data details"
                    ),
                }
            ],
        },
    ]

    try:
        await client.views_publish(
            user_id=user_id,
            view={"type": "home", "blocks": blocks},
        )
        logfire.info("App Home published", user=user_id)
    except Exception as exc:  # noqa: BLE001
        logfire.error("App Home publish failed", user=user_id, error=str(exc))


# ── Channel intro (posted when bot is invited) ────────────────────────────────

async def send_channel_intro(channel_id: str, bot_token: str) -> None:
    """
    Posted publicly to a channel the first time the bot is invited.
    Explains what triggers commitment detection so the whole team knows.
    """
    client = AsyncWebClient(token=bot_token)

    blocks: list[dict] = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    "*👋 Commitment Crawler is now in this channel.*\n\n"
                    "I track commitments your team makes here — automatically. "
                    "When someone says something that sounds like a promise or a task, "
                    "I'll send them a *private* one-tap confirmation. "
                    "Nobody else in the channel sees it."
                ),
            },
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    "*What I detect — just talk naturally:*\n"
                    "• _\"I'll send the proposal by end of week\"_\n"
                    "• _\"I'm going to review this by tomorrow\"_\n"
                    "• _\"I'll finish the implementation by Friday\"_\n"
                    "• _\"I'll set up the kick-off meeting this Thursday\"_\n"
                    "• _\"I can have the design ready by Monday\"_"
                ),
            },
        },
        {"type": "divider"},
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    "*Key commands (run these in any channel):*\n"
                    "`/cc status` — see your open commitments\n"
                    "`/cc week` — your integrity score this week\n"
                    "`/cc connect` — link Google Calendar to auto-block focus time\n"
                    "`/cc help` — full command reference"
                ),
            },
        },
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": (
                        "Commitment Crawler  ·  "
                        "I store commitment *summaries* only — not full messages  ·  "
                        "Any user can remove their data with `/cc delete`"
                    ),
                }
            ],
        },
    ]

    try:
        await client.chat_postMessage(
            channel=channel_id,
            text="Commitment Crawler is now in this channel — I'll track commitments automatically.",
            blocks=blocks,
        )
        logfire.info("Channel intro posted", channel=channel_id)
    except Exception as exc:  # noqa: BLE001
        logfire.error("Channel intro failed", channel=channel_id, error=str(exc))


# ── Calendar connected DM ─────────────────────────────────────────────────────

async def send_calendar_connected_dm(
    user_id: str,
    bot_token: str,
    blocked_tasks: list[str] | None = None,
) -> None:
    """
    Sent immediately after a user successfully connects their Google Calendar.
    Confirms the connection and sets expectations. If blocked_tasks is provided,
    lists the specific commitments that were retroactively scheduled.
    """
    client = AsyncWebClient(token=bot_token)

    if blocked_tasks:
        task_lines = "\n".join(f"  • {t}" for t in blocked_tasks)
        retro_text = (
            f"These commitments you already confirmed have been blocked on your calendar:\n{task_lines}"
        )
    else:
        retro_text = "No pending commitments to retroactively schedule — you're all set."

    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    "*Google Calendar connected!* ✅\n\n"
                    "From now on, every commitment you confirm in Slack will "
                    "automatically get a focus block on your calendar — no extra steps.\n\n"
                    f"{retro_text}"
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
