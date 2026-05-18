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

    # ── Sunday integrity score — every Sunday at 6 PM UTC ─────────────────────
    scheduler.add_job(
        _send_sunday_digests,
        trigger=CronTrigger(day_of_week="sun", hour=18, minute=0),
        id="sunday_digest",
        name="Sunday integrity score digest",
        replace_existing=True,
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
        from db.client import get_expired_unresolved_commitments, get_org_by_team_id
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
                # Look up by org UUID — need a helper
                from supabase import create_client
                client = create_client(settings.supabase_url, settings.supabase_service_key)
                res = client.table("organizations").select("bot_token").eq("id", org_id).single().execute()
                org_cache[org_id] = res.data.get("bot_token", "") if res.data else ""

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

    except Exception as exc:  # noqa: BLE001
        logfire.error("Accountability loop job failed", error=str(exc))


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
