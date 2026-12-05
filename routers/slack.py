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
import aiohttp
from fastapi import APIRouter, Request, Response, HTTPException, BackgroundTasks
from slack_sdk.web.async_client import AsyncWebClient

# ── In-process TTL caches ──────────────────────────────────────────────────────
# These eliminate redundant Supabase + Slack API round-trips for data that
# barely changes (org config, user display names, timezones, channel names).
# Each entry: (timestamp_stored, value).  TTL = 5 minutes.
_CACHE_TTL = 60   # seconds (kept short so plan/seat changes apply within 1 minute)

_org_cache:      dict[str, tuple[float, dict]]  = {}   # team_id   → org row
_name_cache:     dict[str, tuple[float, str]]   = {}   # user_id   → display_name
_tz_cache:       dict[str, tuple[float, str]]   = {}   # user_id   → tz string
_channel_cache:  dict[str, tuple[float, str]]   = {}   # channel_id → channel_name

_AGENT_SUGGESTED_PROMPTS = [
    {
        "title": "Track my commitments",
        "message": "Show me the commitments you are tracking for me right now.",
    },
    {
        "title": "How this works",
        "message": "Explain how Commitment Crawler detects commitments and reminds me.",
    },
    {
        "title": "Connect calendar",
        "message": "Help me connect my calendar so you can block time automatically.",
    },
]

# ── Slash command rate limiter ─────────────────────────────────────────────────
# In-memory, per user_id. Resets on dyno restart — good enough for abuse
# prevention without needing Redis.  Limits:
#   General:  10 commands per 60 seconds per user
#   Delete:    2 per 300 seconds per user (prevents accidental rapid deletions)
_CMD_WINDOW   = 60    # seconds
_CMD_LIMIT    = 10    # max commands per window
_DEL_WINDOW   = 300   # seconds
_DEL_LIMIT    = 2     # max delete commands per window

_cmd_timestamps: dict[str, list[float]] = {}   # user_id → list of call times
_del_timestamps: dict[str, list[float]] = {}   # user_id → list of delete times


def _check_rate_limit(user_id: str, is_delete: bool = False) -> bool:
    """Return True if the command is allowed, False if rate-limited."""
    now = time.monotonic()

    # General limit
    history = _cmd_timestamps.get(user_id, [])
    history = [t for t in history if now - t < _CMD_WINDOW]
    if len(history) >= _CMD_LIMIT:
        return False
    history.append(now)
    _cmd_timestamps[user_id] = history

    # Extra tight limit for destructive delete command
    if is_delete:
        del_history = _del_timestamps.get(user_id, [])
        del_history = [t for t in del_history if now - t < _DEL_WINDOW]
        if len(del_history) >= _DEL_LIMIT:
            return False
        del_history.append(now)
        _del_timestamps[user_id] = del_history

    return True


def _cache_get(store: dict, key: str):
    entry = store.get(key)
    if entry and (time.monotonic() - entry[0]) < _CACHE_TTL:
        return entry[1]
    return None


def _cache_set(store: dict, key: str, value) -> None:
    store[key] = (time.monotonic(), value)

from config import settings
from security import make_calendar_token
from services.extractor import extract_commitment, should_skip, CONFIDENCE_THRESHOLD
from services.notifier import send_confirmation_dm
from db.client import (
    get_org_by_team_id,
    get_user,
    upsert_user,
    update_last_reminded,
    update_commitment_status,
    get_commitment,
    get_commitment_by_message_ts,
    get_weekly_stats,
    get_open_commitments_for_user,
    insert_commitment,
    delete_user_commitments,
    get_org_user_count,
    get_org_monthly_commitment_count,
    get_plan_notified_at,
    set_plan_notified_now,
    get_effective_plan,
    PLAN_CONFIG,
    count_calendar_blocks_this_month,
    get_google_tokens,
    delete_google_tokens,
    delete_user_record,
)
from schemas.commitment import CommitmentRecord

router = APIRouter(tags=["slack"])


# ── Signature verification ─────────────────────────────────────────────────────

def _verify_slack_signature(body: bytes, timestamp: str, signature: str) -> bool:
    # Never accept a signature made with an empty secret (anyone could forge it).
    if not settings.slack_signing_secret or not timestamp or not signature:
        return False
    try:
        if abs(time.time() - int(timestamp)) > 300:
            return False
    except ValueError:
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
        from security import get_client_ip
        client_ip = get_client_ip(request)
        endpoint = request.url.path
        print(f"[security] INVALID_SLACK_SIGNATURE ip={client_ip} endpoint={endpoint} ts={timestamp!r} sig_present={bool(signature)}")
        logfire.warn("Invalid Slack signature", ip=client_ip, endpoint=endpoint)
        raise HTTPException(status_code=403, detail="Invalid Slack signature")


# ── Conversation context (for short affirmative replies) ──────────────────────

async def _fetch_channel_context(channel_id: str, before_ts: str, bot_token: str, limit: int = 5) -> str:
    """
    Fetch the last N human messages before this one, with sender display names.
    The sender attribution ("Alice: ...") lets the LLM identify who is "me" in
    requests like 'send me the report' without guessing.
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
        raw_msgs = [
            msg for msg in reversed(resp.get("messages", []))
            if (msg.get("text") or "").strip()
            and not msg.get("bot_id")
            and not msg.get("subtype")
        ]
        if not raw_msgs:
            return ""
        # Resolve sender names in parallel, then resolve @mentions in each text
        user_ids = [msg.get("user", "") for msg in raw_msgs]
        names = await asyncio.gather(*[_resolve_display_name(uid, bot_token) for uid in user_ids])
        texts = await asyncio.gather(*[_resolve_mentions(msg.get("text", ""), bot_token) for msg in raw_msgs])
        lines = [f"- {name}: {text}" for name, text in zip(names, texts)]
        return "\n".join(lines)
    except Exception as exc:
        print(f"[pipeline] context fetch failed: {exc}")
        return ""


# ── Display name resolution ────────────────────────────────────────────────────

async def _resolve_display_name(user_id: str, bot_token: str) -> str:
    """Return display name, using cache to avoid repeat users.info calls."""
    cached = _cache_get(_name_cache, user_id)
    if cached is not None:
        return cached
    try:
        client = AsyncWebClient(token=bot_token)
        resp = await client.users_info(user=user_id)
        profile = resp["user"]["profile"]
        name = profile.get("display_name") or profile.get("real_name") or user_id
        tz = resp["user"].get("tz", "UTC") or "UTC"
        _cache_set(_name_cache, user_id, name)
        _cache_set(_tz_cache, user_id, tz)   # store tz while we have it
        return name
    except Exception:  # noqa: BLE001
        return user_id


async def _resolve_user_tz(user_id: str, bot_token: str) -> str:
    """Return user timezone, using cache to avoid repeat users.info calls."""
    cached = _cache_get(_tz_cache, user_id)
    if cached is not None:
        return cached
    try:
        client = AsyncWebClient(token=bot_token)
        resp = await client.users_info(user=user_id)
        profile = resp["user"]["profile"]
        name = profile.get("display_name") or profile.get("real_name") or user_id
        tz = resp["user"].get("tz", "UTC") or "UTC"
        _cache_set(_name_cache, user_id, name)
        _cache_set(_tz_cache, user_id, tz)
        return tz
    except Exception:  # noqa: BLE001
        return "UTC"


async def _resolve_mentions(text: str, bot_token: str) -> str:
    """Replace all <@UXXXXXXXX> Slack mentions with real display names."""
    import re
    mention_ids = re.findall(r"<@(U[A-Z0-9]+)>", text)
    if not mention_ids:
        return text
    unique_ids = list(dict.fromkeys(mention_ids))
    names = await asyncio.gather(*[_resolve_display_name(uid, bot_token) for uid in unique_ids])
    id_to_name = dict(zip(unique_ids, names))
    for uid, name in id_to_name.items():
        text = text.replace(f"<@{uid}>", f"@{name}")
    return text


async def _resolve_mentions_with_map(text: str, bot_token: str) -> tuple[str, dict[str, str]]:
    """
    Replace all <@UXXXXXXXX> Slack mentions with display names AND return
    a mapping of {display_name: user_id} for assignee redirection.
    """
    import re
    mention_ids = re.findall(r"<@(U[A-Z0-9]+)>", text)
    if not mention_ids:
        return text, {}
    unique_ids = list(dict.fromkeys(mention_ids))
    names = await asyncio.gather(*[_resolve_display_name(uid, bot_token) for uid in unique_ids])
    id_to_name = dict(zip(unique_ids, names))
    name_to_id = {name: uid for uid, name in id_to_name.items()}
    for uid, name in id_to_name.items():
        text = text.replace(f"<@{uid}>", f"@{name}")
    return text, name_to_id


async def _fetch_thread_context(channel_id: str, thread_ts: str, current_ts: str, bot_token: str, limit: int = 5) -> str:
    """Fetch prior messages within a thread for LLM context, with sender attribution."""
    if not channel_id or not bot_token or not thread_ts:
        return ""
    try:
        client = AsyncWebClient(token=bot_token)
        resp = await client.conversations_replies(
            channel=channel_id,
            ts=thread_ts,
            limit=limit + 2,
        )
        raw_msgs = [
            msg for msg in resp.get("messages", [])
            if msg.get("ts") != current_ts
            and (msg.get("text") or "").strip()
            and not msg.get("bot_id")
        ][-limit:]
        if not raw_msgs:
            return ""
        user_ids = [msg.get("user", "") for msg in raw_msgs]
        names = await asyncio.gather(*[_resolve_display_name(uid, bot_token) for uid in user_ids])
        texts = await asyncio.gather(*[_resolve_mentions(msg.get("text", ""), bot_token) for msg in raw_msgs])
        return "\n".join(f"- {name}: {text}" for name, text in zip(names, texts))
    except Exception as exc:
        print(f"[pipeline] thread context fetch failed: {exc}")
        return ""


# ── Channel name resolution ────────────────────────────────────────────────────

async def _resolve_channel_name(channel_id: str, bot_token: str) -> str:
    # DMs (D...) and MPIMs (G... group DMs) — bot isn't a member so
    # conversations_info would timeout. Return a sensible default instead.
    if channel_id.startswith("D"):
        return "direct-message"
    if not channel_id.startswith("C"):
        return channel_id   # private channels or unknown — skip lookup

    cached = _cache_get(_channel_cache, channel_id)
    if cached is not None:
        return cached
    try:
        client = AsyncWebClient(token=bot_token)
        resp = await client.conversations_info(channel=channel_id)
        name = resp["channel"].get("name", channel_id)
        _cache_set(_channel_cache, channel_id, name)
        return name
    except Exception:  # noqa: BLE001
        return channel_id


async def _handle_app_home_opened(team_id: str, user_id: str) -> None:
    """Publish the App Home tab when a user clicks the app in Slack's sidebar."""
    org = _cache_get(_org_cache, team_id)
    if org is None:
        org = await get_org_by_team_id(team_id)
        if org:
            _cache_set(_org_cache, team_id, org)
    if not org:
        return
    bot_token = org.get("bot_token", "") or settings.slack_bot_token
    if not bot_token:
        return

    org_id = org["id"]
    user_rec = await get_user(user_id, org_id)
    calendar_connected = bool(user_rec and user_rec.get("calendar_connected"))
    commitments = await get_open_commitments_for_user(user_id, org_id)

    from services.onboarder import publish_app_home
    await publish_app_home(
        user_id=user_id,
        team_id=team_id,
        bot_token=bot_token,
        calendar_connected=calendar_connected,
        open_commitment_count=len(commitments),
    )


async def _maybe_send_channel_intro(team_id: str, joining_user: str, channel_id: str) -> None:
    """
    When a member_joined_channel event fires, check whether it's the bot itself
    joining (i.e. someone just typed /invite @CommitmentCrawler).  If so, post
    the channel intro message so the whole team knows what triggers detection.
    """
    org = _cache_get(_org_cache, team_id)
    if org is None:
        org = await get_org_by_team_id(team_id)
        if org:
            _cache_set(_org_cache, team_id, org)
    if not org:
        return
    bot_token = org.get("bot_token", "") or settings.slack_bot_token
    if not bot_token:
        return

    try:
        client = AsyncWebClient(token=bot_token)
        auth = await client.auth_test()
        if auth.get("user_id") != joining_user:
            return  # A human joined, not the bot — do nothing
    except Exception as exc:
        print(f"[channel-intro] auth.test failed: {exc}")
        return

    from services.onboarder import send_channel_intro
    await send_channel_intro(channel_id=channel_id, bot_token=bot_token)


async def _set_agent_suggested_prompts(team_id: str, channel_id: str) -> None:
    """
    Seed suggested prompts in Slack's agent_view Messages tab.
    This is a safe no-op for workspaces that have not migrated yet.
    """
    if not team_id or not channel_id:
        return

    org = _cache_get(_org_cache, team_id)
    if org is None:
        org = await get_org_by_team_id(team_id)
        if org:
            _cache_set(_org_cache, team_id, org)
    if not org:
        return

    try:
        client = AsyncWebClient(token=org["bot_token"])
        await client.api_call(
            "assistant.threads.setSuggestedPrompts",
            json={
                "channel_id": channel_id,
                "title": "Try Commitment Crawler",
                "prompts": _AGENT_SUGGESTED_PROMPTS,
            },
        )
    except Exception as exc:  # noqa: BLE001
        print(f"[agent-view] suggested prompts skipped: {exc}")


# ── Core message pipeline ──────────────────────────────────────────────────────

async def _process_slack_message(
    team_id: str,
    user_id: str,
    channel_id: str,
    message_ts: str,
    text: str,
    thread_ts: str = "",
    force: bool = False,
) -> None:
    """
    Full async pipeline — runs in background after 200 OK is returned to Slack.
    force=True bypasses the dedup check (used by manual shortcuts).
    """
    print(f"[pipeline] START team={team_id} user={user_id} thread={thread_ts!r} force={force} text={text[:60]!r}")
    try:
        await _run_pipeline(team_id, user_id, channel_id, message_ts, text, thread_ts=thread_ts, force=force)
    except Exception as exc:
        import traceback
        print(f"[pipeline] UNCAUGHT ERROR: {exc}")
        traceback.print_exc()


async def _run_pipeline(
    team_id: str,
    user_id: str,
    channel_id: str,
    message_ts: str,
    text: str,
    thread_ts: str = "",
    force: bool = False,
) -> None:
    with logfire.span("process_slack_message", team=team_id, user=user_id):

        # ① Org lookup (cached 5 min — same org row on every message)
        print(f"[pipeline] looking up org for team_id={team_id}")
        org = _cache_get(_org_cache, team_id)
        if org is None:
            org = await get_org_by_team_id(team_id)
            if org:
                _cache_set(_org_cache, team_id, org)
        if not org:
            print(f"[pipeline] ORG NOT FOUND for team_id={team_id}")
            logfire.warn("Message from unregistered org", team_id=team_id)
            return

        bot_token = org["bot_token"]
        org_id = org["id"]
        # Per-org override wins; otherwise use the single source of truth in
        # services/extractor.py. `or` (not `.get` default) so a NULL column
        # falls through to the constant instead of becoming None.
        threshold = org.get("confidence_threshold") or CONFIDENCE_THRESHOLD
        print(f"[pipeline] org found org_id={org_id} threshold={threshold} force={force}")

        # ── Dedup: skip if we've already processed this exact message ─────────
        # Slack fires message_changed events for link unfurls, reactions, etc.
        # Without this check, each one re-inserts a new row and re-sends the card.
        # force=True bypasses this — used when user manually triggers via shortcut.
        if not force:
            existing_by_ts = await get_commitment_by_message_ts(message_ts, org_id)
            if existing_by_ts:
                print(f"[pipeline] DEDUP — message_ts={message_ts} already processed, skipping")
                return
        # ─────────────────────────────────────────────────────────────────────

        # ── Plan enforcement ──────────────────────────────────────────────────
        # get_effective_plan checks plan_status AND plan_expires_at so a
        # cancelled or lapsed subscription is automatically treated as sandbox.
        plan_key = get_effective_plan(org)
        plan_cfg = PLAN_CONFIG.get(plan_key, PLAN_CONFIG["sandbox"])
        print(f"[pipeline] plan={plan_key}")

        user = await get_user(user_id, org_id)
        is_new_user = user is None
        print(f"[pipeline] user lookup done is_new={is_new_user}")

        # User-limit check: only block NEW users when org is at capacity.
        # paid_seats (from LS quantity) is the real limit — it reflects exactly
        # how many seats the admin purchased. Falls back to plan_cfg["user_limit"]
        # (the plan maximum) if the org was activated before per-seat billing.
        paid_seats    = org.get("paid_seats")
        plan_max      = plan_cfg["user_limit"]
        effective_cap = paid_seats if paid_seats else plan_max
        if is_new_user and effective_cap is not None:
            user_count = await get_org_user_count(org_id)
            if user_count >= effective_cap:
                print(f"[pipeline] SEAT LIMIT user_count={user_count} paid_seats={paid_seats} plan_max={plan_max}")
                await _notify_plan_limit(org, bot_token, "user_limit", plan_cfg)
                return

        # Monthly commitment-limit check
        if plan_cfg["monthly_commitment_limit"] is not None:
            monthly = await get_org_monthly_commitment_count(org_id)
            if monthly >= plan_cfg["monthly_commitment_limit"]:
                print(f"[pipeline] PLAN LIMIT monthly={monthly} limit={plan_cfg['monthly_commitment_limit']}")
                await _notify_commitment_limit_user(
                    user_id=user_id, channel_id=channel_id,
                    bot_token=bot_token, plan_cfg=plan_cfg,
                )
                return
        # ─────────────────────────────────────────────────────────────────────

        # ② Resolve real name, channel name, and user timezone in parallel.
        print(f"[pipeline] resolving name/channel/tz for user={user_id} channel={channel_id}")
        display_name, channel_name, user_tz = await asyncio.gather(
            _resolve_display_name(user_id, bot_token),
            _resolve_channel_name(channel_id, bot_token),
            _resolve_user_tz(user_id, bot_token),
        )
        print(f"[pipeline] resolved name={display_name!r} tz={user_tz}")

        # ③ Create user record if first time
        if is_new_user:
            await upsert_user(slack_user_id=user_id, org_id=org_id, display_name=display_name)
            user = await get_user(user_id, org_id)

            # Re-check seat count AFTER upsert to close the race condition window:
            # two concurrent requests could both pass the pre-check then both insert.
            if effective_cap is not None:
                recheck = await get_org_user_count(org_id)
                if recheck > effective_cap:
                    print(f"[pipeline] RACE-CONDITION seat overflow recheck={recheck} cap={effective_cap} — blocking")
                    await _notify_plan_limit(org, bot_token, "user_limit", plan_cfg)
                    return

        # ③b Admin-blocked user check.
        # If an admin has blocked this user from being tracked, skip silently.
        if user and user.get("is_blocked_by_admin"):
            print(f"[pipeline] BLOCKED — user={user_id} is blocked by admin in org={org_id}")
            logfire.info("Skipped: user blocked by admin", user=user_id, org=org_id)
            return

        # ④ Skip only provably empty/emoji-only messages — everything with words → LLM.
        #    Human language is too varied to pre-filter with regex without missing things.
        print(f"[pipeline] extracting commitment from: {text[:60]!r}")
        if should_skip(text):
            print(f"[pipeline] skip: no letter characters")
            return

        # ⑤ Fetch conversation context for short messages.
        #    Thread replies use thread history; channel messages use channel history.
        context = ""
        words = text.split()
        if len(words) <= 15:
            if thread_ts:
                context = await _fetch_thread_context(channel_id, thread_ts, message_ts, bot_token)
            if not context:
                context = await _fetch_channel_context(channel_id, message_ts, bot_token)
            if context:
                print(f"[pipeline] fetched context ({len(words)} words, thread={bool(thread_ts)}): {context[:80]!r}")

        # Resolve <@UXXXXXXXX> mentions to real names AND build name→id map
        text_for_llm, mention_name_to_id = await _resolve_mentions_with_map(text, bot_token)

        extraction = await extract_commitment(
            text_for_llm,
            sender_name=display_name,
            conversation_context=context,
            user_tz=user_tz,
            is_thread_reply=bool(thread_ts),
        )
        print(f"[pipeline] extraction result: is_commitment={extraction.is_commitment} confidence={extraction.confidence_score:.2f} task_owner={extraction.task_owner}")

        if not extraction.is_commitment or extraction.confidence_score < threshold or not extraction.task_summary.strip():
            logfire.info(
                "No commitment",
                user=user_id,
                confidence=extraction.confidence_score,
            )
            return

        # ⑥ Task ownership routing
        #
        # task_owner == "assignee" means the sender assigned a task to a @mentioned
        # person (e.g. "@Zenitsu send me the report by Saturday EOD").
        # We redirect the notification to the assignee so they see the card and can
        # block their own calendar — not the requester.
        #
        # Pure questions with NO deadline (e.g. "Hey @Zenitsu, when can you send
        # the report?") are skipped — there's nothing concrete to track yet.
        #
        # Meetings always go to the sender (they are the organiser).
        notify_user_id = user_id

        if extraction.task_owner == "assignee" and not extraction.is_meeting:
            if not extraction.deadline and extraction.urgency_classification.value == "low":
                # Pure open-ended question — no deadline, no urgency. Skip and wait
                # for the assignee to reply with an affirmative.
                print(f"[pipeline] task_owner=assignee, no deadline/urgency — skipping, waiting for reply")
                logfire.info("Skipped: open-ended question, no deadline", user=user_id)
                return

            # Has a deadline or urgency — redirect notification to the assignee.
            # Try to match by the name the LLM extracted; if that fails, fall back
            # to the first @mentioned user in the message (there's always one).
            clean_name = (extraction.recipient_identity or "").lstrip("@").strip().lower()
            assignee_id = (
                mention_name_to_id.get(clean_name) or
                mention_name_to_id.get(f"@{clean_name}") or
                # case-insensitive search across the map
                next((v for k, v in mention_name_to_id.items() if k.lower() == clean_name), None) or
                # last resort: first mentioned user (message has at least one @mention)
                next(iter(mention_name_to_id.values()), None)
            )
            if assignee_id:
                notify_user_id = assignee_id
                print(f"[pipeline] task_owner=assignee → redirecting card to {clean_name!r} ({assignee_id})")
                if not await get_user(assignee_id, org_id):
                    assignee_name = await _resolve_display_name(assignee_id, bot_token)
                    await upsert_user(slack_user_id=assignee_id, org_id=org_id, display_name=assignee_name)
            else:
                print(f"[pipeline] task_owner=assignee but no @mentions found in message — sending to requester")

        # ⑦ Insert commitment + send confirmation DM
        record = CommitmentRecord(
            **extraction.model_dump(),
            user_id=notify_user_id,
            channel_id=channel_id,
            message_ts=message_ts,
            org_id=org_id,
            # Store the full LLM input so dismissed records can be replayed
            # as eval cases. See evals/LOOP.md step 7.
            original_message_text=text_for_llm,
            llm_context_used=context,
        )
        print(f"[pipeline] inserting commitment to DB...")
        record_id = await insert_commitment(record)
        print(f"[pipeline] insert result: record_id={record_id}")
        if record_id:
            # Skip DM if the commitment was already acted on (confirmed OR dismissed)
            existing = await get_commitment(record_id)
            if existing and (
                getattr(existing, "confirmed", False)
                or getattr(existing, "dismissed", False)
                or (not getattr(existing, "confirmed", False) and getattr(existing, "completed", False))
            ):
                print(f"[pipeline] commitment already acted on (confirmed/dismissed) — skipping DM")
                logfire.info("Skipped DM: commitment already acted on", record_id=record_id)
                return
            print(f"[pipeline] sending ephemeral notification to user={notify_user_id} in channel={channel_id} thread={thread_ts!r}")
            client = AsyncWebClient(token=bot_token)
            dm_result = await send_confirmation_dm(
                notify_user_id, extraction, record_id,
                channel_id=channel_id,
                slack_client=client,
                calendar_available=plan_cfg["calendar_blocking"],
                thread_ts=thread_ts,
                user_tz=user_tz,
                is_new_user=(is_new_user or notify_user_id != user_id),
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

    event_type = event.get("type", "")

    if event_type == "app_home_opened":
        tab = event.get("tab", "")
        if tab == "home":
            uid = event.get("user", "")
            if team_id and uid:
                background_tasks.add_task(_handle_app_home_opened, team_id, uid)
        elif tab == "messages":
            channel_id = event.get("channel", "")
            if team_id and channel_id:
                background_tasks.add_task(_set_agent_suggested_prompts, team_id, channel_id)
        return Response(status_code=200)

    if event_type == "member_joined_channel":
        joining_user = event.get("user", "")
        channel_id   = event.get("channel", "")
        if team_id and joining_user and channel_id:
            background_tasks.add_task(_maybe_send_channel_intro, team_id, joining_user, channel_id)
        return Response(status_code=200)

    if event.get("type") == "message" and not event.get("bot_id"):
        subtype = event.get("subtype")

        if not subtype:
            # Fresh new message — run full pipeline
            user_id    = event.get("user", "")
            channel_id = event.get("channel", "")
            message_ts = event.get("ts", "")
            text       = event.get("text", "")
            # thread_ts is set only for replies inside a thread
            thread_ts  = event.get("thread_ts", "")
            # Skip the thread root message itself (thread_ts == ts means it's the parent)
            if thread_ts == message_ts:
                thread_ts = ""
            if user_id and text.strip() and team_id:
                background_tasks.add_task(
                    _process_slack_message,
                    team_id=team_id, user_id=user_id,
                    channel_id=channel_id, message_ts=message_ts,
                    text=text[:3000],
                    thread_ts=thread_ts,
                )

        elif subtype == "message_changed":
            # User edited a message — re-run pipeline on the updated text.
            #
            # WHY force=True: the dedup check uses message_ts as a unique key.
            # If the original message was already stored as a commitment, a
            # normal pipeline run would hit the dedup guard and silently skip
            # the edit — the old commitment persists even if the user removed
            # the commitment language. force=True bypasses the app-level dedup
            # so edited messages are always re-evaluated.
            #
            # Duplicate-row safety: insert_commitment returns None on a DB-level
            # unique constraint conflict, so a genuine duplicate message_ts can
            # never produce two rows regardless of force=True.
            msg = event.get("message", {})
            user_id    = msg.get("user", "")
            channel_id = event.get("channel", "")
            message_ts = msg.get("ts", "")
            text       = msg.get("text", "")
            thread_ts  = msg.get("thread_ts", "")
            if thread_ts == message_ts:
                thread_ts = ""
            if user_id and text.strip() and team_id:
                print(f"[events] message_changed ts={message_ts} thread={thread_ts!r} — re-running pipeline (force=True)")
                background_tasks.add_task(
                    _process_slack_message,
                    team_id=team_id, user_id=user_id,
                    channel_id=channel_id, message_ts=message_ts,
                    text=text[:3000],
                    thread_ts=thread_ts,
                    force=True,
                )

    return Response(status_code=200)


# ── Interactivity endpoint ─────────────────────────────────────────────────────

@router.post("/interact")
async def slack_interact(request: Request):
    body = await request.body()
    _require_valid_signature(request, body)

    form    = await request.form()
    payload = json.loads(form.get("payload", "{}"))
    print(f"[interact] type={payload.get('type')} callback={payload.get('callback_id')} actions={len(payload.get('actions', []))}")

    # ── Message shortcut: "Track Commitment" ─────────────────────────────────
    # Fires when user right-clicks any message → "Track Commitment"
    # Works in DMs, group DMs, channels — anywhere in Slack.
    if payload.get("type") == "message_action":
        callback_id = payload.get("callback_id", "")
        print(f"[shortcut] type=message_action callback_id={callback_id}")
        if callback_id == "track_commitment":
            msg_user_id   = payload.get("user", {}).get("id", "")
            team_id_ma    = payload.get("team", {}).get("id", "")
            channel_id_ma = payload.get("channel", {}).get("id", "")
            message       = payload.get("message", {})
            text          = message.get("text", "") or payload.get("message_ts", "")
            message_ts    = message.get("ts", "") or payload.get("message_ts", "")
            original_user = message.get("user", "") or msg_user_id
            print(f"[shortcut] team={team_id_ma} user={original_user} channel={channel_id_ma} text={text[:60]!r}")
            if text.strip() and team_id_ma:
                asyncio.create_task(
                    _process_slack_message(
                        team_id=team_id_ma,
                        user_id=original_user,
                        channel_id=channel_id_ma,
                        message_ts=message_ts,
                        text=text[:3000],
                        thread_ts="",
                        force=True,   # bypass dedup — user explicitly triggered this
                    )
                )
            else:
                print(f"[shortcut] SKIPPED — text empty or team missing")
        return Response(status_code=200)

    actions = payload.get("actions", [])
    if not actions:
        return Response(status_code=200)

    action     = actions[0]
    action_id  = action.get("action_id")
    record_id  = action.get("value")
    user_id    = payload.get("user", {}).get("id", "")
    team_id    = payload.get("team", {}).get("id", "")
    channel_id = payload.get("channel", {}).get("id", "")

    print(f"[interact] action={action_id} record={record_id} user={user_id}")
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
    # Resolve org_id from team_id once — used for ownership checks on all actions
    _org = await get_org_by_team_id(team_id)
    _org_id = str(_org["id"]) if _org else None

    if action_id == "confirm_commitment":
        asyncio.create_task(_handle_confirm(
            record_id=record_id, user_id=user_id, team_id=team_id,
            channel_id=channel_id, response_url=response_url,
        ))
        return Response(status_code=200)

    # All other actions: fire DB task then replace the ephemeral via response_url.
    # Using response_url is more reliable than returning a JSON body, especially
    # for ephemeral messages on mobile where direct-response replacement can fail.
    ack_text = ACTION_MAP[action_id]

    if action_id == "confirm_commitment_free":
        asyncio.create_task(_handle_confirm(record_id=record_id, user_id=user_id, team_id=team_id, channel_id=channel_id))
    elif action_id == "dismiss_commitment":
        asyncio.create_task(update_commitment_status(record_id=record_id, confirmed=False, completed=False, dismissed=True, org_id=_org_id, user_id=user_id))
    elif action_id == "mark_completed":
        asyncio.create_task(update_commitment_status(record_id=record_id, confirmed=True, completed=True, dismissed=False, org_id=_org_id, user_id=user_id))
    elif action_id == "delay_commitment":
        asyncio.create_task(_handle_delay(record_id=record_id, user_id=user_id, team_id=team_id))

    if response_url:
        asyncio.create_task(_replace_ephemeral(response_url, ack_text))
        return Response(status_code=200)

    return {
        "response_type": "ephemeral",
        "replace_original": True,
        "text": ack_text,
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

    # Rate limit before any DB work
    is_delete_cmd = text in ("delete", "delete confirm")
    if not _check_rate_limit(user_id, is_delete=is_delete_cmd):
        print(f"[commands] RATE_LIMITED user={user_id} cmd={text!r}")
        return {
            "response_type": "ephemeral",
            "text": "⏳ You're sending commands too quickly. Please wait a moment and try again.",
        }

    org = await get_org_by_team_id(team_id)
    if not org:
        return {"text": "❌ Your workspace isn't registered with Commitment Crawler yet."}

    org_id = org["id"]
    admin_slack_id = org.get("admin_slack_user_id", "")

    # ── /cc block @user / /cc unblock @user — admin only ─────────────────────
    # Parses both "/cc block @name" and "/cc block <@U123|name>" (Slack mention).
    import re as _re
    _block_match   = _re.match(r"^(block|unblock)\s+(.+)$", text.strip(), _re.I)
    if _block_match:
        action     = _block_match.group(1).lower()       # "block" or "unblock"
        target_raw = _block_match.group(2).strip()       # "@name" or "<@U123|name>"

        # Admin-only guard
        if user_id != admin_slack_id:
            return {
                "response_type": "ephemeral",
                "text": "⛔ Only the workspace admin who installed Commitment Crawler can block or unblock users.",
            }

        # Extract Slack user ID from mention format <@U123456|name> or bare @name
        uid_match = _re.search(r"<@([A-Z0-9]+)(?:\|[^>]*)?>", target_raw)
        if uid_match:
            target_uid = uid_match.group(1)
        else:
            return {
                "response_type": "ephemeral",
                "text": "❌ Please mention the user directly, e.g. `/cc block @John`.",
            }

        from db.client import set_user_blocked
        target_user = await get_user(target_uid, org_id)
        if not target_user:
            return {
                "response_type": "ephemeral",
                "text": f"❌ <@{target_uid}> hasn't been tracked yet — nothing to block.",
            }

        blocked = action == "block"
        ok = await set_user_blocked(target_uid, org_id, blocked)
        if not ok:
            return {"response_type": "ephemeral", "text": "❌ Failed to update — try again."}

        verb = "blocked" if blocked else "unblocked"
        emoji = "🚫" if blocked else "✅"
        return {
            "response_type": "ephemeral",
            "text": (
                f"{emoji} <@{target_uid}> has been *{verb}*. "
                + ("Their messages will no longer be tracked." if blocked
                   else "Their messages will be tracked again.")
            ),
        }
    # ─────────────────────────────────────────────────────────────────────────

    if text == "":
        return {
            "response_type": "ephemeral",
            "text": "Commitment Crawler — pick a command:",
            "blocks": [
                {
                    "type": "section",
                    "text": {"type": "mrkdwn", "text": "*Commitment Crawler* — what do you need?"},
                },
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": (
                            "📋 `/cc status` — open commitments + calendar usage\n"
                            "📊 `/cc week` — your integrity score this week\n"
                            "📅 `/cc connect` — connect Google Calendar\n"
                            "⬆️ `/cc upgrade` — plan options and pricing\n"
                            "🚫 `/cc block @user` — stop tracking a user _(admin only)_\n"
                            "✅ `/cc unblock @user` — re-enable tracking _(admin only)_\n"
                            "❓ `/cc help` — all features explained"
                        ),
                    },
                },
            ],
        }

    if text in ("status", "open"):
        _FREE_CALENDAR_BLOCKS = 10
        plan_key = get_effective_plan(org)
        plan_cfg = PLAN_CONFIG.get(plan_key, PLAN_CONFIG["sandbox"])

        commitments = await get_open_commitments_for_user(user_id, org_id)

        if not commitments:
            lines_text = "✅ You have no open commitments right now. Clean slate!"
        else:
            lines = "\n".join(
                f"• *{c.task_summary}* — {c.urgency_classification.value} urgency"
                + (f", due {c.deadline.strftime('%b %d')}" if c.deadline else "")
                for c in commitments[:10]
            )
            lines_text = f"📋 *Your open commitments ({len(commitments)}):*\n{lines}"

        # Show seat usage so admin knows when they're close to their limit
        if plan_cfg["user_limit"] is not None or org.get("paid_seats"):
            active_users = await get_org_user_count(org_id)
            paid_seats   = org.get("paid_seats")
            seat_cap     = paid_seats if paid_seats else plan_cfg["user_limit"]
            if seat_cap:
                remaining = seat_cap - active_users
                if remaining <= 2:
                    seats_url = f"{settings.app_base_url}/app#billing" if (paid_seats and org.get("subscription_id")) else f"{settings.app_base_url}/app"
                    lines_text += f"\n\n⚠️ *Seats:* {active_users}/{seat_cap} used — <{seats_url}|add more seats>"
                else:
                    lines_text += f"\n\n👥 *Seats:* {active_users}/{seat_cap} active"

        if not plan_cfg["calendar_blocking"]:
            blocks_used = await count_calendar_blocks_this_month(user_id, org_id)
            remaining = _FREE_CALENDAR_BLOCKS - blocks_used
            if remaining > 0:
                usage_line = f"\n\n📅 *Calendar blocks:* {blocks_used}/{_FREE_CALENDAR_BLOCKS} used this month ({remaining} remaining)"
            else:
                upgrade_url = f"{settings.app_base_url}/app"
                usage_line = f"\n\n📅 *Calendar blocks:* {_FREE_CALENDAR_BLOCKS}/{_FREE_CALENDAR_BLOCKS} used — <{upgrade_url}|upgrade to get unlimited>"
            lines_text += usage_line

        return {
            "response_type": "ephemeral",
            "text": lines_text,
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
        user_record = await get_user(user_id, org_id)
        if user_record and user_record.get("calendar_connected"):
            from db.client import get_google_tokens as _chk_tokens
            if await _chk_tokens(user_id):
                return {
                    "response_type": "ephemeral",
                    "text": "✅ Your Google Calendar is already connected! Every commitment you confirm automatically gets a calendar block.",
                }
        _cal_tok = make_calendar_token(user_id, team_id)
        calendar_link = f"{settings.app_base_url}/connect-calendar?token={_cal_tok}"
        return {
            "response_type": "ephemeral",
            "text": (
                f"📅 *Connect your Google Calendar*\n"
                f"Tap the link below to connect in 30 seconds — after that, every commitment you confirm will automatically block time on your calendar.\n\n"
                f"<{calendar_link}|Connect Google Calendar →>"
            ),
        }

    elif text == "disconnect":
        tokens = await get_google_tokens(user_id)
        if not tokens:
            return {
                "response_type": "ephemeral",
                "text": "You don't have a Google Calendar connected right now. Use `/cc connect` to connect one.",
            }

        # Best-effort revoke with Google — proceed regardless of the outcome
        import httpx
        try:
            async with httpx.AsyncClient() as http_client:
                await http_client.post(
                    "https://oauth2.googleapis.com/revoke",
                    params={"token": tokens["refresh_token"]},
                    headers={"Content-Type": "application/x-www-form-urlencoded"},
                )
        except Exception as exc:
            print(f"[disconnect] Google token revoke failed for user={user_id}: {exc}")

        await delete_google_tokens(user_id, org_id)
        return {
            "response_type": "ephemeral",
            "text": (
                "📅 *Google Calendar disconnected.*\n"
                "I've removed your stored access and revoked the connection with Google. "
                "New commitments won't get calendar blocks until you reconnect with `/cc connect`."
            ),
        }

    elif text in ("upgrade", "plans", "pricing"):
        current_plan_key = get_effective_plan(org)
        current_cfg = PLAN_CONFIG.get(current_plan_key, PLAN_CONFIG["sandbox"])
        dashboard_url = f"{settings.app_base_url}/app"

        if current_plan_key in ("workspace", "growth"):
            return {
                "response_type": "ephemeral",
                "text": (
                    f"✅ You're on the *{current_cfg['display_name']}* plan — you already have all features.\n"
                    f"Manage your account: <{dashboard_url}|Dashboard →>"
                ),
            }

        sandbox_note = (
            f"_You're on the free plan: 1 user, {current_cfg['monthly_commitment_limit']} commitments/month, no calendar blocking._\n"
            if current_plan_key == "sandbox" else ""
        )
        lines = [
            f"*Your current plan: {current_cfg['display_name']}* ({current_cfg['price_display']})",
            sandbox_note,
            "*Plans:*",
            f"• *Professional* — $9 / mo flat  ·  1 user  ·  Calendar · Follow-ups · Weekly score",
            f"• *Workspace* — $7 / user / mo  ·  2–20 users  ·  Everything + Admin dashboard  ⭐",
            f"• *Growth* — $5 / user / mo  ·  20–100 users  ·  Everything",
            "",
            f"<{dashboard_url}|View plans and upgrade →>",
        ]
        return {"response_type": "ephemeral", "text": "\n".join(lines)}

    elif text == "help":
        return {
            "response_type": "ephemeral",
            "text": (
                "*Commitment Crawler — here's what I do for you:*\n\n"
                "📋 *Detect* — I listen for commitments in your messages automatically. No commands needed.\n"
                "📅 *Block* — I block focus time on your Google Calendar the moment you confirm a commitment.\n"
                "📊 *Score* — Every week you get an integrity score showing what % of commitments you kept.\n"
                "🔔 *Follow up* — After each deadline I check in: _\"Did you get this done?\"_\n"
                "🔒 *Private* — Only you see your commitments. Nothing is shared with your team.\n\n"
                "*Commands:*\n"
                "• `/cc status` — your open commitments + calendar blocks used this month\n"
                "• `/cc week` — your weekly integrity score\n"
                "• `/cc connect` — connect your Google Calendar\n"
                "• `/cc disconnect` — disconnect your Google Calendar\n"
                "• `/cc upgrade` — plan options and pricing\n"
                "• `/cc privacy` — exactly what data we store\n"
                "• `/cc delete` — permanently delete all your data\n"
                "• `/cc help` — this message"
            ),
        }

    elif text == "privacy":
        return {
            "response_type": "ephemeral",
            "text": (
                "*Your privacy with Commitment Crawler:*\n\n"
                "• I only see messages in channels I've been explicitly invited to\n"
                "• Messages are analyzed by our AI extraction layer using OpenAI-compatible providers for reliability\n"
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

        # Best-effort revoke + remove any stored Google Calendar tokens
        tokens = await get_google_tokens(user_id)
        if tokens:
            import httpx
            try:
                async with httpx.AsyncClient() as http_client:
                    await http_client.post(
                        "https://oauth2.googleapis.com/revoke",
                        params={"token": tokens["refresh_token"]},
                        headers={"Content-Type": "application/x-www-form-urlencoded"},
                    )
            except Exception as exc:
                print(f"[delete] Google token revoke failed for user={user_id}: {exc}")
            await delete_google_tokens(user_id, org_id)

        await delete_user_record(user_id, org_id)

        return {
            "response_type": "ephemeral",
            "text": (
                f"✅ Done. {count} commitment record(s) deleted, and your stored profile "
                "and Google Calendar connection have been removed. "
                "All your data has been removed from Commitment Crawler."
            ),
        }

    return {"text": "Unknown subcommand. Try `/cc help`."}


# ── Background helpers ─────────────────────────────────────────────────────────

def _friendly_deadline(deadline) -> str:
    """Return 'today', 'tomorrow', or 'Fri 30 May' — no time unless it matters."""
    if not deadline:
        return ""
    from datetime import date
    today = datetime.now(timezone.utc).date()
    dl_date = deadline.date() if hasattr(deadline, "date") else deadline
    if dl_date == today:
        return "today"
    if dl_date == today + __import__("datetime").timedelta(days=1):
        return "tomorrow"
    return deadline.strftime(f"{deadline.day} %b")


async def _push_notify(
    response_url: str,
    channel_id: str,
    user_id: str,
    bot_token: str,
    text: str,
    button: tuple | None = None,
) -> None:
    """
    Push-notification style update. Uses response_url to update the original
    ephemeral (no new message, no email notification). Falls back to
    chat_postEphemeral in the channel if response_url is gone. Never sends DMs.
    button = (label, url, action_id, style_or_None)
    """
    blocks: list | None = None
    if button:
        label, url, action_id, style = button
        btn: dict = {
            "type": "button",
            "text": {"type": "plain_text", "text": label, "emoji": False},
            "url": url,
            "action_id": action_id,
        }
        if style:
            btn["style"] = style
        blocks = [
            {"type": "section", "text": {"type": "mrkdwn", "text": text}},
            {"type": "actions", "elements": [btn]},
        ]

    if response_url:
        await _replace_ephemeral(response_url, text, blocks)
    elif channel_id and bot_token:
        try:
            client = AsyncWebClient(token=bot_token)
            kwargs: dict = {"channel": channel_id, "user": user_id, "text": text}
            if blocks:
                kwargs["blocks"] = blocks
            await client.chat_postEphemeral(**kwargs)
        except Exception as exc:
            print(f"[notify] chat_postEphemeral failed: {exc}")


async def _handle_confirm(record_id: str, user_id: str, team_id: str, channel_id: str = "", response_url: str = "") -> None:
    print(f"[confirm] START record={record_id} user={user_id}")
    try:
        from services.calendar import schedule_commitment_block
    except Exception as _imp_exc:
        print(f"[confirm] IMPORT ERROR: {_imp_exc}")
        return

    try:
        record = await get_commitment(record_id)
        print(f"[confirm] got record confirmed={getattr(record, 'confirmed', None)} cal={getattr(record, 'calendar_event_id', None)}")

        # Ownership check — the person clicking must own this commitment
        if not record or record.user_id != user_id:
            print(f"[confirm] OWNERSHIP DENIED record.user_id={getattr(record, 'user_id', None)} vs {user_id}")
            return

        if getattr(record, "confirmed", False) and getattr(record, "calendar_event_id", None):
            if response_url:
                await _replace_ephemeral(response_url, "✅ Already logged — your calendar is up to date.")
            return

        task = record.task_summary if record else "Your commitment"
        dl   = _friendly_deadline(record.deadline if record else None)
        base = f"✅ *{task}*" + (f"  ·  due {dl}" if dl else "")

        # ── Step 1: Instant confirmation ──────────────────────────────────────
        if response_url:
            await _replace_ephemeral(response_url, base)

        # ── Step 2: Save ──────────────────────────────────────────────────────
        await update_commitment_status(record_id=record_id, confirmed=True)
        print(f"[confirm] saved confirmed=True")

        org = await get_org_by_team_id(team_id)
        if not org:
            return
        bot_token = org.get("bot_token", "") or settings.slack_bot_token
        if not bot_token:
            return

        # ── Step 3: Calendar — all feedback updates the same ephemeral ────────
        plan_key = get_effective_plan(org)
        plan_cfg = PLAN_CONFIG.get(plan_key, PLAN_CONFIG["sandbox"])
        print(f"[confirm] plan={plan_key} calendar_blocking={plan_cfg['calendar_blocking']}")

        _FREE = 10
        if not plan_cfg["calendar_blocking"]:
            blocks_used = await count_calendar_blocks_this_month(user_id, org["id"])
            print(f"[confirm] sandbox blocks_used={blocks_used}/{_FREE}")
            if blocks_used >= _FREE:
                await _push_notify(
                    response_url, channel_id, user_id, bot_token,
                    f"{base}  ·  📅 _{blocks_used}/{_FREE} free calendar blocks used this month_",
                    button=("Upgrade for unlimited →", f"{settings.app_base_url}/app", "open_upgrade", "primary"),
                )
                return

        user_rec = await get_user(user_id, org["id"])
        calendar_connected = user_rec.get("calendar_connected") if user_rec else False
        print(f"[confirm] calendar_connected={calendar_connected}")
        if calendar_connected:
            tokens = await get_google_tokens(user_id)
            print(f"[confirm] tokens={'found' if tokens else 'MISSING'}")
            if not tokens:
                calendar_connected = False

        if not calendar_connected:
            cal_tok = make_calendar_token(user_id, team_id)
            cal_link = f"{settings.app_base_url}/connect-calendar?token={cal_tok}"
            await _push_notify(
                response_url, channel_id, user_id, bot_token,
                f"{base}\n📅 _Connect Google Calendar to auto-block focus time for this commitment_",
                button=("Connect Google Calendar →", cal_link, "open_calendar_connect", "primary"),
            )
            print(f"[confirm] sent connect nudge")
            return

        if record and getattr(record, "is_meeting", False) and record.deadline:
            from zoneinfo import ZoneInfo
            user_tz_str = await _resolve_user_tz(user_id, bot_token)
            user_tz = ZoneInfo(user_tz_str)
            if record.deadline.replace(tzinfo=None) < datetime.now(user_tz).replace(tzinfo=None):
                return

        event_id = await schedule_commitment_block(record_id=record_id, user_id=user_id, bot_token=bot_token)
        print(f"[confirm] event_id={event_id}")

        if event_id:
            await _push_notify(
                response_url, channel_id, user_id, bot_token,
                f"{base}  ·  📅 blocked on calendar",
            )
        else:
            cal_tok = make_calendar_token(user_id, team_id)
            reconnect = f"{settings.app_base_url}/connect-calendar?token={cal_tok}"
            await _push_notify(
                response_url, channel_id, user_id, bot_token,
                f"{base}  ·  ⚠️ _couldn't block calendar_",
                button=("Reconnect Google Calendar →", reconnect, "open_calendar_reconnect", None),
            )

    except BaseException as exc:
        import traceback
        print(f"[confirm] UNCAUGHT ERROR ({type(exc).__name__}): {exc}")
        traceback.print_exc()
        logfire.error("_handle_confirm unhandled error", user=user_id, record=record_id, error=str(exc))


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
    bot_token = org.get("bot_token", "")
    await reschedule_to_tomorrow(record, user_id, bot_token=bot_token)


async def _notify_commitment_limit_user(
    user_id: str,
    channel_id: str,
    bot_token: str,
    plan_cfg: dict,
) -> None:
    """Send an ephemeral in-channel nudge to the user who hit the monthly commitment limit."""
    limit_val = plan_cfg["monthly_commitment_limit"]
    upgrade_url = f"{settings.app_base_url}/app"
    text = (
        f"📊 You've used all *{limit_val} commitment slots* for this month on the free plan.\n"
        f"New commitments won't be tracked until next month — or <{upgrade_url}|upgrade for unlimited tracking>."
    )
    try:
        client = AsyncWebClient(token=bot_token)
        await client.chat_postEphemeral(channel=channel_id, user=user_id, text=text)
    except Exception as exc:
        print(f"[plan-limit] ephemeral failed: {exc}")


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
    manage_seats_url = f"{settings.app_base_url}/app#billing"

    if limit_type == "user_limit":
        limit_val = plan_cfg["user_limit"]

        # Orgs already on a per-seat plan with an active subscription can add
        # seats directly (prorated) instead of going through checkout again.
        if org.get("subscription_id") and plan_cfg.get("user_min") is not None:
            text = (
                f"📊 *Your workspace has reached its purchased seat limit ({limit_val} users on {plan_name}).*\n\n"
                f"New team members are being silently skipped until you add seats.\n"
                f"Add more seats (prorated for the rest of this billing period) → <{manage_seats_url}|Manage seats>"
            )
        else:
            workspace_cfg = PLAN_CONFIG["workspace"]
            growth_cfg    = PLAN_CONFIG["growth"]
            text = (
                f"📊 *Your workspace has reached the {plan_name} plan user limit ({limit_val} users).*\n\n"
                f"New team members are being silently skipped until you upgrade or add seats.\n"
                f"Upgrade to {workspace_cfg['display_name']} ({workspace_cfg['price_display']}, up to {workspace_cfg['user_limit']} users) "
                f"or {growth_cfg['display_name']} ({growth_cfg['price_display']}, up to {growth_cfg['user_limit']} users) → <{upgrade_url}|View plans>"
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
    Pass blocks to use Block Kit (e.g. for buttons with URL fields).
    Without blocks, text is rendered as mrkdwn — avoid putting URLs with query
    params in mrkdwn <URL|text> links: Slack encodes & → &amp; which breaks the
    URL when clicked. Use a Block Kit button with `url` instead.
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
