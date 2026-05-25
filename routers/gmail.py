"""
routers/gmail.py — Gmail integration via polling.

Architecture:
  - Users connect Gmail via OAuth2 (link sent in onboarding DM)
  - The scheduler calls `poll_all_gmail_accounts()` every 15 minutes
  - We use Gmail's `history.list` API to fetch only NEW messages since last poll
  - Each new email is run through the extraction pipeline

Setup (all free):
  1. Google Cloud Console → Create project → Enable Gmail API
  2. OAuth consent screen → add scope: gmail.readonly
  3. Create OAuth credentials (Web application type)
  4. Set redirect URI: https://yourapp.com/connect-gmail/callback
  5. Add GMAIL_CLIENT_ID + GMAIL_CLIENT_SECRET to .env

User flow:
  1. User clicks "Connect Gmail" link from onboarding DM
  2. Google OAuth screen → user grants gmail.readonly
  3. We store the refresh token in gmail_tokens table
  4. Scheduler polls every 15 min for new emails from that account
"""
import asyncio
import base64
import email as email_lib
import logfire
import httpx
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import RedirectResponse, HTMLResponse
from datetime import datetime, timezone

from config import settings
from security import make_calendar_token, verify_calendar_token, make_oauth_state, verify_oauth_state
from db.client import (
    get_org_by_team_id,
    get_org_by_id,
    get_user,
    save_gmail_token,
    get_all_gmail_tokens,
    update_gmail_history_id,
    invalidate_gmail_token,
    insert_commitment,
)
from services.extractor import extract_commitment
from services.notifier import send_confirmation_dm
from schemas.commitment import CommitmentRecord

router = APIRouter(tags=["gmail"])

GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL_API_BASE   = "https://gmail.googleapis.com/gmail/v1"


# ── OAuth flow ─────────────────────────────────────────────────────────────────

@router.get("/connect-gmail", summary="Initiate Gmail OAuth")
async def connect_gmail(user: str, org: str, token: str = ""):
    """
    Redirects the user to Google's OAuth consent screen.
    Called from a signed link in the onboarding DM.
    """
    if not user or not org:
        raise HTTPException(status_code=400, detail="Missing user or org parameter")
    if not verify_calendar_token(token, user, org):
        raise HTTPException(status_code=403, detail="Invalid or expired Gmail link. Please request a new one from Slack.")

    redirect_uri = f"{settings.app_base_url}/connect-gmail/callback"
    scope = "https://www.googleapis.com/auth/gmail.readonly"
    state = make_oauth_state(user, org)  # HMAC-signed, prevents OAuth state forgery

    auth_url = (
        f"https://accounts.google.com/o/oauth2/v2/auth"
        f"?client_id={settings.gmail_client_id}"
        f"&redirect_uri={redirect_uri}"
        f"&response_type=code"
        f"&scope={scope}"
        f"&access_type=offline"
        f"&prompt=consent"
        f"&state={state}"
    )
    return RedirectResponse(url=auth_url)


@router.get("/connect-gmail/callback", summary="Gmail OAuth callback")
async def connect_gmail_callback(code: str = "", state: str = "", error: str = ""):
    """
    Google redirects here after the user grants Gmail access.
    We exchange the code for tokens and store them.
    """
    if error:
        raise HTTPException(status_code=400, detail=f"Gmail OAuth error: {error}")

    # Parse and verify the signed state to recover user_id and team_id.
    # verify_oauth_state checks HMAC signature + expiry — rejects forged callbacks.
    result = verify_oauth_state(state)
    if result is None:
        raise HTTPException(status_code=400, detail="Invalid or expired OAuth state — please try connecting again.")
    user_id, team_id = result

    redirect_uri = f"{settings.app_base_url}/connect-gmail/callback"

    # Exchange code for tokens
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.gmail_client_id,
                "client_secret": settings.gmail_client_secret,
                "redirect_uri": redirect_uri,
                "grant_type": "authorization_code",
            },
        )
    token_data = resp.json()

    if "refresh_token" not in token_data:
        logfire.error("Gmail token exchange failed", response=token_data)
        raise HTTPException(status_code=400, detail="Failed to get Gmail refresh token")

    # Look up org and user
    org = await get_org_by_team_id(team_id)
    if not org:
        raise HTTPException(status_code=404, detail="Organisation not found")

    user = await get_user(user_id, org["id"])
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    # Fetch Gmail address for display
    gmail_address = await _get_gmail_address(token_data["access_token"])
    token_data["email"] = gmail_address

    await save_gmail_token(
        user_id=user["id"],
        org_id=org["id"],
        token_data=token_data,
    )
    logfire.info("Gmail connected", user=user_id, email=gmail_address)

    return HTMLResponse(content=_gmail_success_page(gmail_address))


# ── Polling engine (called by scheduler every 15 min) ─────────────────────────

async def poll_all_gmail_accounts() -> None:
    """
    Fetches all stored Gmail tokens and checks for new emails on each.
    All accounts are polled concurrently — sequential polling with 100 accounts
    would easily exceed the 15-minute window.
    Called by the APScheduler job in services/scheduler.py.
    """
    tokens = await get_all_gmail_tokens()
    logfire.info("Gmail poll started", accounts=len(tokens))

    if not tokens:
        return

    results = await asyncio.gather(
        *[_poll_single_account(token_record) for token_record in tokens],
        return_exceptions=True,
    )
    for token_record, result in zip(tokens, results):
        if isinstance(result, Exception):
            logfire.error(
                "Gmail poll failed for account",
                token_id=token_record["id"],
                error=str(result),
            )


async def _poll_single_account(token_record: dict) -> None:
    """Poll one Gmail account for new messages since last history ID."""
    access_token = await _refresh_access_token(token_record)
    if not access_token:
        return

    headers = {"Authorization": f"Bearer {access_token}"}
    last_history_id = token_record.get("last_history_id")

    async with httpx.AsyncClient() as client:
        if last_history_id:
            # Incremental fetch — only messages since last poll
            resp = await client.get(
                f"{GMAIL_API_BASE}/users/me/history",
                headers=headers,
                params={
                    "startHistoryId": last_history_id,
                    "historyTypes": "messageAdded",
                    "labelId": "SENT",   # Only emails YOU SENT — these contain commitments
                },
                timeout=15,
            )
            data = resp.json()
            if resp.status_code != 200:
                logfire.warn("Gmail history error", status=resp.status_code)
                return

            new_history_id = data.get("historyId", last_history_id)
            message_refs = []
            for h in data.get("history", []):
                for msg in h.get("messagesAdded", []):
                    message_refs.append(msg["message"]["id"])

        else:
            # First poll — fetch the 20 most recent sent emails
            resp = await client.get(
                f"{GMAIL_API_BASE}/users/me/messages",
                headers=headers,
                params={"labelIds": "SENT", "maxResults": 20},
                timeout=15,
            )
            data = resp.json()
            new_history_id = None
            message_refs = [m["id"] for m in data.get("messages", [])]

        # Process each new message
        for msg_id in message_refs:
            await _process_gmail_message(msg_id, access_token, token_record, headers)

        # Update history ID for next poll
        if new_history_id and new_history_id != last_history_id:
            await update_gmail_history_id(token_record["id"], str(new_history_id))


async def _process_gmail_message(
    msg_id: str,
    access_token: str,
    token_record: dict,
    headers: dict,
) -> None:
    """Fetch a single Gmail message, extract text, run through pipeline."""
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{GMAIL_API_BASE}/users/me/messages/{msg_id}",
            headers=headers,
            params={"format": "full"},
            timeout=15,
        )
    msg_data = resp.json()

    # Extract plain text body
    text = _extract_email_text(msg_data)
    if not text or len(text.strip()) < 20:
        return

    sender_name = token_record.get("gmail_address", "email sender")

    extraction = await extract_commitment(text, sender_name=sender_name)
    if not extraction.is_commitment or extraction.confidence_score < 0.60:
        return

    slack_user_id = token_record.get("slack_user_id") or token_record.get("user_id", "gmail_user")
    record = CommitmentRecord(
        **extraction.model_dump(),
        user_id=slack_user_id,
        channel_id="gmail",
        message_ts=msg_id,
        source_platform="gmail",
        org_id=token_record.get("org_id"),
    )
    record_id = await insert_commitment(record)
    if record_id:
        logfire.info("Gmail commitment extracted", record_id=record_id, msg_id=msg_id)
        # Send a Slack DM to the user so they can confirm or dismiss the Gmail commitment
        org_id_str = token_record.get("org_id")
        if slack_user_id and org_id_str:
            org = await get_org_by_id(str(org_id_str))
            bot_token = org.get("bot_token", "") if org else ""
            if bot_token:
                from slack_sdk.web.async_client import AsyncWebClient
                slack_client = AsyncWebClient(token=bot_token)
                await send_confirmation_dm(
                    slack_user_id,
                    extraction,
                    record_id,
                    channel_id="",  # DM, not ephemeral channel
                    slack_client=slack_client,
                    calendar_available=False,  # Gmail commitments don't trigger calendar blocking yet
                )


# ── Token refresh ──────────────────────────────────────────────────────────────

async def _refresh_access_token(token_record: dict) -> str | None:
    """
    Refresh the Google access token using the stored refresh token.
    If Google returns invalid_grant, the user has revoked access — mark the
    token invalid so we stop retrying and notify via Slack DM.
    """
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            GOOGLE_TOKEN_URL,
            data={
                "client_id": settings.gmail_client_id,
                "client_secret": settings.gmail_client_secret,
                "refresh_token": token_record["refresh_token"],
                "grant_type": "refresh_token",
            },
        )
    data = resp.json()
    if "access_token" not in data:
        error_code = data.get("error", "")
        logfire.error(
            "Gmail token refresh failed",
            token_id=token_record["id"],
            error=error_code,
        )
        if error_code in ("invalid_grant", "token_revoked"):
            # User revoked access or token expired — stop polling this account
            await invalidate_gmail_token(token_record["id"])
            logfire.warn(
                "Gmail token invalidated (revoked/expired)",
                token_id=token_record["id"],
            )
            # DM the user so they know and can reconnect
            slack_user_id = token_record.get("slack_user_id", "")
            org_id_str = token_record.get("org_id")
            if slack_user_id and org_id_str:
                try:
                    org = await get_org_by_id(str(org_id_str))
                    bot_token = org.get("bot_token", "") if org else ""
                    if bot_token:
                        from slack_sdk.web.async_client import AsyncWebClient
                        from security import make_calendar_token
                        from config import settings as _cfg
                        slack_client = AsyncWebClient(token=bot_token)
                        _tok = make_calendar_token(slack_user_id, str(org.get("slack_team_id", "")))
                        reconnect_url = (
                            f"{_cfg.app_base_url}/connect-gmail"
                            f"?user={slack_user_id}&org={org.get('slack_team_id', '')}&token={_tok}"
                        )
                        await slack_client.chat_postMessage(
                            channel=slack_user_id,
                            text=(
                                "⚠️ *Your Gmail connection has expired or been revoked.*\n\n"
                                "Commitment Crawler can no longer scan your sent emails. "
                                f"<{reconnect_url}|Reconnect Gmail →>"
                            ),
                        )
                except Exception as _exc:
                    logfire.error("Failed to DM user about Gmail revocation", error=str(_exc))
        return None
    return data["access_token"]


async def _get_gmail_address(access_token: str) -> str:
    """Fetch the user's Gmail address after OAuth."""
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            "https://www.googleapis.com/oauth2/v1/userinfo",
            headers={"Authorization": f"Bearer {access_token}"},
        )
    return resp.json().get("email", "unknown@gmail.com")


# ── Email body extraction ──────────────────────────────────────────────────────

def _extract_email_text(msg_data: dict) -> str:
    """
    Extract plain text from a Gmail message payload.
    Handles both single-part and multipart messages.
    Strips quoted replies to focus on the sent content only.
    """
    payload = msg_data.get("payload", {})

    def _decode_part(part: dict) -> str:
        data = part.get("body", {}).get("data", "")
        if not data:
            return ""
        try:
            return base64.urlsafe_b64decode(data + "==").decode("utf-8", errors="ignore")
        except Exception:
            return ""

    def _walk(part: dict) -> str:
        mime = part.get("mimeType", "")
        if mime == "text/plain":
            return _decode_part(part)
        if "parts" in part:
            for sub in part["parts"]:
                result = _walk(sub)
                if result:
                    return result
        return ""

    text = _walk(payload)

    # Strip quoted reply content (lines starting with ">")
    lines = [l for l in text.splitlines() if not l.startswith(">")]
    clean = "\n".join(lines).strip()
    return clean[:3000]   # Cap at 3000 chars to avoid LLM token waste


def _gmail_success_page(email: str) -> str:
    return f"""<!DOCTYPE html><html><head><title>Gmail Connected</title>
<style>body{{font-family:-apple-system,sans-serif;display:flex;align-items:center;
justify-content:center;min-height:100vh;margin:0;background:#f0fdf4;}}
.card{{background:white;border-radius:16px;padding:48px;text-align:center;
box-shadow:0 4px 24px rgba(0,0,0,0.08);max-width:440px;}}
h1{{color:#111;font-size:24px;margin-bottom:12px;}}
p{{color:#555;font-size:15px;line-height:1.6;}}
.emoji{{font-size:48px;margin-bottom:16px;}}
.email{{background:#f8fafc;border-radius:8px;padding:8px 16px;font-family:monospace;
font-size:14px;color:#374151;margin:12px 0;display:inline-block;}}</style></head>
<body><div class="card"><div class="emoji">📧</div>
<h1>Gmail connected!</h1>
<div class="email">{email}</div>
<p>I'll now scan your sent emails every 15 minutes for commitments you've made.<br><br>
Anything detected will show up as a DM in Slack for your one-tap confirmation.<br><br>
You can close this tab.</p></div></body></html>"""
