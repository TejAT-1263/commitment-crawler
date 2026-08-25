"""
services/notifier.py — Sends one-tap confirmation DMs to the user via Slack.

Uses Slack Block Kit interactive messages so the user can tap "Block Calendar"
(confirm) or "Dismiss" without ever leaving Slack.
"""
import logfire
from datetime import datetime, timezone
from typing import Optional
from slack_sdk.web.async_client import AsyncWebClient

from config import settings
from schemas.commitment import CommitmentExtraction, UrgencyTier

URGENCY_LABEL = {
    UrgencyTier.HIGH:   "High urgency",
    UrgencyTier.MEDIUM: "Medium urgency",
    UrgencyTier.LOW:    "Low urgency",
}


def _get_slack_client() -> AsyncWebClient:
    return AsyncWebClient(token=settings.slack_bot_token)


def _format_deadline(dt: Optional[datetime], user_tz: str = "UTC") -> str:
    """
    Cross-platform deadline formatter — avoids Linux-only %-d / %-I codes.
    Converts the UTC datetime to the user's local timezone before formatting
    so the displayed time matches what the user expects (e.g. 5:00 PM IST not 11:30 AM UTC).
    Returns e.g. "Friday, 23 May 2026 at 5:00 PM"
    """
    if not dt:
        return ""
    import pytz
    try:
        tz_obj = pytz.timezone(user_tz)
    except Exception:
        tz_obj = pytz.utc
    local_dt = dt.astimezone(tz_obj)
    weekday  = local_dt.strftime("%A")
    day      = str(local_dt.day)
    month    = local_dt.strftime("%b %Y")
    hour     = str(int(local_dt.strftime("%I")))
    minute   = local_dt.strftime("%M")
    ampm     = local_dt.strftime("%p")
    return f"{weekday}, {day} {month} at {hour}:{minute} {ampm}"


def _build_confirmation_blocks(
    extraction: CommitmentExtraction,
    record_id: str,
    deadline_str: str,
    calendar_available: bool = True,
    user_tz: str = "UTC",
    is_new_user: bool = False,
) -> list[dict]:
    urgency_label = URGENCY_LABEL.get(extraction.urgency_classification, "")
    now_utc = datetime.now(timezone.utc)
    if extraction.deadline and extraction.deadline < now_utc:
        deadline_text = f"{deadline_str}  ⚠️ _This time has already passed_"
    else:
        deadline_text = deadline_str if deadline_str else "No fixed deadline"
    recipient     = extraction.recipient_identity or "your contact"
    snippet       = (extraction.raw_context_snippet or "")[:140]

    lines = [f"*{extraction.task_summary}*"]
    if extraction.recipient_identity:
        lines.append(f"For: {recipient}")
    lines.append(f"Deadline: {deadline_text}")
    if urgency_label:
        lines.append(f"Priority: {urgency_label}")
    if snippet:
        lines.append(f'\n_"{snippet}"_')

    if calendar_available:
        confirm_btn = {
            "type": "button",
            "text": {"type": "plain_text", "text": "Block Calendar"},
            "style": "primary",
            "action_id": "confirm_commitment",
            "value": record_id,
        }
        context_text = f"Commitment Crawler · Confidence {extraction.confidence_score:.0%}"
    else:
        confirm_btn = {
            "type": "button",
            "text": {"type": "plain_text", "text": "Got it"},
            "style": "primary",
            "action_id": "confirm_commitment_free",
            "value": record_id,
        }
        context_text = (
            f"Commitment Crawler · Confidence {extraction.confidence_score:.0%} · "
            "_Calendar blocking available on paid plans_"
        )

    blocks: list[dict] = []

    # First-time user: brief intro at the top so they know what's happening
    if is_new_user:
        blocks.append({
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": "👋 *Commitment Crawler* caught something you said. Confirm it to track it — only you see this."}],
        })

    blocks += [
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": "\n".join(lines)},
        },
        {
            "type": "actions",
            "elements": [
                confirm_btn,
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Dismiss"},
                    "action_id": "dismiss_commitment",
                    "value": record_id,
                },
            ],
        },
        {
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": context_text}],
        },
    ]

    return blocks


async def send_confirmation_dm(
    user_id: str,
    extraction: CommitmentExtraction,
    record_id: str,
    channel_id: str = "",
    slack_client: Optional[AsyncWebClient] = None,
    calendar_available: bool = True,
    thread_ts: str = "",
    user_tz: str = "UTC",
    is_new_user: bool = False,
) -> bool:
    """
    Send a one-tap confirmation to the user.

    When channel_id is provided, sends an ephemeral message in the channel
    where the commitment was detected — visible only to this user, no DM
    badge, no inbox clutter.

    Falls back to a DM if channel_id is not available.
    """
    client = slack_client or _get_slack_client()
    deadline_str = _format_deadline(extraction.deadline, user_tz=user_tz)
    blocks = _build_confirmation_blocks(extraction, record_id, deadline_str, calendar_available=calendar_available, user_tz=user_tz, is_new_user=is_new_user)

    fallback_text = f"Commitment detected: {extraction.task_summary}"

    # DM channels (D...) and group DMs / MPIMs (G... without a channel invite)
    # don't support chat_postEphemeral — must use chat_postMessage instead.
    is_dm = channel_id.startswith("D") if channel_id else False
    is_mpim = channel_id.startswith("G") if channel_id else False

    print(f"[notifier] sending to user={user_id} channel={channel_id or 'DM'} "
          f"is_dm={is_dm} is_mpim={is_mpim} task={extraction.task_summary!r}")
    async def _send_via_dm() -> bool:
        """Fallback: open a bot DM and post there instead."""
        try:
            dm_resp = await client.conversations_open(users=[user_id])
            bot_dm_id = dm_resp["channel"]["id"]
            response = await client.chat_postMessage(
                channel=bot_dm_id,
                text=fallback_text,
                blocks=blocks,
            )
            ok = bool(response.get("ok"))
            print(f"[notifier] DM fallback sent ok={ok}")
            return ok
        except Exception as dm_exc:  # noqa: BLE001
            print(f"[notifier] DM fallback also FAILED user={user_id}: {dm_exc}")
            logfire.error("DM fallback failed", user_id=user_id, error=str(dm_exc))
            return False

    try:
        with logfire.span("send_confirmation_notification", user_id=user_id):
            if channel_id and not is_dm:
                # Channel — use ephemeral (only sender sees it, no inbox clutter)
                kwargs: dict = {
                    "channel": channel_id,
                    "user": user_id,
                    "text": fallback_text,
                    "blocks": blocks,
                }
                if thread_ts:
                    kwargs["thread_ts"] = thread_ts
                response = await client.chat_postEphemeral(**kwargs)
                ok = bool(response.get("ok"))
                print(f"[notifier] ephemeral sent ok={ok}")
                if not ok:
                    # Ephemeral rejected (bot not in channel, etc.) — fall back to DM
                    print(f"[notifier] ephemeral not ok, falling back to DM")
                    return await _send_via_dm()
                return ok
            elif channel_id and is_dm:
                # User-to-user DM — bot can't post there; open bot DM instead
                return await _send_via_dm()
            else:
                # No channel at all — go straight to bot DM
                return await _send_via_dm()
    except Exception as exc:  # noqa: BLE001
        print(f"[notifier] ephemeral FAILED for {user_id}: {type(exc).__name__}: {exc}")
        logfire.error("Ephemeral failed, trying DM fallback", user_id=user_id, error=str(exc))
        # Don't give up — try the DM fallback
        return await _send_via_dm()


async def send_deadline_reminder(
    user_id: str,
    record_id: str,
    task_summary: str,
    hours_left: float,
    slack_client: Optional[AsyncWebClient] = None,
) -> bool:
    """
    Pre-deadline nudge — sent while there is still time to act.

    Framed forward ("still on track?"), never backward ("did you miss this?").
    A reminder that arrives before the deadline is an intervention; the same
    words after the deadline are a reprimand, and reprimands make people
    dismiss the tool rather than do the work.

    Same one-tap actions as the post-deadline follow-up so the muscle memory
    is identical.
    """
    client = slack_client or _get_slack_client()
    when = ("in under an hour" if hours_left < 1
            else f"in about {int(round(hours_left))} hours")
    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*Still on track?*\n"
                    f"*{task_summary}* is due {when}."
                ),
            },
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Already done"},
                    "style": "primary",
                    "action_id": "mark_completed",
                    "value": record_id,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Push to tomorrow"},
                    "action_id": "delay_commitment",
                    "value": record_id,
                },
            ],
        },
        {
            "type": "context",
            "elements": [
                {"type": "mrkdwn", "text": "Only you can see this."},
            ],
        },
    ]
    try:
        with logfire.span("send_deadline_reminder", user_id=user_id):
            await client.chat_postMessage(
                channel=user_id,
                text=f"Reminder: {task_summary} is due {when}",
                blocks=blocks,
            )
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[notifier] send_deadline_reminder FAILED user={user_id}: {exc}")
        logfire.error("Deadline reminder failed", user_id=user_id, error=str(exc))
        return False


async def send_accountability_followup(
    user_id: str,
    record_id: str,
    task_summary: str,
    slack_client: Optional[AsyncWebClient] = None,
) -> bool:
    """
    Proactive accountability check-in — sent when a calendar block expires.
    "Your block just ended. Did you get this done?"
    """
    client = slack_client or _get_slack_client()
    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"*Did you get this done?*\n"
                    f"Your focus block for *{task_summary}* just ended.\n"
                    "Mark it complete or push it to tomorrow."
                ),
            },
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Yes, done"},
                    "style": "primary",
                    "action_id": "mark_completed",
                    "value": record_id,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Push to tomorrow"},
                    "action_id": "delay_commitment",
                    "value": record_id,
                },
            ],
        },
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": "Commitment Crawler · Keeping you accountable",
                }
            ],
        },
    ]

    try:
        response = await client.chat_postMessage(
            channel=user_id,
            text=f"Did you get this done? — {task_summary}",
            blocks=blocks,
        )
        return bool(response.get("ok"))
    except Exception as exc:  # noqa: BLE001
        logfire.error("Failed to send followup", user_id=user_id, error=str(exc))
        return False
