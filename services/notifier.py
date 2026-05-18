"""
services/notifier.py — Sends one-tap confirmation DMs to the user via Slack.

The "One-Tap" Paradigm from the blueprint:
  "You told Sarah you'd review the UI components by 6 PM.
   Tap 👍 to block out 45 minutes on your calendar right now."

We use Slack Block Kit interactive messages so the user can tap 👍 (confirm)
or 🗑️ (dismiss) without ever leaving Slack.
"""
import logfire
from slack_sdk.web.async_client import AsyncWebClient

from config import settings
from schemas.commitment import CommitmentExtraction, UrgencyTier

# Urgency → emoji prefix for the notification
URGENCY_EMOJI = {
    UrgencyTier.HIGH: "🔴",
    UrgencyTier.MEDIUM: "🟡",
    UrgencyTier.LOW: "🟢",
}


def _get_slack_client() -> AsyncWebClient:
    return AsyncWebClient(token=settings.slack_bot_token)


def _build_confirmation_blocks(
    extraction: CommitmentExtraction,
    record_id: str,
    deadline_str: str,
) -> list[dict]:
    """
    Build Slack Block Kit JSON for the one-tap confirmation message.
    record_id is embedded in action values so the webhook knows which
    commitment to confirm or dismiss.
    """
    urgency_emoji = URGENCY_EMOJI.get(extraction.urgency_classification, "⚪")
    deadline_text = deadline_str if deadline_str else "no fixed deadline"

    return [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"{urgency_emoji} *Commitment detected*\n"
                    f"*Task:* {extraction.task_summary}\n"
                    f"*For:* {extraction.recipient_identity or 'your contact'}\n"
                    f"*Deadline:* {deadline_text}\n"
                    f"_\"{extraction.raw_context_snippet[:120]}\"_"
                ),
            },
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "👍 Block Calendar"},
                    "style": "primary",
                    "action_id": "confirm_commitment",
                    "value": record_id,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "🗑️ Dismiss"},
                    "style": "danger",
                    "action_id": "dismiss_commitment",
                    "value": record_id,
                },
            ],
        },
        {
            "type": "context",
            "elements": [
                {
                    "type": "mrkdwn",
                    "text": f"Confidence: {extraction.confidence_score:.0%} · Commitment Crawler AI",
                }
            ],
        },
    ]


async def send_confirmation_dm(
    user_id: str,
    extraction: CommitmentExtraction,
    record_id: str,
    channel_id: str = "",
    slack_client: AsyncWebClient | None = None,
) -> bool:
    """
    Send a one-tap confirmation to the user.

    When channel_id is provided (standard case), sends an ephemeral message
    in the channel where the commitment was detected — it appears as an
    inline popup visible only to this user, with no DM badge or inbox clutter.

    Falls back to a DM if channel_id is not available.

    Args:
        user_id:      Slack user ID (e.g. "U012AB3CD")
        extraction:   The structured CommitmentExtraction object
        record_id:    The Supabase record ID embedded in button action values
        channel_id:   Channel where commitment was detected (for ephemeral)
        slack_client: Pre-built client with the org's bot token

    Returns:
        True if the message was sent successfully, False otherwise.
    """
    client = slack_client or _get_slack_client()

    deadline_str = (
        extraction.deadline.strftime("%-d %b %Y at %-I:%M %p")
        if extraction.deadline
        else ""
    )

    blocks = _build_confirmation_blocks(extraction, record_id, deadline_str)

    print(f"[notifier] sending ephemeral to user={user_id} channel={channel_id or 'DM'} task={extraction.task_summary!r}")
    try:
        with logfire.span("send_confirmation_notification", user_id=user_id):
            if channel_id:
                # Ephemeral: appears inline in the channel, only visible to this user
                # No DM badge, no inbox item — pops up right where the commitment was made
                response = await client.chat_postEphemeral(
                    channel=channel_id,
                    user=user_id,
                    text=f"Commitment detected: {extraction.task_summary}",
                    blocks=blocks,
                )
            else:
                # Fallback: DM
                response = await client.chat_postMessage(
                    channel=user_id,
                    text=f"Commitment detected: {extraction.task_summary}",
                    blocks=blocks,
                )
        print(f"[notifier] notification sent ok={response.get('ok')}")
        return bool(response.get("ok"))
    except Exception as exc:  # noqa: BLE001
        print(f"[notifier] FAILED to send notification to {user_id}: {type(exc).__name__}: {exc}")
        logfire.error("Failed to send notification", user_id=user_id, error=str(exc))
        return False


async def send_accountability_followup(user_id: str, record_id: str, task_summary: str, slack_client: AsyncWebClient | None = None) -> bool:
    """
    Proactive accountability loop — sent after a calendar block expires.
    "Your block to send the invoice just ended. Did it get done?"
    """
    client = slack_client or _get_slack_client()
    blocks = [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": (
                    f"⏰ *Check-in*\nYour scheduled block for *\"{task_summary}\"* just ended.\n"
                    "Did you get it done?"
                ),
            },
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "✅ Done"},
                    "style": "primary",
                    "action_id": "mark_completed",
                    "value": record_id,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "⏩ Push to tomorrow"},
                    "action_id": "delay_commitment",
                    "value": record_id,
                },
            ],
        },
    ]

    try:
        response = await client.chat_postMessage(
            channel=user_id, text=f"Check-in: {task_summary}", blocks=blocks
        )
        return response["ok"]
    except Exception as exc:  # noqa: BLE001
        logfire.error("Failed to send followup", user_id=user_id, error=str(exc))
        return False
