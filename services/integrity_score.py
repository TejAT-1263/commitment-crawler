"""
services/integrity_score.py — Sunday Night Integrity Score digest.

Every Sunday evening the agent sends each user a personalised DM:
  "You carried out 18 out of 19 commitments this week.
   Your integrity score is 94%. One open loop: [Follow up with Dennis]."

Also generates org-level team digests for workspace plan admins.
"""
import logfire
from slack_sdk.web.async_client import AsyncWebClient

from db.client import (
    get_all_org_user_ids,
    get_weekly_stats,
    get_org_by_team_id,
)
from config import settings


# ── Per-user digest ────────────────────────────────────────────────────────────

async def send_user_integrity_digest(
    slack_user_id: str,
    org_id: str,
    bot_token: str,
) -> None:
    """
    Send the weekly integrity score DM to a single user.
    """
    stats = await get_weekly_stats(user_id=slack_user_id, org_id=org_id)
    total     = stats["total"]
    completed = stats["completed"]
    open_loops = stats.get("open_loops", [])

    if total == 0:
        return   # No commitments this week — don't send noise

    score = round((completed / total) * 100)

    if score >= 95:
        headline_emoji = "🏆"
        headline = f"Outstanding week — {score}% follow-through."
    elif score >= 80:
        headline_emoji = "✅"
        headline = f"Solid week — {score}% follow-through."
    elif score >= 60:
        headline_emoji = "⚠️"
        headline = f"Room to improve — {score}% follow-through this week."
    else:
        headline_emoji = "🔴"
        headline = f"Tough week — {score}% follow-through. A fresh start next week."

    open_text = ""
    if open_loops:
        loop_lines = "\n".join(f"  • {t}" for t in open_loops[:5])
        open_text = f"\n\n*Open loop{'s' if len(open_loops) > 1 else ''}:*\n{loop_lines}"
        if len(open_loops) > 5:
            open_text += f"\n  _(+{len(open_loops) - 5} more)_"

    blocks = [
        {
            "type": "header",
            "text": {
                "type": "plain_text",
                "text": f"{headline_emoji} Weekly Integrity Score",
                "emoji": True,
            },
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*{headline}*\n\n"
                    f"You carried out *{completed} out of {total}* commitments this week."
                    f"{open_text}"
                ),
            },
        },
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": "Commitment Crawler · Delivered every Sunday · Type `/cc status` to see open loops anytime",
                }
            ],
        },
    ]

    client = AsyncWebClient(token=bot_token)
    try:
        await client.chat_postMessage(
            channel=slack_user_id,
            text=f"Your weekly integrity score: {score}%",
            blocks=blocks,
        )
        logfire.info("Integrity digest sent", user=slack_user_id, score=score)
    except Exception as exc:  # noqa: BLE001
        logfire.error("Integrity digest failed", user=slack_user_id, error=str(exc))


# ── Org-wide batch ─────────────────────────────────────────────────────────────

async def send_org_integrity_digests(org: dict) -> None:
    """
    Send the weekly digest to every user in an org.
    Called by the scheduler on Sunday evening.
    """
    org_id    = org["id"]
    bot_token = org["bot_token"]
    team_name = org["slack_team_name"]

    user_ids = await get_all_org_user_ids(org_id)
    logfire.info("Sending integrity digests", org=team_name, users=len(user_ids))

    for slack_user_id in user_ids:
        try:
            await send_user_integrity_digest(
                slack_user_id=slack_user_id,
                org_id=org_id,
                bot_token=bot_token,
            )
        except Exception as exc:  # noqa: BLE001
            logfire.error("Digest failed for user", user=slack_user_id, error=str(exc))
