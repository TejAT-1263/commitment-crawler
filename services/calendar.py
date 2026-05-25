"""
services/calendar.py — Google Calendar integration via Composio.

Composio handles OAuth for us. The user connects their Google account once at
setup via: /connect-calendar route.
After that, every call uses their stored entity credentials.
"""
import asyncio
import logfire
from datetime import datetime, timedelta, timezone
from typing import Optional

try:
    from composio import Composio as _Composio
    _COMPOSIO_AVAILABLE = True
except ImportError:
    _COMPOSIO_AVAILABLE = False
    _Composio = None  # type: ignore[assignment,misc]

from config import settings
from db.client import update_commitment_status, get_commitment
from schemas.commitment import CommitmentRecord, UrgencyTier

GCAL_CREATE_EVENT = "GOOGLECALENDAR_CREATE_EVENT"


def _get_client():
    return _Composio(api_key=settings.composio_api_key)


def _estimate_duration_minutes(urgency: UrgencyTier, is_meeting: bool = False) -> int:
    """
    Estimate a sensible block duration.
    Meetings default to 30 min (typical sync); tasks scale with urgency.
    """
    if is_meeting:
        return 30
    return {
        UrgencyTier.HIGH:   30,
        UrgencyTier.MEDIUM: 45,
        UrgencyTier.LOW:    60,
    }.get(urgency, 45)


def _resolve_start_time(record: CommitmentRecord) -> datetime:
    """
    Determine the calendar block start time.
    Meetings: start AT the stated time.
    Tasks: block starts 1 hour before deadline so work gets done first.
    No deadline → fallback based on urgency.
    """
    now = datetime.now(timezone.utc)
    is_meeting = getattr(record, "is_meeting", False)

    if record.deadline:
        if is_meeting:
            return record.deadline
        proposed = record.deadline - timedelta(hours=1)
        return proposed if proposed > now else now + timedelta(hours=1)

    if record.urgency_classification == UrgencyTier.HIGH:
        return now + timedelta(hours=2)

    tomorrow_9am = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    if record.urgency_classification == UrgencyTier.MEDIUM:
        return tomorrow_9am

    return (now + timedelta(days=3)).replace(hour=9, minute=0, second=0, microsecond=0)


async def _get_user_timezone(user_id: str, bot_token: str) -> str:
    """
    Fetch the user's IANA timezone from their Slack profile.
    Falls back to UTC if lookup fails.
    """
    if not bot_token:
        return "UTC"
    try:
        from slack_sdk.web.async_client import AsyncWebClient
        client = AsyncWebClient(token=bot_token)
        resp = await client.users_info(user=user_id)
        tz = resp.get("user", {}).get("tz", "")
        if tz:
            return tz
    except Exception as exc:
        print(f"[calendar] timezone lookup failed for {user_id}: {exc}")
    return "UTC"


async def _resolve_recipient_email(recipient_identity: str, bot_token: str) -> Optional[str]:
    """
    Try to find the recipient's email by matching their name against Slack members.
    Returns email string if found, None otherwise.
    """
    if not recipient_identity or not bot_token:
        return None
    try:
        from slack_sdk.web.async_client import AsyncWebClient
        client = AsyncWebClient(token=bot_token)
        resp = await client.users_list()
        name_lower = recipient_identity.lower().strip()
        for member in resp.get("members", []):
            if member.get("deleted") or member.get("is_bot"):
                continue
            profile = member.get("profile", {})
            display = (profile.get("display_name") or "").lower()
            real    = (profile.get("real_name") or "").lower()
            first   = (profile.get("first_name") or "").lower()
            email   = profile.get("email", "")
            if email and (name_lower in display or name_lower in real or name_lower == first):
                return email
    except Exception as exc:
        print(f"[calendar] recipient email lookup failed: {exc}")
    return None


def _format_dt(dt: Optional[datetime]) -> str:
    """Cross-platform datetime formatter — no platform-specific %-d codes."""
    if not dt:
        return ""
    hour = int(dt.strftime("%I"))  # 1-12
    ampm = dt.strftime("%p")
    minute = dt.strftime("%M")
    day = dt.day
    return dt.strftime(f"{day} %b %Y") + f" at {hour}:{minute} {ampm}"


def _build_event_title(record: CommitmentRecord) -> str:
    """
    Human-readable event title.
    Tasks: "Send proposal to Sarah"  (clean action phrase)
    Meetings: "Call with Sarah" or just the task summary if it already reads naturally
    """
    task = record.task_summary.strip()
    if not task:
        return "Committed task"

    is_meeting = getattr(record, "is_meeting", False)
    recipient = (record.recipient_identity or "").strip()

    # Avoid duplicating recipient if already in task summary
    if is_meeting:
        lower = task.lower()
        if recipient and recipient.lower() not in lower:
            # Prefix as "Call/Sync with X" only if task doesn't already describe the meeting
            if any(w in lower for w in ("call", "sync", "meet", "schedule", "catch", "demo")):
                return task  # already descriptive
            return f"{task} with {recipient}" if recipient else task
        return task

    # For deliverable tasks, include recipient if not already in summary
    if recipient and recipient.lower() not in task.lower():
        return f"{task} — for {recipient}"
    return task


def _build_event_description(record: CommitmentRecord) -> str:
    """
    Useful, human-readable description that gives full context inside Google Calendar.
    """
    parts = []

    if record.recipient_identity:
        parts.append(f"For: {record.recipient_identity}")

    if record.deadline:
        parts.append(f"Deadline: {_format_dt(record.deadline)}")

    if record.raw_context_snippet:
        parts.append(f'\nWhat you committed to:\n"{record.raw_context_snippet}"')

    is_meeting = getattr(record, "is_meeting", False)
    if is_meeting:
        parts.append("\nThis calendar event was created automatically by Commitment Crawler.")
    else:
        parts.append(
            "\nThis focus block was created automatically by Commitment Crawler "
            "to make sure you have time to deliver.\n\n"
            "When you're done, mark it complete in Slack: /cc status"
        )

    return "\n".join(parts)


async def schedule_commitment_block(
    record_id: str,
    user_id: str,
    entity_id: str = "default",
    bot_token: str = "",
) -> Optional[str]:
    """
    Creates a Google Calendar event for the confirmed commitment.
    For meetings, adds a Google Meet link and invites the recipient.
    """
    record = await get_commitment(record_id)
    if not record:
        logfire.error("schedule_commitment_block: record not found", record_id=record_id)
        return None

    # Idempotency guard — if a calendar event already exists for this commitment,
    # return the existing event_id rather than creating a duplicate.
    if getattr(record, "calendar_event_id", None):
        print(f"[calendar] already blocked record={record_id} event_id={record.calendar_event_id} — skipping duplicate")
        return record.calendar_event_id

    is_meeting = getattr(record, "is_meeting", False)
    start_time = _resolve_start_time(record)
    duration   = _estimate_duration_minutes(record.urgency_classification, is_meeting)

    event_title       = _build_event_title(record)
    event_description = _build_event_description(record)

    # Resolve user timezone + recipient email in parallel
    user_tz, recipient_email = await asyncio.gather(
        _get_user_timezone(user_id, bot_token),
        _resolve_recipient_email(record.recipient_identity or "", bot_token),
    )

    # Strip tzinfo so Composio interprets the raw time in the user's local timezone
    local_start = start_time.replace(tzinfo=None)

    event_args: dict = {
        "summary":               event_title,
        "description":           event_description,
        "start_datetime":        local_start.strftime("%Y-%m-%dT%H:%M:%S"),
        "timezone":              user_tz,
        "event_duration_hour":   duration // 60,
        "event_duration_minutes": duration % 60,
        "create_meeting_room":   is_meeting,
    }
    if recipient_email:
        event_args["attendees"] = [recipient_email]

    print(
        f"[calendar] creating block record={record_id} user={user_id} entity={entity_id} "
        f"title={event_title!r} start={start_time.isoformat()} tz={user_tz} "
        f"meeting={is_meeting} attendee={recipient_email or 'none'}"
    )

    try:
        client = _get_client()
        loop = asyncio.get_running_loop()
        _eid = entity_id
        _ea  = event_args
        with logfire.span("create_calendar_event", record_id=record_id, user=user_id):
            # Composio SDK is synchronous and blocks for 3–15 seconds.
            # Run in thread pool with a hard timeout so it never hangs forever.
            result = await asyncio.wait_for(
                loop.run_in_executor(
                    None,
                    lambda: client.tools.execute(
                        GCAL_CREATE_EVENT,
                        arguments=_ea,
                        user_id=_eid,
                        dangerously_skip_version_check=True,
                    ),
                ),
                timeout=30.0,
            )

        outer = result if isinstance(result, dict) else (result.data if hasattr(result, "data") else {})
        response_data = outer.get("data", {}).get("response_data", {})
        event_id = response_data.get("id") or outer.get("data", {}).get("id")

        if event_id:
            await update_commitment_status(record_id=record_id, calendar_event_id=event_id)
            print(f"[calendar] event created event_id={event_id}")
            logfire.info("Calendar block created", event_id=event_id, record_id=record_id)
        else:
            print(f"[calendar] could not extract event_id — successful={outer.get('successful')}")
        return event_id

    except Exception as exc:  # noqa: BLE001
        print(f"[calendar] schedule_commitment_block FAILED: {type(exc).__name__}: {exc}")
        logfire.error("Calendar block failed", record_id=record_id, error=str(exc))
        return None


async def reschedule_to_tomorrow(
    record: CommitmentRecord,
    user_id: str,
    entity_id: str = "default",
    bot_token: str = "",
) -> Optional[str]:
    """
    Pushes a delayed commitment to the next morning at 9 AM in the user's timezone.
    Called when user taps "Push to tomorrow".
    """
    user_tz = await _get_user_timezone(user_id, bot_token) if bot_token else "UTC"

    now = datetime.now(timezone.utc)
    start_time = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
    duration   = _estimate_duration_minutes(record.urgency_classification)

    event_title = _build_event_title(record)
    description = (
        f"Rescheduled to tomorrow.\n\n"
        + _build_event_description(record)
    )

    try:
        client = _get_client()
        result = client.tools.execute(
            GCAL_CREATE_EVENT,
            arguments={
                "summary":                event_title,
                "description":            description,
                "start_datetime":         start_time.strftime("%Y-%m-%dT%H:%M:%S"),
                "timezone":               user_tz,
                "event_duration_hour":    duration // 60,
                "event_duration_minutes": duration % 60,
                "create_meeting_room":    False,
            },
            user_id=entity_id,
            dangerously_skip_version_check=True,
        )
        outer = result if isinstance(result, dict) else (result.data if hasattr(result, "data") else {})
        event_id = outer.get("data", {}).get("response_data", {}).get("id") or outer.get("data", {}).get("id")
        if event_id and record.id:
            # Update both calendar_event_id AND deadline so the accountability loop
            # uses the rescheduled time and doesn't re-fire on the old deadline
            new_deadline = start_time.replace(hour=9, minute=0, second=0, microsecond=0)
            await update_commitment_status(
                record_id=record.id,
                calendar_event_id=event_id,
                deadline=new_deadline,
            )
        return event_id
    except Exception as exc:  # noqa: BLE001
        print(f"[calendar] reschedule_to_tomorrow failed: {exc}")
        logfire.error("Reschedule failed", record_id=record.id, error=str(exc))
        return None
