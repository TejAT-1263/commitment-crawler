"""
services/scheduler.py — Background job scheduler using APScheduler.

All periodic tasks live here:
  - Every 15 min : Gmail poll (new sent emails → extraction)
  - Every 30 min : Accountability check (expired calendar blocks → follow-up DM)
  - Every Sunday : Integrity score digest (weekly DM to all users)

The scheduler starts inside FastAPI's lifespan in main.py and runs
inside the same process — no Redis, no Celery, no extra infra needed for MVP.
"""
import logfire
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

scheduler = AsyncIOScheduler(timezone="UTC")


def start_scheduler() -> None:
    """Register all jobs and start the scheduler. Called from main.py lifespan."""

    # ── Gmail polling — every 15 minutes ──────────────────────────────────────
    scheduler.add_job(
        _poll_gmail,
        trigger=IntervalTrigger(minutes=15),
        id="gmail_poll",
        name="Gmail inbox poll",
        replace_existing=True,
        misfire_grace_time=120,
    )

    # ── Accountability loops — every 30 minutes ────────────────────────────────
    scheduler.add_job(
        _run_accountability_loops,
        trigger=IntervalTrigger(minutes=30),
        id="accountability_loops",
        name="Accountability follow-up check",
        replace_existing=True,
        misfire_grace_time=300,
    )

    # ── Pre-deadline reminders — every 20 minutes ─────────────────────────────
    # Runs more often than the post-deadline loop because it is time-sensitive:
    # a "due in 4 hours" nudge that arrives 3 hours late has lost most of its
    # value. This is the only accountability path that can still change the
    # outcome rather than record it.
    scheduler.add_job(
        _send_deadline_reminders,
        trigger=IntervalTrigger(minutes=20),
        id="deadline_reminders",
        name="Pre-deadline reminder check",
        replace_existing=True,
        misfire_grace_time=300,
    )

    # ── Sunday integrity score — every Sunday at 6 PM UTC ─────────────────────
    scheduler.add_job(
        _send_sunday_digests,
        trigger=CronTrigger(day_of_week="sun", hour=18, minute=0),
        id="sunday_digest",
        name="Sunday integrity score digest",
        replace_existing=True,
    )

    # ── Daily plan expiry check — every day at 2 AM UTC ───────────────────────
    scheduler.add_job(
        _downgrade_expired_plans,
        trigger=CronTrigger(hour=2, minute=0),
        id="plan_expiry_check",
        name="Downgrade expired paid plans to sandbox",
        replace_existing=True,
        misfire_grace_time=3600,
    )

    scheduler.start()
    logfire.info("Scheduler started", jobs=len(scheduler.get_jobs()))


def stop_scheduler() -> None:
    """Graceful shutdown. Called from main.py lifespan teardown."""
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logfire.info("Scheduler stopped")


# ── Job implementations ────────────────────────────────────────────────────────

async def _poll_gmail() -> None:
    """Fetch new sent emails from all connected Gmail accounts."""
    try:
        from routers.gmail import poll_all_gmail_accounts
        await poll_all_gmail_accounts()
    except Exception as exc:  # noqa: BLE001
        logfire.error("Gmail poll job failed", error=str(exc))


async def _run_accountability_loops() -> None:
    """
    Find commitments whose calendar block has expired but are unresolved,
    then send accountability check-in DMs via the org's bot token.
    """
    try:
        from db.client import get_expired_unresolved_commitments, get_org_by_team_id, mark_followup_sent
        from services.notifier import send_accountability_followup
        from supabase import create_client
        from config import settings

        expired = await get_expired_unresolved_commitments()
        logfire.info("Accountability check", expired_count=len(expired))

        # Group by org to batch bot token lookups
        org_cache: dict = {}
        for item in expired:
            org_id = item.get("org_id")
            if not org_id:
                continue

            if org_id not in org_cache:
                from supabase import create_client
                from db.client import PLAN_CONFIG, get_effective_plan
                client = create_client(settings.supabase_url, settings.supabase_service_key)
                res = client.table("organizations").select(
                    "bot_token, plan, plan_status, plan_expires_at"
                ).eq("id", org_id).single().execute()
                if res.data:
                    effective = get_effective_plan(res.data)
                    if not PLAN_CONFIG.get(effective, {}).get("follow_ups", False):
                        org_cache[org_id] = ""  # expired/sandbox = skip
                    else:
                        org_cache[org_id] = res.data.get("bot_token", "")
                else:
                    org_cache[org_id] = ""

            bot_token = org_cache.get(org_id, "")
            if not bot_token:
                continue

            from slack_sdk.web.async_client import AsyncWebClient
            slack_client = AsyncWebClient(token=bot_token)
            await send_accountability_followup(
                user_id=item["user_id"],
                record_id=item["id"],
                task_summary=item.get("task_summary", "your task"),
                slack_client=slack_client,
            )
            await mark_followup_sent(item["id"])

    except Exception as exc:  # noqa: BLE001
        logfire.error("Accountability loop job failed", error=str(exc))


async def _send_deadline_reminders() -> None:
    """
    Nudge confirmed commitments that are due soon but not yet complete.

    Unlike _run_accountability_loops this does NOT require a calendar event, so
    Sandbox users and anyone without Google Calendar connected still get
    accountability. It is gated on the same `follow_ups` plan flag.
    """
    try:
        from db.client import (
            get_upcoming_unreminded_commitments, mark_reminder_sent,
            PLAN_CONFIG, get_effective_plan,
        )
        from services.notifier import send_deadline_reminder
        from slack_sdk.web.async_client import AsyncWebClient
        from supabase import create_client
        from config import settings
        from datetime import datetime, timezone

        upcoming = await get_upcoming_unreminded_commitments(hours_ahead=4)
        if not upcoming:
            return
        logfire.info("Deadline reminder check", upcoming_count=len(upcoming))

        db = create_client(settings.supabase_url, settings.supabase_service_key)
        org_cache: dict = {}

        for item in upcoming:
            org_id = item.get("org_id")
            if not org_id:
                continue

            if org_id not in org_cache:
                res = db.table("organizations").select(
                    "bot_token, plan, plan_status, plan_expires_at"
                ).eq("id", org_id).single().execute()
                if res.data and PLAN_CONFIG.get(
                    get_effective_plan(res.data), {}
                ).get("follow_ups", False):
                    org_cache[org_id] = res.data.get("bot_token", "")
                else:
                    org_cache[org_id] = ""

            bot_token = org_cache.get(org_id, "")
            if not bot_token:
                continue

            deadline_raw = item.get("deadline")
            if not deadline_raw:
                continue
            try:
                deadline = datetime.fromisoformat(str(deadline_raw).replace("Z", "+00:00"))
            except ValueError:
                continue
            hours_left = (deadline - datetime.now(timezone.utc)).total_seconds() / 3600
            if hours_left <= 0:
                continue   # already due — the post-deadline loop owns this one

            sent = await send_deadline_reminder(
                user_id=item["user_id"],
                record_id=item["id"],
                task_summary=item.get("task_summary", "your task"),
                hours_left=hours_left,
                slack_client=AsyncWebClient(token=bot_token),
            )
            if sent:
                await mark_reminder_sent(item["id"])

    except Exception as exc:  # noqa: BLE001
        logfire.error("Deadline reminder job failed", error=str(exc))


async def _downgrade_expired_plans() -> None:
    """
    Check every org whose paid plan has expired and downgrade them to sandbox.
    Then DM the Slack admin so they know their plan lapsed.
    """
    try:
        from db.client import downgrade_expired_orgs, get_org_by_team_id
        from config import settings
        from supabase import create_client
        from slack_sdk.web.async_client import AsyncWebClient

        downgraded_ids = await downgrade_expired_orgs()
        if not downgraded_ids:
            return

        logfire.info("Plan expiry check", downgraded=len(downgraded_ids))

        # Fetch the full org record to get bot_token, admin Slack user ID, and admin email
        from services.emailer import send_plan_expiry_email
        db = create_client(settings.supabase_url, settings.supabase_service_key)
        for org_id in downgraded_ids:
            try:
                res = db.table("organizations").select(
                    "bot_token, admin_slack_user_id, slack_team_name, admin_email"
                ).eq("id", org_id).single().execute()
                org = res.data
                if not org:
                    continue
                bot_token  = org.get("bot_token", "")
                admin_id   = org.get("admin_slack_user_id", "")
                admin_email = org.get("admin_email", "")
                name       = org.get("slack_team_name", "your workspace")
                renew_url  = f"{settings.app_base_url}/auth?mode=signup"

                # Slack DM (existing)
                if bot_token and admin_id:
                    client = AsyncWebClient(token=bot_token)
                    await client.chat_postMessage(
                        channel=admin_id,
                        text=(
                            f"⚠️ *Your Commitment Crawler plan for {name} has expired.*\n\n"
                            f"Your workspace has been moved back to the Sandbox plan "
                            f"(3 users · 50 commitments/month · no calendar blocking).\n\n"
                            f"To restore full access, renew your plan: <{renew_url}|Re-activate →>"
                        ),
                    )

                # Email notification (new — catches admins who don't check Slack)
                if admin_email:
                    await send_plan_expiry_email(
                        to=admin_email,
                        workspace_name=name,
                        renew_url=renew_url,
                    )

            except Exception as exc:
                logfire.error("Expiry notification failed", org_id=org_id, error=str(exc))

    except Exception as exc:
        logfire.error("Plan expiry check job failed", error=str(exc))


async def _send_sunday_digests() -> None:
    """Send weekly integrity score digests to all orgs."""
    try:
        from config import settings
        from supabase import create_client
        from services.integrity_score import send_org_integrity_digests

        client = create_client(settings.supabase_url, settings.supabase_service_key)
        orgs = client.table("organizations").select("*").execute().data or []
        logfire.info("Sunday digest run", orgs=len(orgs))

        for org in orgs:
            await send_org_integrity_digests(org)

    except Exception as exc:  # noqa: BLE001
        logfire.error("Sunday digest job failed", error=str(exc))
