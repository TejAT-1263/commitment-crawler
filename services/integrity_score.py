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
    get_effective_plan,
    save_integrity_score,
    PLAN_CONFIG,
)
from config import settings


# ── Per-user digest ────────────────────────────────────────────────────────────

async def send_user_integrity_digest(
    slack_user_id: str,
    org_id: str,
    bot_token: str,
) -> None:
    """
    Send the weekly integrity score DM to a single user and persist the snapshot.
    """
    from datetime import datetime, timezone, timedelta
    stats = await get_weekly_stats(user_id=slack_user_id, org_id=org_id)
    total     = stats["total"]
    completed = stats["completed"]
    open_loops = stats.get("open_loops", [])

    if total == 0:
        return   # No commitments this week — don't send noise

    score = round((completed / total) * 100)

    # Persist snapshot for trend tracking
    now = datetime.now(timezone.utc)
    week_start = (now - timedelta(days=now.weekday() + 1)).strftime("%Y-%m-%d")  # last Sunday
    await save_integrity_score(
        org_id=org_id,
        user_id=slack_user_id,
        week_start=week_start,
        total=total,
        completed=completed,
    )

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
    Workspace / Professional plans also send the admin an org-wide summary.
    Skipped for sandbox orgs — integrity scores are a paid feature.
    """
    plan_key = get_effective_plan(org)
    plan_cfg = PLAN_CONFIG.get(plan_key, {})
    if not plan_cfg.get("integrity_scores", False):
        return  # sandbox / lapsed plan doesn't get weekly scores

    org_id    = org["id"]
    bot_token = org["bot_token"]
    team_name = org["slack_team_name"]

    user_ids = await get_all_org_user_ids(org_id)
    logfire.info("Sending integrity digests", org=team_name, users=len(user_ids))

    # Per-user personal digest
    all_stats = []
    for slack_user_id in user_ids:
        try:
            stats = await get_weekly_stats(user_id=slack_user_id, org_id=org_id)
            all_stats.append((slack_user_id, stats))
            await send_user_integrity_digest(
                slack_user_id=slack_user_id,
                org_id=org_id,
                bot_token=bot_token,
            )
        except Exception as exc:  # noqa: BLE001
            logfire.error("Digest failed for user", user=slack_user_id, error=str(exc))

    # Admin org summary (Workspace plan only — admin_dashboard feature)
    if plan_cfg.get("admin_dashboard", False):
        admin_id = org.get("admin_slack_user_id", "")
        if admin_id and all_stats:
            await _send_admin_org_digest(
                admin_slack_id=admin_id,
                team_name=team_name,
                bot_token=bot_token,
                user_stats=all_stats,
            )


async def _send_admin_org_digest(
    admin_slack_id: str,
    team_name: str,
    bot_token: str,
    user_stats: list[tuple[str, dict]],
) -> None:
    """Send the org-wide weekly summary to the workspace admin."""
    from slack_sdk.web.async_client import AsyncWebClient

    total_all = sum(s["total"] for _, s in user_stats)
    completed_all = sum(s["completed"] for _, s in user_stats)
    open_all = total_all - completed_all
    score_all = round((completed_all / total_all * 100) if total_all else 100)

    active_users = sum(1 for _, s in user_stats if s["total"] > 0)

    emoji = "🏆" if score_all >= 90 else "✅" if score_all >= 75 else "⚠️"

    # Top open loops across the team (up to 5)
    open_loops = []
    for _, s in user_stats:
        open_loops.extend(s.get("open_loops", []))
    open_loops = open_loops[:5]

    open_text = ""
    if open_loops:
        open_text = "\n\n*Team open loops:*\n" + "\n".join(f"• {t}" for t in open_loops)

    blocks = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": f"{emoji} {team_name} — Weekly Team Score", "emoji": True},
        },
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*Team integrity score: {score_all}%*\n"
                    f"{completed_all} of {total_all} commitments completed across {active_users} active members."
                    f"{open_text}"
                ),
            },
        },
        {
            "type": "context",
            "elements": [
                {"type": "mrkdwn", "text": "Commitment Crawler · Admin digest · Delivered every Sunday"}
            ],
        },
    ]

    try:
        client = AsyncWebClient(token=bot_token)
        await client.chat_postMessage(
            channel=admin_slack_id,
            text=f"Team integrity score this week: {score_all}%",
            blocks=blocks,
        )
        logfire.info("Admin org digest sent", admin=admin_slack_id, score=score_all)
    except Exception as exc:
        logfire.error("Admin org digest failed", admin=admin_slack_id, error=str(exc))
