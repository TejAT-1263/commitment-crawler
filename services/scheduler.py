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

    # ── Weekly eval harvest — every Monday at 7 AM UTC ────────────────────────
    # Pulls last 7 days of dismissed commitments and emails the dev team
    # formatted Case() objects ready to paste into evals/cases.py.
    # This closes the production feedback loop described in evals/LOOP.md step 7.
    scheduler.add_job(
        _weekly_eval_harvest,
        trigger=CronTrigger(day_of_week="mon", hour=7, minute=0),
        id="weekly_eval_harvest",
        name="Weekly eval harvest — dismissed cases → dev team email",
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
                client = create_client(settings.supabase_url, settings.supabase_service_key)
                res = client.table("organizations").select(
                    "bot_token"
                ).eq("id", org_id).single().execute()
                org_cache[org_id] = (res.data or {}).get("bot_token", "")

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
    anyone without Google Calendar connected still gets accountability.
    """
    try:
        from db.client import get_upcoming_unreminded_commitments, mark_reminder_sent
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
                    "bot_token"
                ).eq("id", org_id).single().execute()
                org_cache[org_id] = (res.data or {}).get("bot_token", "")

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


async def _weekly_eval_harvest() -> None:
    """
    Pull last 7 days of dismissed commitments and email the dev team
    formatted Case() objects ready to paste into evals/cases.py.

    This is step 7 of evals/LOOP.md, running autonomously so the eval
    dataset grows from production failures without manual intervention.

    Emails every address in settings.superadmin_email_set.
    Skips silently if no email provider is configured or no dismissals found.
    """
    try:
        from datetime import datetime, timezone, timedelta
        from supabase import create_client
        from config import settings
        from services.emailer import send_email

        recipients = settings.superadmin_email_set
        if not recipients:
            logfire.warn("eval_harvest: no superadmin emails configured — skipping")
            return

        db = create_client(settings.supabase_url, settings.supabase_service_key)
        since = (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()

        res = (
            db.table("commitments")
            .select(
                "id, task_summary, raw_context_snippet, confidence_score, "
                "original_message_text, llm_context_used, created_at"
            )
            .eq("dismissed", True)
            .gte("created_at", since)
            .order("created_at", desc=True)
            .limit(50)
            .execute()
        )
        rows = res.data or []

        logfire.info("eval_harvest complete", dismissed_count=len(rows))

        if not rows:
            # No dismissals this week — nothing to review
            return

        # ── Format as Case() objects ─────────────────────────────────────────
        lines = [
            "<p>Weekly eval harvest: <strong>{n} dismissed commitment(s)</strong> from the last 7 days.</p>".format(n=len(rows)),
            "<p>Review each. Assign a name + category. Paste into "
            "<code>evals/cases.py</code> (dev split only — never test).</p>",
            "<hr>",
            "<pre>",
            "_add(",
        ]

        for row in rows:
            msg  = (row.get("original_message_text") or row.get("raw_context_snippet") or "").replace('"', '\\"')
            ctx  = (row.get("llm_context_used") or "").replace('"', '\\"')
            conf = row.get("confidence_score", 0.0)
            task = row.get("task_summary", "")
            when = (row.get("created_at") or "")[:10]
            rid  = (row.get("id") or "")[:8]

            lines.append(f"    # id={rid}  date={when}  conf={conf:.2f}  extracted-task={task!r}")
            if ctx:
                lines.append(f"    # context: {ctx[:120]!r}")
            lines.append(f"    Case(")
            lines.append(f'        "TODO-{rid}",')
            lines.append(f'        {msg!r},')
            lines.append(f'        False,  # dismissed — was a FALSE POSITIVE')
            lines.append(f'        "TODO_category",')
            if ctx:
                lines.append(f'        context={ctx!r},')
            lines.append(f'        notes="harvested {when} conf={conf:.2f}",')
            lines.append(f'        split="dev",')
            lines.append(f'    ),')
            lines.append("")

        lines += [")", "</pre>",
                  "<p><small>Run <code>python scripts/harvest_dismissed.py</code> locally for the same output.</small></p>"]

        html = "\n".join(lines)
        subject = f"[CC Evals] {len(rows)} dismissed case(s) to review — {datetime.now(timezone.utc).strftime('%Y-%m-%d')}"

        for email in recipients:
            await send_email(to=email, subject=subject, html=html)

    except Exception as exc:  # noqa: BLE001
        logfire.error("eval_harvest job failed", error=str(exc))
