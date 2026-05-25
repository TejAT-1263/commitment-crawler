"""
routers/slack.py — Slack Events API + Interactivity + Slash Commands.

Multi-tenant: every event carries team_id. We look up the org's bot token
from the database so each workspace uses its own credentials.

Endpoints:
  POST /webhooks/slack/events      — Slack Events API (messages)
  POST /webhooks/slack/interact    — Button click payloads
  POST /webhooks/slack/commands    — Slash commands (/cc status, /cc week)
"""
import asyncio
import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
import logfire

# ── Org TTL cache (saves one DB round-trip per message in active workspaces) ──
_ORG_CACHE: dict[str, tuple[dict, float]] = {}
_ORG_TTL = 120  # seconds — org config rarely changes
import aiohttp
from fastapi import APIRouter, Request, Response, HTTPException, BackgroundTasks
from slack_sdk.web.async_client import AsyncWebClient

from config import settings
from security import make_calendar_token
from services.extractor import extract_commitment, should_skip
from services.notifier import send_confirmation_dm
from services.onboarder import (
    send_employee_intro_dm,
    should_resend_calendar_prompt,
)
from db.client import (
    get_org_by_team_id,
    get_user,
    upsert_user,
    update_last_reminded,
    update_commitment_status,
    get_commitment,
    get_weekly_stats,
    get_open_commitments_for_user,
    insert_commitment,
    delete_user_commitments,
    get_org_user_count,
    get_org_monthly_commitment_count,
    get_plan_notified_at,
    set_plan_notified_now,
    get_effective_plan,
    set_user_opted_out,
    PLAN_CONFIG,
)
from schemas.commitment import CommitmentRecord

router = APIRouter(tags=["slack"])


# ── Signature verification ─────────────────────────────────────────────────────

def _verify_slack_signature(body: bytes, timestamp: str, signature: str) -> bool:
    if abs(time.time() - float(timestamp)) > 300:
        return False
    sig_basestring = f"v0:{timestamp}:{body.decode('utf-8')}"
    expected = "v0=" + hmac.new(
        settings.slack_signing_secret.encode(),
        sig_basestring.encode(),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


def _require_valid_signature(request: Request, body: bytes) -> None:
    timestamp = request.headers.get("X-Slack-Request-Timestamp", "")
    signature = request.headers.get("X-Slack-Signature", "")
    if not _verify_slack_signature(body, timestamp, signature):
        raise HTTPException(status_code=403, detail="Invalid Slack signature")


# ── Conversation context (for short affirmative replies) ──────────────────────

async def _fetch_channel_context(channel_id: str, before_ts: str, bot_token: str, limit: int = 5) -> str:
    """
    Fetch the last N human messages before this one.
    Used to give the LLM context for short replies like 'ok', 'sure', 'on it'.
    Skips bot messages and empty messages.
    """
    if not channel_id or not bot_token:
        return ""
    try:
        client = AsyncWebClient(token=bot_token)
        resp = await client.conversations_history(
            channel=channel_id,
            latest=before_ts,
            limit=limit,
            inclusive=False,
        )
        lines = []
        for msg in reversed(resp.get("messages", [])):
            text = (msg.get("text") or "").strip()
            if text and not msg.get("bot_id") and not msg.get("subtype"):
                lines.append(f"- {text}")
        return "\n".join(lines) if lines else ""
    except Exception as exc:
        print(f"[pipeline] context fetch failed: {exc}")
        return ""


# ── Display name resolution ────────────────────────────────────────────────────

async def _resolve_display_name(user_id: str, bot_token: str) -> str:
    """Call Slack users.info to get the real display name. Falls back to user_id."""
    try:
        client = AsyncWebClient(token=bot_token)
        resp = await client.users_info(user=user_id)
        profile = resp["user"]["profile"]
        return profile.get("display_name") or profile.get("real_name") or user_id
    except Exception:  # noqa: BLE001
        return user_id


# ── Channel name resolution ────────────────────────────────────────────────────

async def _resolve_channel_name(channel_id: str, bot_token: str) -> str:
    try:
        client = AsyncWebClient(token=bot_token)
        resp = await client.conversations_info(channel=channel_id)
        return resp["channel"].get("name", channel_id)
    except Exception:  # noqa: BLE001
        return channel_id


# ── Core message pipeline ──────────────────────────────────────────────────────

async def _process_slack_message(
    team_id: str,
    user_id: str,
    channel_id: str,
    message_ts: str,
    text: str,
) -> None:
    """
    Full async pipeline — runs in background after 200 OK is returned to Slack.

    1. Look up org (get bot_token, org_id, confidence_threshold)
    2. Look up or create user record
    3. If first-time user → send intro DM (even before extraction)
    4. Extract commitment via LLM
    5. If valid → insert DB record → send confirmation DM
    """
    import uuid
    trace_id = uuid.uuid4().hex[:12]
    print(f"[pipeline] START trace={trace_id} team={team_id} user={user_id} text={text[:60]!r}")
    try:
        await _run_pipeline(team_id, user_id, channel_id, message_ts, text, trace_id=trace_id)
    except Exception as exc:
        import traceback
        print(f"[pipeline] UNCAUGHT ERROR trace={trace_id}: {exc}")
        traceback.print_exc()


async def _run_pipeline(
    team_id: str,
    user_id: str,
    channel_id: str,
    message_ts: str,
    text: str,
    trace_id: str = "",
) -> None:
    with logfire.span("process_slack_message", team=team_id, user=user_id, trace_id=trace_id):

        # ① Org lookup (cached — most messages come from the same org)
        print(f"[pipeline] looking up org for team_id={team_id}")
        _now = time.time()
        _cached = _ORG_CACHE.get(team_id)
        if _cached and _now < _cached[1]:
            org = _cached[0]
        else:
            org = await get_org_by_team_id(team_id)
            if org:
                _ORG_CACHE[team_id] = (org, _now + _ORG_TTL)
        if not org:
            print(f"[pipeline] ORG NOT FOUND for team_id={team_id}")
            logfire.warn("Message from unregistered org", team_id=team_id)
            return

        bot_token = org["bot_token"]
        org_id = org["id"]
        threshold = org.get("confidence_threshold", 0.50)
        print(f"[pipeline] org found trace={trace_id} org_id={org_id} threshold={threshold}")

        # ── Plan enforcement ──────────────────────────────────────────────────
        # get_effective_plan checks plan_status AND plan_expires_at so a
        # cancelled or lapsed subscription is automatically treated as sandbox.
        plan_key = get_effective_plan(org)
        plan_cfg = PLAN_CONFIG.get(plan_key, PLAN_CONFIG["sandbox"])

        # ── Channel scope enforcement ─────────────────────────────────────────
        # If monitor_all_channels is off, only process DMs (channel_id starts with D)
        if not org.get("monitor_all_channels", True) and not channel_id.startswith("D"):
            print(f"[pipeline] SKIPPED: monitor_all_channels=false and channel={channel_id} is not a DM")
            return

        # Check existing user BEFORE limit enforcement — existing users are
        # always allowed through; the limit only blocks new users from joining.
        user = await get_user(user_id, org_id)
        is_new_user = user is None

        # ── Opt-out check ─────────────────────────────────────────────────────
        if user and user.get("opted_out"):
            print(f"[pipeline] SKIPPED: user={user_id} has opted out of monitoring")
            return

        # User-limit + monthly-limit checks — run both DB queries in parallel
        # when both limits apply (sandbox plan hits both), halving the wait time.
        need_user_count    = is_new_user and plan_cfg["user_limit"] is not None
        need_monthly_count = plan_cfg["monthly_commitment_limit"] is not None

        if need_user_count and need_monthly_count:
            user_count, monthly = await asyncio.gather(
                get_org_user_count(org_id),
                get_org_monthly_commitment_count(org_id),
            )
        elif need_user_count:
            user_count = await get_org_user_count(org_id)
            monthly = 0
        elif need_monthly_count:
            monthly = await get_org_monthly_commitment_count(org_id)
            user_count = 0
        else:
            user_count = monthly = 0

        if need_user_count and user_count >= plan_cfg["user_limit"]:
            print(f"[pipeline] PLAN LIMIT user_count={user_count} limit={plan_cfg['user_limit']}")
            await _notify_plan_limit(org, bot_token, "user_limit", plan_cfg)
            return

        if need_monthly_count and monthly >= plan_cfg["monthly_commitment_limit"]:
            print(f"[pipeline] PLAN LIMIT monthly={monthly} limit={plan_cfg['monthly_commitment_limit']}")
            await _notify_plan_limit(org, bot_token, "commitment_limit", plan_cfg)
            return
        # ─────────────────────────────────────────────────────────────────────

        # ② Skip provably empty/emoji-only messages early — saves a Slack API round-trip.
        print(f"[pipeline] extracting commitment from: {text[:60]!r}")
        if should_skip(text):
            print(f"[pipeline] skip: no letter characters")
            # Still need name + channel for the intro DM if first-time user
            if is_new_user:
                display_name, channel_name = await asyncio.gather(
                    _resolve_display_name(user_id, bot_token),
                    _resolve_channel_name(channel_id, bot_token),
                )
                await send_employee_intro_dm(
                    user_id=user_id, team_id=team_id,
                    channel_name=channel_name, commitment_snippet=text,
                    bot_token=bot_token,
                    calendar_available=plan_cfg["calendar_blocking"],
                )
            return

        # ③ Fire name resolution + context fetch in parallel — the two biggest
        #    serial waits before the LLM call. Context is only fetched for short
        #    messages (≤15 words) where prior context disambiguates affirmatives.
        words = text.split()

        async def _maybe_fetch_ctx() -> str:
            if len(words) <= 15:
                ctx = await _fetch_channel_context(channel_id, message_ts, bot_token)
                if ctx:
                    print(f"[pipeline] fetched context ({len(words)} words): {ctx[:80]!r}")
                return ctx
            return ""

        display_name, channel_name, context = await asyncio.gather(
            _resolve_display_name(user_id, bot_token),
            _resolve_channel_name(channel_id, bot_token),
            _maybe_fetch_ctx(),
        )
        print(f"[pipeline] resolved name={display_name!r}")

        # ④ Create user record if first time (needs display_name from above)
        if is_new_user:
            await upsert_user(slack_user_id=user_id, org_id=org_id, display_name=display_name)
            user = await get_user(user_id, org_id)

        extraction = await extract_commitment(text, sender_name=display_name, conversation_context=context)
        print(f"[pipeline] extraction result: is_commitment={extraction.is_commitment} confidence={extraction.confidence_score:.2f}")

        if not extraction.is_commitment or extraction.confidence_score < threshold or not extraction.task_summary.strip():
            logfire.info(
                "No commitment",
                user=user_id,
                confidence=extraction.confidence_score,
            )
            # Still onboard new users even if this message wasn't a commitment
            if is_new_user:
                await send_employee_intro_dm(
                    user_id=user_id,
                    team_id=team_id,
                    channel_name=channel_name,
                    commitment_snippet=text,
                    bot_token=bot_token,
                    calendar_available=plan_cfg["calendar_blocking"],
                )
            return

        # ⑤ First-time user with a real commitment → intro DM
        if is_new_user:
            await send_employee_intro_dm(
                user_id=user_id,
                team_id=team_id,
                channel_name=channel_name,
                commitment_snippet=extraction.raw_context_snippet or text,
                bot_token=bot_token,
                calendar_available=plan_cfg["calendar_blocking"],
            )
        elif user and not user.get("calendar_connected") and plan_cfg["calendar_blocking"]:
            # Returning user on paid plan who hasn't connected calendar — re-prompt weekly
            if await should_resend_calendar_prompt(user.get("last_reminded_at")):
                await send_employee_intro_dm(
                    user_id=user_id,
                    team_id=team_id,
                    channel_name=channel_name,
                    commitment_snippet=extraction.raw_context_snippet or text,
                    bot_token=bot_token,
                    calendar_available=True,
                )
                await update_last_reminded(user_id, org_id)

        # ⑥ Insert commitment + send confirmation DM
        record = CommitmentRecord(
            **extraction.model_dump(),
            user_id=user_id,
            channel_id=channel_id,
            message_ts=message_ts,
            org_id=org_id,
        )
        print(f"[pipeline] inserting commitment to DB...")
        record_id = await insert_commitment(record)
        print(f"[pipeline] insert result: record_id={record_id}")
        if record_id:
            # Skip DM if this is a message edit and the commitment is already confirmed
            existing = await get_commitment(record_id)
            if existing and getattr(existing, "confirmed", False):
                print(f"[pipeline] message edit on already-confirmed commitment — skipping DM")
                logfire.info("Skipped DM: commitment already confirmed", record_id=record_id)
                return
            print(f"[pipeline] sending ephemeral notification to user={user_id} in channel={channel_id}")
            client = AsyncWebClient(token=bot_token)
            dm_result = await send_confirmation_dm(
                user_id, extraction, record_id,
                channel_id=channel_id,
                slack_client=client,
                calendar_available=plan_cfg["calendar_blocking"],
            )
            print(f"[pipeline] notification sent: {dm_result}")
            logfire.info("Commitment queued", record_id=record_id, user=display_name)
        else:
            print(f"[pipeline] insert returned None — possible duplicate message_ts")


# ── Events endpoint ────────────────────────────────────────────────────────────

@router.post("/events")
async def slack_events(request: Request, background_tasks: BackgroundTasks):
    body = await request.body()
    _require_valid_signature(request, body)
    payload = json.loads(body)

    # URL verification challenge (one-time Slack setup)
    if payload.get("type") == "url_verification":
        return {"challenge": payload["challenge"]}

    # Slack retries the same event if we don't respond in 3s.
    # Returning 200 immediately prevents double-processing.
    if request.headers.get("X-Slack-Retry-Num"):
        return Response(status_code=200)

    event = payload.get("event", {})
    team_id = payload.get("team_id", "")

    if event.get("type") == "message" and not event.get("bot_id"):
        subtype = event.get("subtype")

        if not subtype:
            # Fresh new message — run full pipeline
            user_id    = event.get("user", "")
            channel_id = event.get("channel", "")
            message_ts = event.get("ts", "")
            text       = event.get("text", "")
            if user_id and text.strip() and team_id:
                background_tasks.add_task(
                    _process_slack_message,
                    team_id=team_id, user_id=user_id,
                    channel_id=channel_id, message_ts=message_ts,
                    text=text[:3000],  # guard against extremely long messages
                )

        elif subtype == "message_changed":
            # User edited a message — re-run pipeline on the updated text
            # Deduplication: same message_ts means same record will be upserted
            msg = event.get("message", {})
            user_id    = msg.get("user", "")
            channel_id = event.get("channel", "")
            message_ts = msg.get("ts", "")
            text       = msg.get("text", "")
            if user_id and text.strip() and team_id:
                print(f"[events] message_changed ts={message_ts} — re-running pipeline")
                background_tasks.add_task(
                    _process_slack_message,
                    team_id=team_id, user_id=user_id,
                    channel_id=channel_id, message_ts=message_ts,
                    text=text[:3000],
                )

    return Response(status_code=200)


# ── Interactivity endpoint ─────────────────────────────────────────────────────

@router.post("/interact")
async def slack_interact(request: Request, background_tasks: BackgroundTasks):
    body = await request.body()
    _require_valid_signature(request, body)

    form = await request.form()
    payload = json.loads(form.get("payload", "{}"))

    actions = payload.get("actions", [])
    if not actions:
        return Response(status_code=200)

    action     = actions[0]
    action_id  = action.get("action_id")
    record_id  = action.get("value")
    user_id    = payload.get("user", {}).get("id", "")
    team_id    = payload.get("team", {}).get("id", "")
    channel_id = payload.get("channel", {}).get("id", "")

    logfire.info("Button tapped", action=action_id, record=record_id, user=user_id)

    # Map action → response text and DB update to run in background
    ACTION_MAP = {
        "confirm_commitment":      "Confirmed. I'll block time on your calendar and follow up if it's not done.",
        "confirm_commitment_free": "Got it — commitment saved. Upgrade to a paid plan to auto-block your calendar.",
        "dismiss_commitment":      "Dismissed. I won't track this one.",
        "mark_completed":          "Marked complete. Well done.",
        "delay_commitment":        "Pushed to tomorrow morning. I'll remind you then.",
    }

    if action_id not in ACTION_MAP or not record_id:
        return Response(status_code=200)

    response_url = payload.get("response_url", "")

    # For calendar blocking: return a bare 200 immediately (Slack stops its
    # own spinner), then let the background task post the loading state via
    # response_url as its very first action — that reliably removes the buttons.
    # Final success/failure is also posted via response_url once the calendar
    # API call completes.
    if action_id == "confirm_commitment":
        background_tasks.add_task(
            _handle_confirm,
            record_id=record_id, user_id=user_id, team_id=team_id,
            channel_id=channel_id, response_url=response_url,
        )
        return Response(status_code=200)

    # All other actions are fast — replace message immediately in this response.
    if action_id == "confirm_commitment_free":
        background_tasks.add_task(_handle_confirm, record_id=record_id, user_id=user_id, team_id=team_id, channel_id=channel_id)
    elif action_id == "dismiss_commitment":
        background_tasks.add_task(update_commitment_status, record_id=record_id, confirmed=False, completed=True)
    elif action_id == "mark_completed":
        background_tasks.add_task(update_commitment_status, record_id=record_id, confirmed=True, completed=True)
    elif action_id == "delay_commitment":
        background_tasks.add_task(_handle_delay, record_id=record_id, user_id=user_id, team_id=team_id)

    return {
        "response_type": "ephemeral",
        "replace_original": True,
        "text": ACTION_MAP[action_id],
        "blocks": [],
    }


# ── Slash commands endpoint ────────────────────────────────────────────────────

@router.post("/commands")
async def slack_commands(request: Request):
    """
    Handles Slack slash commands.

    /cc status  — shows open commitments for the user
    /cc week    — shows weekly integrity score
    /cc help    — shows available commands
    """
    body = await request.body()
    _require_valid_signature(request, body)

    form = await request.form()
    command = form.get("command", "")
    text    = (form.get("text") or "").strip().lower()
    user_id = form.get("user_id", "")
    team_id = form.get("team_id", "")

    if command != "/cc":
        return {"text": "Unknown command."}

    org = await get_org_by_team_id(team_id)
    if not org:
        return {"text": "❌ Your workspace isn't registered with Commitment Crawler yet."}

    org_id = org["id"]

    if text in ("status", "open", ""):
        commitments = await get_open_commitments_for_user(user_id, org_id)
        if not commitments:
            return {"text": "✅ You have no open commitments right now. Clean slate!"}

        lines = "\n".join(
            f"• *{c.task_summary}* — {c.urgency_classification.value} urgency"
            + (f", due {c.deadline.strftime('%b %d')}" if c.deadline else "")
            for c in commitments[:10]
        )
        return {
            "response_type": "ephemeral",
            "text": f"📋 *Your open commitments ({len(commitments)}):*\n{lines}",
        }

    elif text in ("week", "score", "stats"):
        plan_cfg = PLAN_CONFIG.get(get_effective_plan(org), PLAN_CONFIG["sandbox"])
        stats = await get_weekly_stats(user_id, org_id)
        total     = stats["total"]
        completed = stats["completed"]
        score     = round((completed / total * 100) if total else 100)
        open_list = stats.get("open_loops", [])

        emoji = "🏆" if score >= 90 else "🟡" if score >= 70 else "⚠️"
        msg = (
            f"{emoji} *Your week: {score}% follow-through*\n"
            f"You completed {completed} of {total} commitments.\n"
        )
        if open_list:
            msg += "\n*Still open:*\n" + "\n".join(f"• {t}" for t in open_list[:5])

        if not plan_cfg["integrity_scores"]:
            upgrade_url = f"{settings.app_base_url}/app"
            msg += (
                f"\n\n_You're on the free Sandbox plan. Upgrade to get automatic Sunday "
                f"integrity digests, team-wide scores, and accountability follow-ups._\n"
                f"<{upgrade_url}|Upgrade from your dashboard →>"
            )
        return {"response_type": "ephemeral", "text": msg}

    elif text == "connect":
        plan_cfg = PLAN_CONFIG.get(get_effective_plan(org), PLAN_CONFIG["sandbox"])
        if not plan_cfg["calendar_blocking"]:
            return {
                "response_type": "ephemeral",
                "text": (
                    "📅 *Calendar blocking is available on paid plans.*\n"
                    f"Upgrade to Professional or Workspace to auto-block time for every commitment you confirm.\n\n"
                    f"<{settings.app_base_url}/app|View upgrade options →>"
                ),
            }
        user_record = await get_user(user_id, org_id)
        if user_record and user_record.get("calendar_connected"):
            return {
                "response_type": "ephemeral",
                "text": "✅ Your Google Calendar is already connected! Every commitment you confirm automatically gets a calendar block.",
            }
        _cal_tok = make_calendar_token(user_id, team_id)
        calendar_link = f"{settings.app_base_url}/connect-calendar?user={user_id}&org={team_id}&token={_cal_tok}"
        return {
            "response_type": "ephemeral",
            "text": "📅 Connect your Google Calendar",
            "blocks": [
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": (
                            "📅 *Connect your Google Calendar*\n"
                            "Takes 30 seconds — after that, every commitment you confirm will automatically block time on your calendar."
                        ),
                    },
                },
                {
                    "type": "actions",
                    "elements": [
                        {
                            "type": "button",
                            "text": {"type": "plain_text", "text": "Connect Google Calendar →", "emoji": False},
                            "url": calendar_link,
                            "action_id": "open_calendar_connect",
                            "style": "primary",
                        }
                    ],
                },
            ],
        }

    elif text in ("upgrade", "plans", "pricing"):
        current_plan_key = get_effective_plan(org)
        current_cfg = PLAN_CONFIG.get(current_plan_key, PLAN_CONFIG["sandbox"])
        dashboard_url = f"{settings.app_base_url}/app"

        if current_plan_key in ("workspace", "self_hosted"):
            return {
                "response_type": "ephemeral",
                "text": (
                    f"✅ You're on the *{current_cfg['display_name']}* plan — you already have all features.\n"
                    f"Manage your account: <{dashboard_url}|Dashboard →>"
                ),
            }

        sandbox_note = (
            f"_Your Sandbox plan includes 1 user and {current_cfg['monthly_commitment_limit']} commitments/month._\n"
            if current_plan_key == "sandbox" else ""
        )
        lines = [
            f"*Your current plan: {current_cfg['display_name']}* ({current_cfg['price_display']})",
            sandbox_note,
            "*Available upgrades:*",
            f"• *Professional* — $4.99/user/mo · 1 user · Calendar blocking · Follow-ups · Weekly score",
            f"• *Workspace* — $29/mo flat · Unlimited users · All features · Admin dashboard ⭐ Most popular",
            f"• *Self-Hosted* — $19/mo · Your servers · Full source code · All Workspace features",
            "",
            f"<{dashboard_url}|View upgrade options →>",
        ]
        return {"response_type": "ephemeral", "text": "\n".join(lines)}

    elif text == "help":
        return {
            "response_type": "ephemeral",
            "text": (
                "*Commitment Crawler commands:*\n"
                "• `/cc status` — view your open commitments\n"
                "• `/cc week` — see your weekly integrity score\n"
                "• `/cc connect` — connect your Google Calendar\n"
                "• `/cc upgrade` — see plan options and pricing\n"
                "• `/cc privacy` — see exactly what data we store\n"
                "• `/cc off` — pause monitoring for your messages\n"
                "• `/cc on` — resume monitoring\n"
                "• `/cc delete` — permanently delete all your data\n"
                "• `/cc help` — show this message\n\n"
                "Everything else happens automatically in the channel."
            ),
        }

    elif text == "privacy":
        return {
            "response_type": "ephemeral",
            "text": (
                "*Your privacy with Commitment Crawler:*\n\n"
                "• I only see messages in channels I've been explicitly invited to\n"
                "• Messages are analyzed by Groq AI (groq.com) — Groq does not train on API data\n"
                "• I store the commitment *summary* only — not your full message text\n"
                "• Your data is isolated to this workspace — never shared with other organizations\n"
                "• You can delete all your data at any time with `/cc delete`\n"
                f"• Full privacy policy: {settings.app_base_url}/privacy"
            ),
        }

    elif text in ("delete", "delete confirm"):
        if text == "delete":
            return {
                "response_type": "ephemeral",
                "text": (
                    "⚠️ *This will permanently delete all your commitment records from Commitment Crawler.*\n"
                    "This cannot be undone.\n\n"
                    "Type `/cc delete confirm` to proceed, or ignore this to cancel."
                ),
            }
        count = await delete_user_commitments(user_id, org_id)
        return {
            "response_type": "ephemeral",
            "text": (
                f"✅ Done. {count} commitment record(s) deleted. "
                "All your data has been removed from Commitment Crawler."
            ),
        }

    elif text == "off":
        await set_user_opted_out(user_id, org_id, opted_out=True)
        return {
            "response_type": "ephemeral",
            "text": (
                "🔕 *Monitoring paused.* Commitment Crawler will no longer track your messages.\n"
                "Type `/cc on` any time to resume."
            ),
        }

    elif text == "on":
        await set_user_opted_out(user_id, org_id, opted_out=False)
        return {
            "response_type": "ephemeral",
            "text": (
                "🔔 *Monitoring resumed.* Commitment Crawler is tracking your commitments again.\n"
                "Type `/cc off` to pause at any time."
            ),
        }

    return {"text": "Unknown subcommand. Try `/cc help`."}


# ── Background helpers ─────────────────────────────────────────────────────────

async def _handle_confirm(record_id: str, user_id: str, team_id: str, channel_id: str = "", response_url: str = "") -> None:
    from services.calendar import schedule_commitment_block

    # Mutable context so _finish can fall back to DM after bot_token is known
    _ctx: dict = {"bot_token": ""}

    async def _finish(text: str, blocks: list | None = None) -> None:
        """Update the Slack message via response_url, or fall back to DM."""
        if response_url:
            await _replace_ephemeral(response_url, text, blocks=blocks)
        elif _ctx.get("bot_token"):
            logfire.warn("response_url empty — falling back to DM", user=user_id, record=record_id)
            try:
                _client = AsyncWebClient(token=_ctx["bot_token"])
                kw: dict = {"channel": user_id, "text": text}
                if blocks:
                    kw["blocks"] = blocks
                await _client.chat_postMessage(**kw)
            except Exception as _exc:
                logfire.error("Fallback DM failed", user=user_id, error=str(_exc))
        else:
            logfire.warn("response_url empty and no bot_token — could not notify user", user=user_id, record=record_id)

    # Idempotency guard — if already confirmed+blocked (double-tap / retry),
    # report success immediately without touching the calendar API again.
    existing = await get_commitment(record_id)
    if existing and getattr(existing, "confirmed", False) and getattr(existing, "calendar_event_id", None):
        await _finish("✅ Already blocked — your calendar is up to date.")
        return

    # Replace buttons with loading state immediately — this is the first network
    # call so it fires within milliseconds of the 200 OK response.
    await _finish("⏳ *Blocking your calendar…*")

    # Wrap ALL post-spinner logic so any unhandled exception resolves the spinner
    # instead of leaving it showing forever.
    try:
        from services.calendar import schedule_commitment_block

        await update_commitment_status(record_id=record_id, confirmed=True)
        org = await get_org_by_team_id(team_id)
        if not org:
            await _finish("❌ Something went wrong — couldn't find your workspace.")
            return

        # Make bot_token available to _finish for DM fallback
        _ctx["bot_token"] = org.get("bot_token", "")

        # Calendar blocking is a paid feature — re-evaluate effective plan here
        plan_key = get_effective_plan(org)
        plan_cfg = PLAN_CONFIG.get(plan_key, PLAN_CONFIG["sandbox"])
        if not plan_cfg["calendar_blocking"]:
            await _finish("Your commitment is confirmed. Upgrade to a paid plan to auto-block your calendar.")
            return

        user = await get_user(user_id, org["id"])
        calendar_connected = user.get("calendar_connected") if user else False
        entity_id = user.get("composio_entity_id", "default") if user else "default"

        # For meetings, refuse to create a calendar block in the past.
        record = await get_commitment(record_id)
        if record and getattr(record, "is_meeting", False) and record.deadline:
            from services.calendar import _get_user_timezone
            from zoneinfo import ZoneInfo
            user_tz_str = await _get_user_timezone(user_id, org.get("bot_token", ""))
            user_tz = ZoneInfo(user_tz_str)
            deadline_naive = record.deadline.replace(tzinfo=None)
            now_local_naive = datetime.now(user_tz).replace(tzinfo=None)
            if deadline_naive < now_local_naive:
                await _finish(
                    "⏰ This meeting was scheduled for a time that's already passed — "
                    "I've logged it but haven't blocked your calendar. "
                    "If it's been rescheduled, just share the new time in Slack and I'll pick it up."
                )
                return

        # Use Block Kit button — mrkdwn <URL|text> encodes & → &amp; and breaks the link.
        if not calendar_connected:
            _cal_tok = make_calendar_token(user_id, team_id)
            calendar_link = f"{settings.app_base_url}/connect-calendar?user={user_id}&org={team_id}&token={_cal_tok}"
            await _finish(
                "📅 Connect your Google Calendar to block time automatically. Takes 30 seconds.",
                blocks=[
                    {
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": "📅 *Connect your Google Calendar to block time automatically.*\nYour commitment is confirmed. Takes 30 seconds.",
                        },
                    },
                    {
                        "type": "actions",
                        "elements": [
                            {
                                "type": "button",
                                "text": {"type": "plain_text", "text": "👉 Connect Google Calendar", "emoji": True},
                                "url": calendar_link,
                                "action_id": "open_calendar_connect",
                                "style": "primary",
                            }
                        ],
                    },
                ],
            )
            print(f"[confirm] Sent calendar connect nudge to {user_id}")
            return

        event_id = await schedule_commitment_block(
            record_id=record_id,
            user_id=user_id,
            entity_id=entity_id,
            bot_token=org.get("bot_token", ""),
        )

        if event_id:
            await _finish("✅ Done — I've blocked time on your calendar.")
        else:
            # Give the user something actionable, not just a generic error.
            # If calendar_connected=True but event_id is None, most likely the
            # Composio token needs to be refreshed — reconnecting fixes it.
            _cal_tok = make_calendar_token(user_id, team_id)
            _reconnect = f"{settings.app_base_url}/connect-calendar?user={user_id}&org={team_id}&token={_cal_tok}"
            await _finish(
                "⚠️ Couldn't create the calendar block. Reconnect Google Calendar to fix this.",
                blocks=[
                    {
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": (
                                "⚠️ *Couldn't create the calendar block.*\n"
                                "This usually means your Google Calendar connection needs to be refreshed.\n\n"
                                "_Your commitment is saved — you can confirm again once reconnected._"
                            ),
                        },
                    },
                    {
                        "type": "actions",
                        "elements": [
                            {
                                "type": "button",
                                "text": {"type": "plain_text", "text": "Reconnect Google Calendar →", "emoji": False},
                                "url": _reconnect,
                                "action_id": "open_calendar_reconnect",
                            }
                        ],
                    },
                ],
            )

    except Exception as exc:
        import traceback
        print(f"[confirm] UNCAUGHT ERROR: {exc}")
        traceback.print_exc()
        logfire.error("_handle_confirm unhandled error", user=user_id, record=record_id, error=str(exc))
        await _finish("❌ Something went wrong on our end. Your commitment is saved — try again in a moment.")


async def _handle_delay(record_id: str, user_id: str, team_id: str) -> None:
    from services.calendar import reschedule_to_tomorrow
    record = await get_commitment(record_id)
    if not record:
        return
    org = await get_org_by_team_id(team_id)
    if not org:
        return
    user = await get_user(user_id, org["id"])
    calendar_connected = user.get("calendar_connected") if user else False
    if not calendar_connected:
        # Calendar not connected — nothing to reschedule; silently skip
        print(f"[delay] user={user_id} has no calendar connected, skipping reschedule")
        return
    entity_id = user.get("composio_entity_id", "default") if user else "default"
    bot_token = org.get("bot_token", "")
    await reschedule_to_tomorrow(record, user_id, entity_id=entity_id, bot_token=bot_token)


async def _notify_plan_limit(org: dict, bot_token: str, limit_type: str, plan_cfg: dict) -> None:
    """
    DM the workspace admin when the org hits a plan limit.
    Throttled to once every 24 hours so the admin isn't spammed.
    """
    from datetime import timedelta
    org_id = org["id"]
    admin_slack_id = org.get("admin_slack_user_id", "")

    if not admin_slack_id or not bot_token:
        return

    # Throttle — only DM once every 24 hours
    last = await get_plan_notified_at(org_id)
    if last and (datetime.now(timezone.utc) - last) < timedelta(hours=24):
        return

    await set_plan_notified_now(org_id)

    plan_name = plan_cfg.get("display_name", "Sandbox")
    upgrade_url = f"{settings.app_base_url}/auth?mode=signup"

    if limit_type == "user_limit":
        limit_val = plan_cfg["user_limit"]
        text = (
            f"📊 *Your workspace has reached the {plan_name} plan user limit ({limit_val} users).*\n\n"
            f"New team members are being silently skipped until you upgrade.\n"
            f"Upgrade to Workspace ($29/mo) for unlimited users → <{upgrade_url}|Get access>"
        )
    else:
        limit_val = plan_cfg["monthly_commitment_limit"]
        text = (
            f"📊 *Your workspace has hit the {plan_name} commitment limit ({limit_val}/month).*\n\n"
            f"New commitments are being silently skipped until you upgrade or next month begins.\n"
            f"Upgrade to Professional or Workspace for unlimited tracking → <{upgrade_url}|Get access>"
        )

    try:
        client = AsyncWebClient(token=bot_token)
        await client.chat_postMessage(channel=admin_slack_id, text=text)
        print(f"[plan-limit] DM'd admin {admin_slack_id} about {limit_type}")
    except Exception as exc:
        print(f"[plan-limit] Failed to DM admin: {exc}")


async def _replace_ephemeral(response_url: str, text: str, blocks: list | None = None) -> None:
    """
    POST to Slack's response_url to replace the original ephemeral message.
    Pass `blocks` to use Block Kit (e.g. for buttons with URL fields).
    Without blocks, `text` is rendered as mrkdwn — but avoid putting URLs
    with query params in mrkdwn <URL|text> links: Slack encodes & → &amp;
    which breaks the URL when clicked. Use a Block Kit button with `url`
    instead (the url field is never mrkdwn-escaped by Slack).
    """
    try:
        async with aiohttp.ClientSession() as session:
            payload: dict = {
                "replace_original": True,
                "response_type": "ephemeral",
                "text": text,
            }
            if blocks is not None:
                payload["blocks"] = blocks
            else:
                payload["blocks"] = []  # clear original Block Kit blocks + buttons
            await session.post(response_url, json=payload)
    except Exception as exc:  # noqa: BLE001
        print(f"[interact] _replace_ephemeral failed: {exc}")
