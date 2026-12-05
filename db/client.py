"""
db/client.py — Supabase async query helpers.

All database interactions go through these functions.
Every query that touches commitments or users is scoped by org_id
to guarantee multi-tenant data isolation.
"""
import base64
import logfire
from supabase import create_client, Client
from typing import Optional
from datetime import datetime, timezone, timedelta

from config import settings
from schemas.commitment import CommitmentRecord


# ── Token encryption helpers ──────────────────────────────────────────────────
# Google OAuth tokens are encrypted at rest using Fernet symmetric encryption.
# ENCRYPTION_KEY in env must be a 32-byte URL-safe base64 string (generate with:
#   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
# Falls back gracefully: if key not set, tokens are stored as-is (backward compat).

def _get_fernet():
    """Return a Fernet instance if ENCRYPTION_KEY is set, else None."""
    key = settings.encryption_key
    if not key:
        return None
    try:
        from cryptography.fernet import Fernet
        return Fernet(key.encode() if isinstance(key, str) else key)
    except Exception as exc:
        print(f"[db] encryption key invalid: {exc}")
        return None


def _encrypt(value: str) -> str:
    """Encrypt a string token. Returns ciphertext prefixed with 'enc:' or plaintext if no key."""
    f = _get_fernet()
    if not f or not value:
        return value
    return "enc:" + f.encrypt(value.encode()).decode()


def _decrypt(value: str) -> str:
    """Decrypt a token. Handles both encrypted ('enc:' prefix) and legacy plaintext."""
    if not value or not value.startswith("enc:"):
        return value   # legacy plaintext — return as-is
    f = _get_fernet()
    if not f:
        return value   # key not configured — return raw (will fail at use time)
    try:
        return f.decrypt(value[4:].encode()).decode()
    except Exception as exc:
        print(f"[db] token decryption failed: {exc}")
        return value   # return as-is so caller can surface the auth error normally


# ── Singleton client ───────────────────────────────────────────────────────────
_client: Client | None = None


def _get_client() -> Client:
    global _client
    if _client is None:
        _client = create_client(settings.supabase_url, settings.supabase_service_key)
    return _client


# ════════════════════════════════════════════════════════════
#  ORGANISATION helpers
# ════════════════════════════════════════════════════════════

async def get_org_by_team_id(slack_team_id: str) -> Optional[dict]:
    """Fetch the organisation record for a given Slack team_id."""
    client = _get_client()
    try:
        res = (
            client.table("organizations")
            .select("*")
            .eq("slack_team_id", slack_team_id)
            .single()
            .execute()
        )
        return res.data
    except Exception as exc:  # noqa: BLE001
        print(f"[db] get_org_by_team_id FAILED team_id={slack_team_id}: {exc}")
        logfire.error("get_org_by_team_id failed", team_id=slack_team_id, error=str(exc))
        return None


async def get_org_by_id(org_id: str) -> Optional[dict]:
    """Fetch an organisation record by its UUID primary key."""
    client = _get_client()
    try:
        res = (
            client.table("organizations")
            .select("*")
            .eq("id", org_id)
            .single()
            .execute()
        )
        return res.data
    except Exception as exc:  # noqa: BLE001
        print(f"[db] get_org_by_id FAILED org_id={org_id}: {exc}")
        logfire.error("get_org_by_id failed", org_id=org_id, error=str(exc))
        return None


async def upsert_organization(
    slack_team_id: str,
    slack_team_name: str,
    bot_token: str,
    admin_slack_user_id: str,
) -> Optional[str]:
    """
    Create or update an organization record when an admin installs the app.
    Returns the org UUID.
    """
    client = _get_client()
    try:
        res = (
            client.table("organizations")
            .upsert(
                {
                    "slack_team_id": slack_team_id,
                    "slack_team_name": slack_team_name,
                    "bot_token": bot_token,
                    "admin_slack_user_id": admin_slack_user_id,
                },
                on_conflict="slack_team_id",
            )
            .execute()
        )
        return res.data[0]["id"] if res.data else None
    except Exception as exc:  # noqa: BLE001
        print(f"[db] upsert_organization FAILED team_id={slack_team_id}: {exc}")
        logfire.error("upsert_organization failed", team_id=slack_team_id, error=str(exc))
        return None


async def get_all_org_user_ids(org_id: str) -> list[str]:
    """Return all Slack user IDs that belong to an org. Used for integrity score batch."""
    client = _get_client()
    try:
        res = client.table("users").select("slack_user_id").eq("org_id", org_id).execute()
        return [r["slack_user_id"] for r in (res.data or [])]
    except Exception as exc:  # noqa: BLE001
        print(f"[db] get_all_org_user_ids FAILED org_id={org_id}: {exc}")


async def get_org_members(org_id: str) -> list[dict]:
    """Return all Slack users belonging to an org with their display info."""
    client = _get_client()
    try:
        res = (
            client.table("users")
            .select("id, slack_user_id, display_name, calendar_connected, is_blocked_by_admin, created_at")
            .eq("org_id", org_id)
            .order("created_at", desc=False)
            .execute()
        )
        return res.data or []
    except Exception as exc:  # noqa: BLE001
        print(f"[db] get_org_members FAILED org_id={org_id}: {exc}")
        return []
        return []


# ════════════════════════════════════════════════════════════
#  USER helpers
# ════════════════════════════════════════════════════════════

async def get_user(slack_user_id: str, org_id: str) -> Optional[dict]:
    """Fetch a user record scoped to an org."""
    client = _get_client()
    try:
        res = (
            client.table("users")
            .select("*")
            .eq("slack_user_id", slack_user_id)
            .eq("org_id", org_id)
            .single()
            .execute()
        )
        return res.data
    except Exception as exc:  # noqa: BLE001
        err = str(exc)
        # "PGRST116" = PostgREST "no rows found" — not a real error for get_user
        if "PGRST116" not in err and "no rows" not in err.lower():
            print(f"[db] get_user FAILED user={slack_user_id}: {exc}")
        return None


async def upsert_user(
    slack_user_id: str,
    org_id: str,
    display_name: str = "",
) -> Optional[str]:
    """Create a user record if not exists. Returns user UUID."""
    client = _get_client()
    try:
        res = (
            client.table("users")
            .upsert(
                {
                    "slack_user_id": slack_user_id,
                    "org_id": org_id,
                    "display_name": display_name,
                    "onboarded_at": datetime.now(timezone.utc).isoformat(),
                },
                on_conflict="slack_user_id,org_id",
            )
            .execute()
        )
        return res.data[0]["id"] if res.data else None
    except Exception as exc:  # noqa: BLE001
        print(f"[db] upsert_user FAILED user={slack_user_id}: {exc}")
        logfire.error("upsert_user failed", user=slack_user_id, error=str(exc))
        return None


async def set_user_blocked(slack_user_id: str, org_id: str, blocked: bool) -> bool:
    """Admin action: block or unblock a user from being tracked in this org."""
    client = _get_client()
    try:
        client.table("users").update(
            {"is_blocked_by_admin": blocked}
        ).eq("slack_user_id", slack_user_id).eq("org_id", org_id).execute()
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[db] set_user_blocked FAILED user={slack_user_id} blocked={blocked}: {exc}")
        return False


async def mark_calendar_connected(slack_user_id: str, org_id: str, composio_entity_id: str = "") -> bool:
    """Called after successful Google OAuth — marks the user's calendar as connected."""
    client = _get_client()
    try:
        client.table("users").update(
            {"calendar_connected": True}
        ).eq("slack_user_id", slack_user_id).eq("org_id", org_id).execute()
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[db] mark_calendar_connected FAILED user={slack_user_id}: {exc}")
        logfire.error("mark_calendar_connected failed", user=slack_user_id, error=str(exc))
        return False


async def save_google_tokens(
    user_id: str,
    org_id: str,
    access_token: str,
    refresh_token: str,
    token_expiry=None,
) -> bool:
    """Upsert Google OAuth tokens for a user. Tokens are encrypted at rest."""
    client = _get_client()
    try:
        data: dict = {
            "user_id": user_id,
            "org_id": org_id,
            "access_token": _encrypt(access_token),
            "refresh_token": _encrypt(refresh_token),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if token_expiry:
            data["token_expiry"] = token_expiry.isoformat() if hasattr(token_expiry, "isoformat") else str(token_expiry)
        client.table("google_tokens").upsert(data, on_conflict="user_id,org_id").execute()
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[db] save_google_tokens FAILED user={user_id}: {exc}")
        logfire.error("save_google_tokens failed", user=user_id, error=str(exc))
        return False


async def get_google_tokens(user_id: str) -> Optional[dict]:
    """Return decrypted Google OAuth tokens for a user, or None if not connected."""
    client = _get_client()
    try:
        resp = (
            client.table("google_tokens")
            .select("access_token,refresh_token,token_expiry")
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
        if not resp.data:
            return None
        row = resp.data[0]
        # Decrypt tokens — handles both encrypted and legacy plaintext transparently
        row["access_token"]  = _decrypt(row.get("access_token", ""))
        row["refresh_token"] = _decrypt(row.get("refresh_token", ""))
        return row
    except Exception as exc:  # noqa: BLE001
        print(f"[db] get_google_tokens FAILED user={user_id}: {exc}")
        return None


async def delete_google_tokens(user_id: str, org_id: str) -> bool:
    """Remove a user's stored Google OAuth tokens and unmark calendar_connected."""
    client = _get_client()
    try:
        client.table("google_tokens").delete().eq("user_id", user_id).eq("org_id", org_id).execute()
        client.table("users").update(
            {"calendar_connected": False}
        ).eq("slack_user_id", user_id).eq("org_id", org_id).execute()
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[db] delete_google_tokens FAILED user={user_id}: {exc}")
        logfire.error("delete_google_tokens failed", user=user_id, error=str(exc))
        return False


async def update_google_token_access(user_id: str, access_token: str, token_expiry=None) -> None:
    """Refresh only the access token after an automatic token refresh."""
    client = _get_client()
    try:
        data: dict = {
            "access_token": _encrypt(access_token),
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        if token_expiry:
            data["token_expiry"] = token_expiry.isoformat() if hasattr(token_expiry, "isoformat") else str(token_expiry)
        client.table("google_tokens").update(data).eq("user_id", user_id).execute()
    except Exception:  # noqa: BLE001
        pass


async def update_last_reminded(slack_user_id: str, org_id: str) -> None:
    """Throttle calendar re-prompts — record when we last asked."""
    client = _get_client()
    try:
        client.table("users").update(
            {"last_reminded_at": datetime.now(timezone.utc).isoformat()}
        ).eq("slack_user_id", slack_user_id).eq("org_id", org_id).execute()
    except Exception:  # noqa: BLE001
        pass


# ════════════════════════════════════════════════════════════
#  COMMITMENT helpers
# ════════════════════════════════════════════════════════════

async def insert_commitment(record: CommitmentRecord) -> Optional[str]:
    """
    Insert a new commitment record into Supabase.
    Returns the new UUID string, or None on failure.
    Silently ignores duplicate (platform, message_ts) pairs.
    On message edits, updates extraction fields only — never overwrites
    confirmed/completed/dismissed/calendar_event_id, which are set by user actions.
    """
    client = _get_client()
    # mode='json' makes Pydantic v2 serialize enums → string values, datetimes → ISO strings
    # Exclude user-action fields so a message edit never resets a confirmed commitment
    data = record.model_dump(
        mode="json",
        exclude={"id", "created_at", "confirmed", "completed", "dismissed", "calendar_event_id", "task_owner"},
    )
    # Remove any None org_id to avoid NOT NULL constraint errors (org_id is always set by pipeline)
    if data.get("org_id") is None:
        data.pop("org_id", None)
    print(f"[db] inserting commitment: user={data.get('user_id')} task={data.get('task_summary')!r} org={data.get('org_id')}")

    try:
        response = (
            client.table("commitments")
            .insert(data)
            .execute()
        )
        if response.data:
            return response.data[0]["id"]
        # Insert returned no data — do a lookup (shouldn't normally happen)
        existing = (
            client.table("commitments")
            .select("id")
            .eq("message_ts", data.get("message_ts", ""))
            .eq("user_id", data.get("user_id", ""))
            .limit(1)
            .execute()
        )
        return existing.data[0]["id"] if existing.data else None
    except Exception as exc:  # noqa: BLE001
        err = str(exc)
        if "duplicate" in err.lower() or "unique" in err.lower() or "23505" in err:
            # Duplicate (Slack retry or message_changed event) — return None so the
            # pipeline skips sending a second notification for an already-seen message.
            print(f"[db] duplicate insert — record already exists, suppressing re-notification")
            return None
        print(f"[db] INSERT FAILED: {exc}")
        logfire.error("insert_commitment failed", error=str(exc))
        return None


async def update_commitment_status(
    record_id: str,
    confirmed: Optional[bool] = None,
    completed: Optional[bool] = None,
    dismissed: Optional[bool] = None,
    calendar_event_id: Optional[str] = None,
    deadline: Optional[datetime] = None,
    org_id: Optional[str] = None,
    user_id: Optional[str] = None,
) -> bool:
    client = _get_client()
    updates: dict = {}
    if confirmed is not None:
        updates["confirmed"] = confirmed
    if completed is not None:
        updates["completed"] = completed
    if dismissed is not None:
        updates["dismissed"] = dismissed
    if calendar_event_id is not None:
        updates["calendar_event_id"] = calendar_event_id
    if deadline is not None:
        updates["deadline"] = deadline.isoformat()

    if not updates:
        return False

    try:
        with logfire.span("db_update_commitment", record_id=record_id):
            q = client.table("commitments").update(updates).eq("id", record_id)
            # Ownership checks — only update if the record belongs to the right org/user
            if org_id:
                q = q.eq("org_id", org_id)
            if user_id:
                q = q.eq("user_id", user_id)
            q.execute()
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[db] update_commitment_status FAILED record_id={record_id}: {exc}")
        logfire.error("DB update failed", record_id=record_id, error=str(exc))
        return False


async def get_commitment_by_message_ts(message_ts: str, org_id: str) -> Optional[CommitmentRecord]:
    """Look up a commitment by its Slack message timestamp + org — used for dedup."""
    client = _get_client()
    try:
        res = (
            client.table("commitments")
            .select("*")
            .eq("message_ts", message_ts)
            .eq("org_id", org_id)
            .limit(1)
            .execute()
        )
        return CommitmentRecord(**res.data[0]) if res.data else None
    except Exception:  # noqa: BLE001
        return None


async def get_commitment(record_id: str) -> Optional[CommitmentRecord]:
    client = _get_client()
    try:
        response = (
            client.table("commitments").select("*").eq("id", record_id).single().execute()
        )
        return CommitmentRecord(**response.data) if response.data else None
    except Exception as exc:  # noqa: BLE001
        print(f"[db] get_commitment FAILED record_id={record_id}: {exc}")
        logfire.error("DB fetch failed", record_id=record_id, error=str(exc))
        return None


async def get_open_commitments_for_user(user_id: str, org_id: str) -> list[CommitmentRecord]:
    """All confirmed-but-not-completed commitments for a user within an org."""
    client = _get_client()
    try:
        response = (
            client.table("commitments")
            .select("*")
            .eq("user_id", user_id)
            .eq("org_id", org_id)
            .eq("confirmed", True)
            .eq("completed", False)
            .eq("dismissed", False)
            .order("created_at", desc=False)
            .execute()
        )
        return [CommitmentRecord(**row) for row in (response.data or [])]
    except Exception as exc:  # noqa: BLE001
        print(f"[db] get_open_commitments FAILED user_id={user_id}: {exc}")
        logfire.error("DB list failed", user_id=user_id, error=str(exc))
        return []


async def get_unblocked_confirmed_commitments(user_id: str, org_id: str) -> list[CommitmentRecord]:
    """Confirmed commitments that have no calendar block yet. Used after calendar connect."""
    client = _get_client()
    try:
        response = (
            client.table("commitments")
            .select("*")
            .eq("user_id", user_id)
            .eq("org_id", org_id)
            .eq("confirmed", True)
            .eq("completed", False)
            .eq("dismissed", False)
            .is_("calendar_event_id", "null")
            .order("created_at", desc=False)
            .execute()
        )
        return [CommitmentRecord(**row) for row in (response.data or [])]
    except Exception as exc:  # noqa: BLE001
        print(f"[db] get_unblocked_confirmed_commitments FAILED user_id={user_id}: {exc}")
        return []


async def get_expired_unresolved_commitments() -> list[dict]:
    """
    Fetch commitments whose calendar block has likely expired (deadline passed)
    but are not yet marked complete. Used by the accountability scheduler.
    Excludes commitments followed up on within the last 24h, so the
    30-min scheduler only re-pings once a day.
    """
    client = _get_client()
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    followup_cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    try:
        res = (
            client.table("commitments")
            .select("id, user_id, org_id, task_summary, deadline")
            .eq("confirmed", True)
            .eq("completed", False)
            .eq("dismissed", False)
            .lt("deadline", cutoff)
            .not_.is_("calendar_event_id", "null")
            .or_(f"last_followup_at.is.null,last_followup_at.lt.{followup_cutoff}")
            .execute()
        )
        return res.data or []
    except Exception as exc:  # noqa: BLE001
        print(f"[db] get_expired_unresolved_commitments FAILED: {exc}")
        logfire.error("get_expired_unresolved_commitments failed", error=str(exc))
        return []


async def get_upcoming_unreminded_commitments(hours_ahead: int = 4) -> list[dict]:
    """
    Confirmed commitments whose deadline is approaching but has NOT yet passed,
    and which have not already had a pre-deadline reminder.

    Every other accountability path in this system fires AFTER the deadline —
    that is a post-mortem, not an intervention. This is the one that can still
    change the outcome, and it is the main lever on follow-through rate.

    Deliberately does NOT require calendar_event_id. get_expired_unresolved_
    commitments() filters on it, which silently excludes every user without
    Google Calendar connected (all Sandbox-plan users) from accountability
    entirely. A reminder should not depend on a calendar integration.

    Requires a `reminder_sent_at TIMESTAMPTZ` column on `commitments`:
        ALTER TABLE commitments ADD COLUMN IF NOT EXISTS reminder_sent_at TIMESTAMPTZ;
    """
    client = _get_client()
    now = datetime.now(timezone.utc)
    window_end = (now + timedelta(hours=hours_ahead)).isoformat()
    try:
        res = (
            client.table("commitments")
            .select("id, user_id, org_id, task_summary, deadline")
            .eq("confirmed", True)
            .eq("completed", False)
            .eq("dismissed", False)
            .gt("deadline", now.isoformat())      # not yet due
            .lt("deadline", window_end)           # due soon
            .is_("reminder_sent_at", "null")      # not already reminded
            .execute()
        )
        return res.data or []
    except Exception as exc:  # noqa: BLE001
        print(f"[db] get_upcoming_unreminded_commitments FAILED: {exc}")
        logfire.error("get_upcoming_unreminded_commitments failed", error=str(exc))
        return []


async def mark_reminder_sent(commitment_id: str) -> None:
    """Stamp reminder_sent_at so the pre-deadline nudge fires exactly once."""
    client = _get_client()
    try:
        client.table("commitments").update(
            {"reminder_sent_at": datetime.now(timezone.utc).isoformat()}
        ).eq("id", commitment_id).execute()
    except Exception as exc:  # noqa: BLE001
        print(f"[db] mark_reminder_sent FAILED id={commitment_id}: {exc}")


async def mark_followup_sent(commitment_id: str) -> None:
    """Stamp last_followup_at so the accountability loop doesn't re-ping for 24h."""
    client = _get_client()
    try:
        client.table("commitments").update(
            {"last_followup_at": datetime.now(timezone.utc).isoformat()}
        ).eq("id", commitment_id).execute()
    except Exception as exc:  # noqa: BLE001
        print(f"[db] mark_followup_sent FAILED id={commitment_id}: {exc}")


async def get_weekly_stats(user_id: str, org_id: str) -> dict:
    """Weekly commitment stats for the integrity score digest."""
    client = _get_client()
    try:
        response = (
            client.table("commitments")
            .select("completed, confirmed, dismissed, task_summary")
            .eq("user_id", user_id)
            .eq("org_id", org_id)
            .eq("confirmed", True)
            .eq("dismissed", False)
            .gte("created_at", (datetime.now(timezone.utc) - timedelta(days=7)).isoformat())
            .execute()
        )
        rows = response.data or []
        total = len(rows)
        completed = sum(1 for r in rows if r.get("completed"))
        open_loops = [r["task_summary"] for r in rows if not r.get("completed")]
        return {"total": total, "completed": completed, "open_loops": open_loops}
    except Exception as exc:  # noqa: BLE001
        print(f"[db] get_weekly_stats FAILED user_id={user_id}: {exc}")
        logfire.error("DB stats failed", user_id=user_id, error=str(exc))
        return {"total": 0, "completed": 0, "open_loops": []}


async def save_integrity_score(
    org_id: str,
    user_id: str,
    week_start: str,
    total: int,
    completed: int,
) -> bool:
    """Upsert a weekly integrity score snapshot. week_start is ISO date string (YYYY-MM-DD)."""
    client = _get_client()
    try:
        client.table("integrity_scores").upsert(
            {
                "org_id": org_id,
                "user_id": user_id,
                "week_start": week_start,
                "total": total,
                "completed": completed,
            },
            on_conflict="org_id,user_id,week_start",
        ).execute()
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[db] save_integrity_score FAILED user={user_id}: {exc}")
        logfire.error("save_integrity_score failed", user=user_id, error=str(exc))
        return False


async def count_calendar_blocks_this_month(user_id: str, org_id: str) -> int:
    """Count calendar-blocked commitments for a user in the current calendar month."""
    from datetime import datetime, timezone
    client = _get_client()
    try:
        now = datetime.now(timezone.utc)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat()
        res = (
            client.table("commitments")
            .select("id", count="exact")
            .eq("user_id", user_id)
            .eq("org_id", org_id)
            .not_.is_("calendar_event_id", "null")
            .gte("created_at", month_start)
            .execute()
        )
        return res.count or 0
    except Exception as exc:
        print(f"[db] count_calendar_blocks_this_month FAILED user={user_id}: {exc}")
        return 0


async def delete_user_commitments(user_id: str, org_id: str) -> int:
    """Delete all commitment records for a user within an org. Returns count deleted."""
    client = _get_client()
    try:
        res = (
            client.table("commitments")
            .delete()
            .eq("user_id", user_id)
            .eq("org_id", org_id)
            .execute()
        )
        count = len(res.data or [])
        logfire.info("delete_user_commitments", user=user_id, count=count)
        return count
    except Exception as exc:  # noqa: BLE001
        print(f"[db] delete_user_commitments FAILED user={user_id}: {exc}")
        logfire.error("delete_user_commitments failed", user=user_id, error=str(exc))
        return 0


async def delete_user_record(user_id: str, org_id: str) -> bool:
    """Remove a user's row from the users table (display name, calendar status, etc)."""
    client = _get_client()
    try:
        client.table("users").delete().eq("slack_user_id", user_id).eq("org_id", org_id).execute()
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[db] delete_user_record FAILED user={user_id}: {exc}")
        logfire.error("delete_user_record failed", user=user_id, error=str(exc))
        return False


async def get_org_weekly_stats(org_id: str) -> list[dict]:
    """All users' weekly stats for the admin dashboard."""
    client = _get_client()
    since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()
    try:
        res = (
            client.table("commitments")
            .select("user_id, completed, confirmed, dismissed, task_summary, deadline, recipient_identity")
            .eq("org_id", org_id)
            .eq("confirmed", True)
            .eq("dismissed", False)
            .gte("created_at", since)
            .execute()
        )
        return res.data or []
    except Exception as exc:  # noqa: BLE001
        print(f"[db] get_org_weekly_stats FAILED org_id={org_id}: {exc}")
        logfire.error("get_org_weekly_stats failed", org_id=org_id, error=str(exc))
        return []


# ════════════════════════════════════════════════════════════
#  GMAIL TOKEN helpers
# ════════════════════════════════════════════════════════════

async def log_page_view(page: str, referrer: str = "", ua: str = "") -> None:
    """Log a page visit. Fire-and-forget — never raises."""
    client = _get_client()
    try:
        client.table("page_views").insert({
            "page": page[:200],
            "referrer": referrer[:500],
            "ua": ua[:300],
        }).execute()
    except Exception:  # noqa: BLE001
        pass


async def log_analytics_event(
    session_id: str,
    event_type: str,
    event_value: str = "",
    page: str = "/",
    referrer: str = "",
    ua: str = "",
) -> None:
    """
    Log a granular engagement event from the frontend.
    event_type: 'scroll_depth' | 'cta_click' | 'session_end' | 'section_view'
    event_value: e.g. "50" for scroll %, "hero_cta" for which CTA, seconds as str for session_end
    Fire-and-forget — never raises.
    """
    client = _get_client()
    try:
        client.table("analytics_events").insert({
            "session_id": session_id[:64],
            "event_type": event_type[:50],
            "event_value": event_value[:200],
            "page": page[:200],
            "referrer": referrer[:500],
            "ua": ua[:300],
        }).execute()
    except Exception:  # noqa: BLE001
        pass


def _analytics_looks_like_bot(ua: str) -> bool:
    ua_lower = (ua or "").lower()
    markers = (
        "bot",
        "spider",
        "crawler",
        "headlesschrome",
        "lighthouse",
        "pagespeed",
        "pingdom",
        "applebot",
        "bingbot",
        "googlebot",
    )
    return any(marker in ua_lower for marker in markers)


async def get_analytics_summary(days: int = 14) -> dict:
    """
    Aggregate engagement metrics for the admin dashboard.
    Returns avg scroll depth, CTA click rate, avg session duration, top CTAs.
    """
    client = _get_client()
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    try:
        res = client.table("analytics_events").select(
            "session_id, event_type, event_value, created_at, ua"
        ).gte("created_at", since).execute()
        rows = res.data or []

        session_max_scroll: dict[str, int] = {}
        session_durations: dict[str, int] = {}
        cta_clicks: dict[str, int] = {}
        sessions_with_cta: set[str] = set()
        all_sessions: set[str] = set()

        for r in rows:
            sid = r.get("session_id", "")
            etype = r.get("event_type", "")
            evalue = r.get("event_value", "") or ""
            ua = r.get("ua", "") or ""
            if not sid or _analytics_looks_like_bot(ua):
                continue
            all_sessions.add(sid)

            if etype == "scroll_depth":
                try:
                    depth = int(evalue)
                    session_max_scroll[sid] = max(depth, session_max_scroll.get(sid, 0))
                except ValueError:
                    pass
            elif etype == "cta_click":
                cta_clicks[evalue] = cta_clicks.get(evalue, 0) + 1
                sessions_with_cta.add(sid)
            elif etype == "session_end":
                try:
                    duration = int(evalue)
                    session_durations[sid] = max(duration, session_durations.get(sid, 0))
                except ValueError:
                    pass

        total_sessions = len(all_sessions)
        avg_scroll = (
            int(sum(session_max_scroll.values()) / len(session_max_scroll))
            if session_max_scroll else 0
        )
        avg_duration = (
            int(sum(session_durations.values()) / len(session_durations))
            if session_durations else 0
        )
        cta_rate = f"{(len(sessions_with_cta) / total_sessions * 100):.1f}%" if total_sessions else "—"
        top_ctas = sorted(cta_clicks.items(), key=lambda x: x[1], reverse=True)[:5]

        return {
            "total_sessions": total_sessions,
            "avg_scroll_pct": avg_scroll,
            "avg_session_sec": avg_duration,
            "cta_click_rate": cta_rate,
            "top_ctas": [{"name": k, "count": v} for k, v in top_ctas],
        }
    except Exception as exc:  # noqa: BLE001
        print(f"[db] get_analytics_summary FAILED: {exc}")
        return {
            "total_sessions": 0,
            "avg_scroll_pct": 0,
            "avg_session_sec": 0,
            "cta_click_rate": "—",
            "top_ctas": [],
        }


async def get_referrer_breakdown() -> list[dict]:
    """Top referrers from page_views, grouped and counted."""
    client = _get_client()
    try:
        res = client.table("page_views").select("referrer").execute()
        rows = res.data or []
        counts: dict[str, int] = {}
        for r in rows:
            ref = r.get("referrer") or ""
            if not ref:
                label = "Direct / unknown"
            elif "reddit.com" in ref:
                label = "Reddit"
            elif "linkedin.com" in ref:
                label = "LinkedIn"
            elif "twitter.com" in ref or "t.co" in ref or "x.com" in ref:
                label = "Twitter / X"
            elif "google.com" in ref:
                label = "Google"
            elif "whatsapp" in ref:
                label = "WhatsApp"
            elif "instagram" in ref:
                label = "Instagram"
            elif "producthunt.com" in ref:
                label = "Product Hunt"
            elif "indiehackers.com" in ref:
                label = "IndieHackers"
            elif "news.ycombinator.com" in ref:
                label = "Hacker News"
            else:
                # strip to domain only
                import re
                m = re.search(r"https?://([^/]+)", ref)
                label = m.group(1) if m else ref[:40]
            counts[label] = counts.get(label, 0) + 1
        return sorted(
            [{"source": k, "count": v} for k, v in counts.items()],
            key=lambda x: x["count"],
            reverse=True,
        )[:10]
    except Exception as exc:  # noqa: BLE001
        print(f"[db] get_referrer_breakdown FAILED: {exc}")
        return []


async def get_page_view_stats() -> dict:
    """Return total views, today, this week, and daily breakdown for last 14 days."""
    client = _get_client()
    try:
        now   = datetime.now(timezone.utc)
        today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        week  = now - timedelta(days=7)
        two_w = now - timedelta(days=14)

        res = client.table("page_views").select("created_at").gte(
            "created_at", two_w.isoformat()
        ).execute()
        rows = res.data or []

        total_res = client.table("page_views").select("id", count="exact").execute()
        total = total_res.count or 0

        today_count = sum(1 for r in rows if r["created_at"] >= today.isoformat())
        week_count  = sum(1 for r in rows if r["created_at"] >= week.isoformat())

        # daily breakdown last 14 days
        daily: dict[str, int] = {}
        for i in range(14):
            day = (now - timedelta(days=i)).strftime("%Y-%m-%d")
            daily[day] = 0
        for r in rows:
            day = r["created_at"][:10]
            if day in daily:
                daily[day] += 1

        return {"total": total, "today": today_count, "week": week_count, "daily": daily}
    except Exception as exc:  # noqa: BLE001
        print(f"[db] get_page_view_stats FAILED: {exc}")
        return {"total": 0, "today": 0, "week": 0, "daily": {}}


async def get_waitlist_signups() -> list[dict]:
    """Fetch all waitlist signups sorted newest first."""
    client = _get_client()
    try:
        res = (
            client.table("waitlist")
            .select("email, source, created_at")
            .order("created_at", desc=True)
            .execute()
        )
        return res.data or []
    except Exception as exc:  # noqa: BLE001
        print(f"[db] get_waitlist_signups FAILED: {exc}")
        return []


async def save_waitlist_email(email: str, source: str = "landing") -> bool:
    """Store an email address on the waitlist. Silently ignores duplicates."""
    client = _get_client()
    try:
        client.table("waitlist").upsert(
            {"email": email, "source": source},
            on_conflict="email",
        ).execute()
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[db] save_waitlist_email FAILED email={email}: {exc}")
        logfire.error("save_waitlist_email failed", error=str(exc))
        return False


# ════════════════════════════════════════════════════════════
#  PLAN CONFIG  (single source of truth for feature limits)
# ════════════════════════════════════════════════════════════

PLAN_CONFIG: dict[str, dict] = {
    "sandbox": {
        "display_name": "Free",
        "price_display": "Free",
        "user_limit": 1,
        "monthly_commitment_limit": 10,
        "calendar_blocking": False,
        "follow_ups": False,
        "integrity_scores": False,
        "admin_dashboard": False,
    },
    "professional": {
        "display_name": "Professional",
        "price_display": "$9 / mo",
        "user_min": 1,
        "user_limit": 1,
        "monthly_commitment_limit": None,
        "calendar_blocking": True,
        "follow_ups": True,
        "integrity_scores": True,
        "admin_dashboard": False,
    },
    "workspace": {
        "display_name": "Workspace",
        "price_display": "$7 / user / mo",
        "user_min": 2,
        "user_limit": 20,
        "monthly_commitment_limit": None,
        "calendar_blocking": True,
        "follow_ups": True,
        "integrity_scores": True,
        "admin_dashboard": True,
    },
    "growth": {
        "display_name": "Growth",
        "price_display": "$5 / user / mo",
        "user_min": 20,
        "user_limit": 100,
        "monthly_commitment_limit": None,
        "calendar_blocking": True,
        "follow_ups": True,
        "integrity_scores": True,
        "admin_dashboard": True,
    },
    "team": {
        "display_name": "Workspace",
        "price_display": "$7 / user / mo",
        "user_min": 5,
        "user_limit": 20,
        "monthly_commitment_limit": None,
        "calendar_blocking": True,
        "follow_ups": True,
        "integrity_scores": True,
        "admin_dashboard": True,
    },
    # Promo-code trial — full professional features, shown as "Trial"
    "trial": {
        "display_name": "Trial",
        "price_display": "Free Trial",
        "user_limit": 1,
        "monthly_commitment_limit": None,
        "calendar_blocking": True,
        "follow_ups": True,
        "integrity_scores": True,
        "admin_dashboard": False,
    },
}


# ════════════════════════════════════════════════════════════
#  APP USER helpers  (web auth accounts, not Slack users)
# ════════════════════════════════════════════════════════════

async def create_app_user(email: str, full_name: str, hashed_password: str) -> Optional[dict]:
    """Insert a new app_users row. Returns the row, or None if email already taken."""
    client = _get_client()
    try:
        res = client.table("app_users").insert({
            "email": email,
            "full_name": full_name,
            "hashed_password": hashed_password,
        }).execute()
        return res.data[0] if res.data else None
    except Exception as exc:
        err = str(exc)
        if "duplicate" in err.lower() or "unique" in err.lower() or "23505" in err:
            return None
        print(f"[db] create_app_user FAILED email={email}: {exc}")
        return None


async def get_app_user_by_email(email: str) -> Optional[dict]:
    """Fetch an app_users row by email."""
    client = _get_client()
    try:
        res = client.table("app_users").select("*").eq("email", email).single().execute()
        return res.data
    except Exception as exc:
        if "PGRST116" not in str(exc) and "no rows" not in str(exc).lower():
            print(f"[db] get_app_user_by_email FAILED email={email}: {exc}")
        return None


async def get_app_user_by_id(user_id: str) -> Optional[dict]:
    """Fetch an app_users row by UUID."""
    client = _get_client()
    try:
        res = client.table("app_users").select("*").eq("id", user_id).single().execute()
        return res.data
    except Exception as exc:
        if "PGRST116" not in str(exc) and "no rows" not in str(exc).lower():
            print(f"[db] get_app_user_by_id FAILED id={user_id}: {exc}")
        return None


async def touch_app_user_login(user_id: str) -> None:
    """Update last_login_at timestamp."""
    client = _get_client()
    try:
        client.table("app_users").update(
            {"last_login_at": datetime.now(timezone.utc).isoformat()}
        ).eq("id", user_id).execute()
    except Exception:
        pass


# ════════════════════════════════════════════════════════════
#  PLAN / BILLING helpers
# ════════════════════════════════════════════════════════════

async def get_org_by_admin_user_id(admin_user_id: str) -> Optional[dict]:
    """Find the org linked to a web auth user."""
    client = _get_client()
    try:
        res = (
            client.table("organizations")
            .select("*")
            .eq("admin_user_id", admin_user_id)
            .single()
            .execute()
        )
        return res.data
    except Exception as exc:
        if "PGRST116" not in str(exc) and "no rows" not in str(exc).lower():
            print(f"[db] get_org_by_admin_user_id FAILED: {exc}")
        return None


async def get_org_by_admin_email(email: str) -> Optional[dict]:
    """Find org by admin email (fallback when auth_user_id not yet linked)."""
    client = _get_client()
    try:
        res = (
            client.table("organizations")
            .select("*")
            .eq("admin_email", email)
            .single()
            .execute()
        )
        return res.data
    except Exception:
        return None


async def link_org_to_auth_user(org_id: str, admin_user_id: str, admin_email: str = "") -> bool:
    """Set admin_user_id on an org so /api/me can find it."""
    client = _get_client()
    try:
        payload: dict = {"admin_user_id": admin_user_id}
        if admin_email:
            payload["admin_email"] = admin_email
        client.table("organizations").update(payload).eq("id", org_id).execute()
        return True
    except Exception as exc:
        print(f"[db] link_org_to_auth_user FAILED org_id={org_id}: {exc}")
        return False


def get_effective_plan(org: dict) -> str:
    """
    Return the plan that should actually be enforced for this org right now.

    Downgrades to 'sandbox' if any of these are true:
      1. plan_status is 'canceled' or 'past_due'
      2. plan_expires_at is set and the date has passed

    This is the single source of truth used by the Slack pipeline,
    scheduler, and integrity score service. When Paddle webhooks land,
    they set plan_status and plan_expires_at — no other
    code needs to change.
    """
    plan = org.get("plan") or "sandbox"
    if plan == "sandbox":
        return "sandbox"

    # Status-based downgrade (set by Paddle webhook or manual admin action)
    status = org.get("plan_status") or "active"
    if status in ("canceled", "past_due"):
        return "sandbox"

    # Time-based downgrade — paid billing period lapsed without renewal
    expires_raw = org.get("plan_expires_at")
    if expires_raw:
        try:
            from dateutil import parser as dp
            exp = dp.parse(str(expires_raw))
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp < datetime.now(timezone.utc):
                return "sandbox"
        except Exception:
            pass

    return plan


async def update_org_plan(
    org_id: str,
    plan_key: str,
    plan_status: str = "active",
    plan_expires_at: Optional[datetime] = None,
    paid_seats: Optional[int] = None,
    subscription_id: Optional[str] = None,
    paddle_customer_id: Optional[str] = None,
) -> bool:
    """
    Update an org's plan.
    paid_seats — how many seats the admin actually purchased (from LS quantity).
                 This is the real per-org user limit, enforced by the pipeline.
    paddle_customer_id — Paddle ctm_xxx ID, stored for Paddle Retain (pwCustomer).
    """
    client = _get_client()
    payload: dict = {"plan": plan_key, "plan_status": plan_status}
    if plan_expires_at is not None:
        payload["plan_expires_at"] = plan_expires_at.isoformat()
    if paid_seats is not None:
        payload["paid_seats"] = paid_seats
    if subscription_id is not None:
        payload["subscription_id"] = subscription_id
    if paddle_customer_id is not None:
        payload["paddle_customer_id"] = paddle_customer_id
    try:
        client.table("organizations").update(payload).eq("id", org_id).execute()
        return True
    except Exception as exc:
        print(f"[db] update_org_plan FAILED org_id={org_id}: {exc}")
        return False


async def downgrade_expired_orgs() -> list[str]:
    """
    Find all orgs whose plan_expires_at has passed and downgrade them to sandbox.
    Called by the daily scheduler job.
    Returns list of org_ids that were downgraded.
    """
    client = _get_client()
    now = datetime.now(timezone.utc).isoformat()
    try:
        res = (
            client.table("organizations")
            .select("id, slack_team_name, plan, bot_token, admin_slack_user_id")
            .neq("plan", "sandbox")
            .not_.is_("plan_expires_at", "null")
            .lt("plan_expires_at", now)
            .execute()
        )
        expired_orgs = res.data or []
    except Exception as exc:
        print(f"[db] downgrade_expired_orgs query FAILED: {exc}")
        return []

    downgraded = []
    for org in expired_orgs:
        org_id = org["id"]
        try:
            client.table("organizations").update(
                {"plan": "sandbox", "plan_status": "canceled"}
            ).eq("id", org_id).execute()
            downgraded.append(org_id)
            print(f"[billing] Downgraded {org.get('slack_team_name')} (org {org_id}) to sandbox — plan expired")
        except Exception as exc:
            print(f"[db] downgrade_expired_orgs update FAILED org_id={org_id}: {exc}")

    return downgraded


async def get_org_user_count(org_id: str) -> int:
    """Count distinct Slack users in an org (from the users table)."""
    client = _get_client()
    try:
        res = (
            client.table("users")
            .select("id", count="exact")
            .eq("org_id", org_id)
            .execute()
        )
        return res.count or 0
    except Exception:
        return 0


async def get_org_monthly_commitment_count(org_id: str) -> int:
    """Count commitments inserted this calendar month for an org."""
    client = _get_client()
    from datetime import timezone
    now = datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0).isoformat()
    try:
        res = (
            client.table("commitments")
            .select("id", count="exact")
            .eq("org_id", org_id)
            .gte("created_at", month_start)
            .execute()
        )
        return res.count or 0
    except Exception:
        return 0


async def get_plan_notified_at(org_id: str) -> Optional[datetime]:
    """Return the last time admin was DM'd about a plan limit."""
    client = _get_client()
    try:
        res = (
            client.table("organizations")
            .select("plan_notified_at")
            .eq("id", org_id)
            .single()
            .execute()
        )
        if res.data and res.data.get("plan_notified_at"):
            from dateutil import parser as dp
            return dp.parse(res.data["plan_notified_at"])
        return None
    except Exception:
        return None


async def set_plan_notified_now(org_id: str) -> None:
    """Record that admin was just DM'd about a plan limit."""
    client = _get_client()
    try:
        client.table("organizations").update(
            {"plan_notified_at": datetime.now(timezone.utc).isoformat()}
        ).eq("id", org_id).execute()
    except Exception:
        pass


async def get_all_organizations_admin() -> list[dict]:
    """Superadmin: every org row, newest first."""
    client = _get_client()
    try:
        res = (
            client.table("organizations")
            .select("id,slack_team_id,slack_team_name,plan,plan_status,plan_expires_at,admin_email,created_at")
            .order("created_at", desc=True)
            .execute()
        )
        return res.data or []
    except Exception as exc:
        print(f"[db] get_all_organizations_admin FAILED: {exc}")
        return []


async def get_all_slack_users_admin() -> list[dict]:
    """Superadmin: every Slack user row across all orgs, newest first."""
    client = _get_client()
    try:
        res = (
            client.table("users")
            .select("slack_user_id,org_id,display_name,calendar_connected,created_at")
            .order("created_at", desc=True)
            .execute()
        )
        return res.data or []
    except Exception as exc:
        print(f"[db] get_all_slack_users_admin FAILED: {exc}")
        return []


async def get_commitment_counts_by_org() -> dict[str, int]:
    """Total all-time commitment count keyed by org_id."""
    client = _get_client()
    try:
        res = client.table("commitments").select("org_id").execute()
        counts: dict[str, int] = {}
        for row in (res.data or []):
            oid = str(row.get("org_id") or "")
            if oid:
                counts[oid] = counts.get(oid, 0) + 1
        return counts
    except Exception as exc:
        print(f"[db] get_commitment_counts_by_org FAILED: {exc}")
        return {}


async def get_commitment_funnel_by_org() -> dict[str, dict]:
    """
    Return per-org usage signals derived from commitments for activation tracking.
    """
    client = _get_client()
    try:
        res = client.table("commitments").select(
            "org_id,created_at,last_followup_at,reminder_sent_at"
        ).execute()
        metrics: dict[str, dict] = {}
        for row in (res.data or []):
            oid = str(row.get("org_id") or "")
            if not oid:
                continue
            created_at = str(row.get("created_at") or "")
            item = metrics.setdefault(
                oid,
                {
                    "commit_count": 0,
                    "first_commitment_at": "",
                    "latest_commitment_at": "",
                    "had_followup": False,
                },
            )
            item["commit_count"] += 1
            if created_at and (
                not item["first_commitment_at"] or created_at < item["first_commitment_at"]
            ):
                item["first_commitment_at"] = created_at
            if created_at and (
                not item["latest_commitment_at"] or created_at > item["latest_commitment_at"]
            ):
                item["latest_commitment_at"] = created_at
            if row.get("last_followup_at") or row.get("reminder_sent_at"):
                item["had_followup"] = True
        return metrics
    except Exception as exc:
        print(f"[db] get_commitment_funnel_by_org FAILED: {exc}")
        return {}


async def get_commitment_activity_admin() -> list[dict]:
    """Superadmin: raw commitment activity needed for app-wide monitoring."""
    client = _get_client()
    try:
        res = client.table("commitments").select(
            "org_id,created_at,last_followup_at,reminder_sent_at"
        ).execute()
        return res.data or []
    except Exception as exc:
        print(f"[db] get_commitment_activity_admin FAILED: {exc}")
        return []


async def get_org_by_subscription_id(sub_id: str) -> Optional[dict]:
    """Find an org by its legacy subscription-id column if present."""
    client = _get_client()
    try:
        res = (
            client.table("organizations")
            .select("*")
            .eq("razorpay_subscription_id", sub_id)
            .single()
            .execute()
        )
        return res.data
    except Exception:
        return None


async def save_gmail_token(user_id: str, org_id: str, token_data: dict) -> bool:
    client = _get_client()
    try:
        client.table("gmail_tokens").upsert(
            {
                "user_id": user_id,
                "org_id": org_id,
                "refresh_token": token_data.get("refresh_token", ""),
                "access_token": token_data.get("access_token", ""),
                "gmail_address": token_data.get("email", ""),
            },
            on_conflict="user_id",
        ).execute()
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[db] save_gmail_token FAILED user_id={user_id}: {exc}")
        logfire.error("save_gmail_token failed", error=str(exc))
        return False


async def get_all_gmail_tokens() -> list[dict]:
    """Fetch all Gmail tokens for scheduled polling, with slack_user_id joined from users."""
    client = _get_client()
    try:
        res = client.table("gmail_tokens").select("*, users(slack_user_id)").execute()
        rows = res.data or []
        # Flatten the joined users object into the token record for easy access
        for row in rows:
            user_join = row.pop("users", None) or {}
            row["slack_user_id"] = user_join.get("slack_user_id", "")
        return rows
    except Exception:  # noqa: BLE001
        return []


async def update_gmail_history_id(token_id: str, history_id: str) -> None:
    client = _get_client()
    try:
        client.table("gmail_tokens").update(
            {"last_history_id": history_id}
        ).eq("id", token_id).execute()
    except Exception:  # noqa: BLE001
        pass


# ════════════════════════════════════════════════════════════
#  PASSWORD RESET helpers
# ════════════════════════════════════════════════════════════

async def create_password_reset_token(email: str) -> Optional[str]:
    """
    Generate a secure random token, store it (expires in 1 hour), return the token.
    Old unused tokens for the same email are invalidated first.
    """
    import secrets
    client = _get_client()
    token = secrets.token_urlsafe(32)
    expires_at = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    try:
        # Invalidate any existing unused tokens for this email
        client.table("password_reset_tokens").update(
            {"used_at": datetime.now(timezone.utc).isoformat()}
        ).eq("email", email).is_("used_at", "null").execute()

        client.table("password_reset_tokens").insert({
            "email": email,
            "token": token,
            "expires_at": expires_at,
        }).execute()
        return token
    except Exception as exc:  # noqa: BLE001
        print(f"[db] create_password_reset_token FAILED email={email}: {exc}")
        logfire.error("create_password_reset_token failed", error=str(exc))
        return None


async def get_password_reset_token(token: str) -> Optional[dict]:
    """Return the token record if it exists, is unexpired, and hasn't been used."""
    client = _get_client()
    try:
        now = datetime.now(timezone.utc).isoformat()
        res = (
            client.table("password_reset_tokens")
            .select("*")
            .eq("token", token)
            .is_("used_at", "null")
            .gt("expires_at", now)
            .single()
            .execute()
        )
        return res.data
    except Exception:  # noqa: BLE001
        return None


async def consume_password_reset_token(token: str) -> bool:
    """Mark a token as used so it can't be replayed."""
    client = _get_client()
    try:
        client.table("password_reset_tokens").update(
            {"used_at": datetime.now(timezone.utc).isoformat()}
        ).eq("token", token).execute()
        return True
    except Exception:  # noqa: BLE001
        return False


async def update_app_user_password(email: str, hashed_password: str) -> bool:
    """Update the hashed password for a web app user."""
    client = _get_client()
    try:
        client.table("app_users").update(
            {"hashed_password": hashed_password}
        ).eq("email", email).execute()
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[db] update_app_user_password FAILED email={email}: {exc}")
        logfire.error("update_app_user_password failed", error=str(exc))
        return False


async def set_app_user_email_verified(user_id: str, email: str) -> bool:
    """Mark an app user's email as verified. Only matches if the email on the
    account is still the one the link was issued for. Requires migration 015."""
    client = _get_client()
    try:
        res = client.table("app_users").update(
            {"email_verified": True}
        ).eq("id", user_id).eq("email", email).execute()
        return bool(res.data)
    except Exception as exc:  # noqa: BLE001
        logfire.error("set_app_user_email_verified failed", error=str(exc))
        return False


async def set_app_user_tokens_invalid_before(user_id: str, when: datetime) -> bool:
    """Persist a logout / password-reset cutoff so revoked JWTs stay revoked
    across restarts. Requires migration 014 (app_users.tokens_invalid_before)."""
    client = _get_client()
    try:
        client.table("app_users").update(
            {"tokens_invalid_before": when.isoformat()}
        ).eq("id", user_id).execute()
        return True
    except Exception as exc:  # noqa: BLE001
        logfire.error("set_app_user_tokens_invalid_before failed", error=str(exc))
        return False


# ════════════════════════════════════════════════════════════
#  PROMO CODE helpers
# ════════════════════════════════════════════════════════════

async def get_promo_code(code: str) -> Optional[dict]:
    """
    Fetch a promo_codes row by the code string.
    Returns None if not found or not active.
    Does NOT enforce expiry or use-count — callers must check those.
    """
    client = _get_client()
    try:
        res = (
            client.table("promo_codes")
            .select("*")
            .eq("code", code.upper().strip())
            .eq("is_active", True)
            .single()
            .execute()
        )
        return res.data
    except Exception as exc:
        if "PGRST116" not in str(exc) and "no rows" not in str(exc).lower():
            print(f"[db] get_promo_code FAILED code={code}: {exc}")
        return None


async def validate_promo_code(code: str) -> tuple[bool, str, Optional[dict]]:
    """
    Validate a promo code for use.
    Returns (is_valid, error_message, promo_row).
    error_message is "" when is_valid is True.
    """
    row = await get_promo_code(code)
    if not row:
        return False, "Invalid or inactive promo code.", None

    # Check code expiry (the code itself, not the trial)
    if row.get("expires_at"):
        from dateutil.parser import parse as _parse_dt
        try:
            exp = _parse_dt(row["expires_at"])
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp < datetime.now(timezone.utc):
                return False, "This promo code has expired.", None
        except Exception:
            pass

    # Check use limit
    max_uses = row.get("max_uses")
    if max_uses is not None and row.get("uses_count", 0) >= max_uses:
        return False, "This promo code has already been used the maximum number of times.", None

    return True, "", row


async def redeem_promo_code(code_id: str, user_id: str) -> bool:
    """
    Record a redemption and increment uses_count atomically.
    Returns False if the user already redeemed a code (UNIQUE constraint).
    """
    client = _get_client()
    try:
        # Insert redemption (UNIQUE on user_id prevents double-dipping)
        client.table("promo_code_redemptions").insert({
            "code_id": code_id,
            "user_id": user_id,
        }).execute()
        # Increment uses_count
        client.rpc("increment_promo_uses", {"code_id_arg": code_id}).execute()
        return True
    except Exception as exc:
        err = str(exc)
        if "duplicate" in err.lower() or "unique" in err.lower() or "23505" in err:
            print(f"[db] redeem_promo_code: user {user_id} already redeemed a code")
            return False
        print(f"[db] redeem_promo_code FAILED code_id={code_id} user_id={user_id}: {exc}")
        logfire.error("redeem_promo_code failed", code_id=code_id, user_id=user_id, error=err)
        return False


async def set_app_user_trial(user_id: str, trial_ends_at: datetime) -> bool:
    """Set the trial_ends_at field on an app_users row."""
    client = _get_client()
    try:
        client.table("app_users").update(
            {"trial_ends_at": trial_ends_at.isoformat()}
        ).eq("id", user_id).execute()
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[db] set_app_user_trial FAILED user_id={user_id}: {exc}")
        logfire.error("set_app_user_trial failed", user_id=user_id, error=str(exc))
        return False


async def create_promo_code(
    code: str,
    created_by: str,
    description: str = "",
    max_uses: Optional[int] = 1,
    trial_days: int = 30,
    expires_at: Optional[datetime] = None,
) -> Optional[dict]:
    """
    Insert a new promo_codes row. Returns the row, or None if code already exists.
    code is uppercased before insert.
    """
    client = _get_client()
    payload: dict = {
        "code": code.upper().strip(),
        "created_by": created_by,
        "description": description,
        "max_uses": max_uses,
        "trial_days": trial_days,
        "is_active": True,
    }
    if expires_at is not None:
        payload["expires_at"] = expires_at.isoformat()
    try:
        res = client.table("promo_codes").insert(payload).execute()
        return res.data[0] if res.data else None
    except Exception as exc:
        err = str(exc)
        if "duplicate" in err.lower() or "unique" in err.lower() or "23505" in err:
            return None
        print(f"[db] create_promo_code FAILED code={code}: {exc}")
        logfire.error("create_promo_code failed", code=code, error=err)
        return None


async def get_all_promo_codes() -> list[dict]:
    """Return all promo codes ordered by creation date (newest first). For admin use."""
    client = _get_client()
    try:
        res = (
            client.table("promo_codes")
            .select("id,code,created_by,description,max_uses,uses_count,trial_days,expires_at,is_active,created_at")
            .order("created_at", desc=True)
            .execute()
        )
        return res.data or []
    except Exception as exc:
        print(f"[db] get_all_promo_codes FAILED: {exc}")
        logfire.error("get_all_promo_codes failed", error=str(exc))
        return []
