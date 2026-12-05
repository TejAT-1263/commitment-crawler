"""
routers/whatsapp.py — WhatsApp Cloud API webhook handler.

Meta sends two types of requests to this endpoint:
  GET  /webhooks/whatsapp  — webhook verification (one-time setup)
  POST /webhooks/whatsapp  — incoming message events

Setup requirements (all free on Meta's Developer tier):
  1. Create a Meta Developer account: https://developers.facebook.com
  2. Create an App → Add WhatsApp product
  3. Get a test phone number from WhatsApp > Getting Started
  4. Set webhook URL to: https://yourapp.com/webhooks/whatsapp
  5. Subscribe to: messages
  6. Set WHATSAPP_VERIFY_TOKEN to anything you choose (must match Meta dashboard)

Message flow:
  Incoming WhatsApp text → signature verify → extract commitment
  → send WhatsApp interactive reply (quick-reply buttons for confirm/dismiss)
"""
import hashlib
import hmac
import json
import logfire
import httpx
from fastapi import APIRouter, Request, Response, BackgroundTasks, HTTPException

from config import settings
from services.extractor import extract_commitment
from db.client import insert_commitment, update_commitment_status
from schemas.commitment import CommitmentRecord

router = APIRouter(tags=["whatsapp"])

WHATSAPP_API_BASE = "https://graph.facebook.com/v19.0"


# ── Signature verification ─────────────────────────────────────────────────────

def _verify_whatsapp_signature(body: bytes, signature: str) -> bool:
    """
    Meta signs every webhook payload with HMAC-SHA256 using your app secret.
    Header: X-Hub-Signature-256: sha256=<hex>
    """
    # Never accept a signature made with an empty secret (anyone could forge it).
    if not settings.whatsapp_app_secret or not signature.startswith("sha256="):
        return False
    expected = hmac.new(
        settings.whatsapp_app_secret.encode(),
        body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature[7:])


# ── Webhook verification (GET) ─────────────────────────────────────────────────

@router.get("/events", summary="WhatsApp webhook verification")
async def whatsapp_verify(request: Request):
    """
    Meta calls this once during webhook setup to verify ownership.
    Must echo back the hub.challenge if the verify token matches.
    """
    params = request.query_params
    mode      = params.get("hub.mode")
    token     = params.get("hub.verify_token")
    challenge = params.get("hub.challenge")

    if (
        mode == "subscribe"
        and settings.whatsapp_verify_token
        and token
        and hmac.compare_digest(token.encode(), settings.whatsapp_verify_token.encode())
    ):
        logfire.info("WhatsApp webhook verified")
        return Response(content=challenge, media_type="text/plain")

    raise HTTPException(status_code=403, detail="WhatsApp verification failed")


# ── Incoming message events (POST) ────────────────────────────────────────────

@router.post("/events", summary="WhatsApp incoming messages")
async def whatsapp_events(request: Request, background_tasks: BackgroundTasks):
    body = await request.body()

    # Verify Meta signature
    signature = request.headers.get("X-Hub-Signature-256", "")
    if not _verify_whatsapp_signature(body, signature):
        raise HTTPException(status_code=403, detail="Invalid WhatsApp signature")

    payload = json.loads(body)

    # Meta sends all events under entry[].changes[]
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            messages = value.get("messages", [])

            for message in messages:
                msg_type = message.get("type")
                wa_id = message.get("from")
                msg_id = message.get("id")
                phone_meta = value.get("contacts", [{}])[0]
                sender_name = phone_meta.get("profile", {}).get("name", wa_id)

                if msg_type == "text":
                    text = message.get("text", {}).get("body", "")
                    if wa_id and text and msg_id:
                        background_tasks.add_task(
                            _process_whatsapp_message,
                            wa_id=wa_id,
                            msg_id=msg_id,
                            text=text,
                            sender_name=sender_name,
                        )

                elif msg_type == "interactive":
                    # User tapped a quick-reply button (confirm / dismiss)
                    interactive = message.get("interactive", {})
                    if interactive.get("type") == "button_reply":
                        button_id = interactive.get("button_reply", {}).get("id", "")
                        if button_id and wa_id:
                            background_tasks.add_task(
                                _handle_whatsapp_button,
                                wa_id=wa_id,
                                button_id=button_id,
                            )

    # Always return 200 immediately — Meta retries if it doesn't get one
    return Response(status_code=200)


# ── Core pipeline ──────────────────────────────────────────────────────────────

async def _process_whatsapp_message(
    wa_id: str,
    msg_id: str,
    text: str,
    sender_name: str,
) -> None:
    """
    WhatsApp extraction pipeline (mirrors Slack pipeline).
    Note: WhatsApp users don't have org_id — they're identified by phone number.
    For multi-org WhatsApp, you'd route by the receiving phone number ID.
    For MVP: treat WhatsApp as a personal (single-user) channel.
    """
    with logfire.span("process_whatsapp_message", wa_id=wa_id):
        extraction = await extract_commitment(text, sender_name=sender_name)

        if not extraction.is_commitment or extraction.confidence_score < 0.50:
            logfire.info("No commitment in WhatsApp msg", wa_id=wa_id, confidence=extraction.confidence_score)
            return

        # Store in DB (no org_id for WhatsApp MVP — uses user_id as wa_id)
        record = CommitmentRecord(
            **extraction.model_dump(),
            user_id=wa_id,
            channel_id="whatsapp",
            message_ts=msg_id,
            source_platform="whatsapp",
        )
        record_id = await insert_commitment(record)

        if record_id:
            await _send_whatsapp_confirmation(wa_id, extraction, record_id)
            logfire.info("WhatsApp commitment queued", record_id=record_id)


# ── WhatsApp reply ─────────────────────────────────────────────────────────────

async def _send_whatsapp_confirmation(
    wa_id: str,
    extraction,
    record_id: str,
) -> None:
    """
    Send a WhatsApp interactive message with quick-reply buttons.
    Buttons: ✅ Confirm  |  ❌ Dismiss
    """
    deadline_str = (
        extraction.deadline.strftime("%b %d at %I:%M %p")
        if extraction.deadline
        else "no fixed deadline"
    )

    body_text = (
        f"📋 *Commitment detected*\n\n"
        f"*Task:* {extraction.task_summary}\n"
        f"*For:* {extraction.recipient_identity or 'your contact'}\n"
        f"*Deadline:* {deadline_str}\n\n"
        f'_"{extraction.raw_context_snippet[:120]}"_'
    )

    message_payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": wa_id,
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": body_text},
            "action": {
                "buttons": [
                    {
                        "type": "reply",
                        "reply": {
                            "id": f"confirm_{record_id}",
                            "title": "✅ Block Calendar",
                        },
                    },
                    {
                        "type": "reply",
                        "reply": {
                            "id": f"dismiss_{record_id}",
                            "title": "❌ Dismiss",
                        },
                    },
                ]
            },
        },
    }

    try:
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{WHATSAPP_API_BASE}/{settings.whatsapp_phone_number_id}/messages",
                headers={
                    "Authorization": f"Bearer {settings.whatsapp_access_token}",
                    "Content-Type": "application/json",
                },
                json=message_payload,
                timeout=10,
            )
        if resp.status_code != 200:
            logfire.error("WhatsApp reply failed", status=resp.status_code, body=resp.text)
    except Exception as exc:  # noqa: BLE001
        logfire.error("WhatsApp reply error", error=str(exc))


# ── Button reply handler ───────────────────────────────────────────────────────

async def _handle_whatsapp_button(wa_id: str, button_id: str) -> None:
    """Handle confirm/dismiss button taps from WhatsApp interactive messages."""
    if button_id.startswith("confirm_"):
        record_id = button_id[len("confirm_"):]
        await update_commitment_status(record_id, confirmed=True)
        logfire.info("WhatsApp commitment confirmed", record_id=record_id, wa_id=wa_id)
        await _send_whatsapp_text(wa_id, "✅ Got it! Commitment confirmed and tracked.")

    elif button_id.startswith("dismiss_"):
        record_id = button_id[len("dismiss_"):]
        await update_commitment_status(record_id, confirmed=False, completed=False, dismissed=True)
        logfire.info("WhatsApp commitment dismissed", record_id=record_id, wa_id=wa_id)
        await _send_whatsapp_text(wa_id, "👍 Dismissed. I won't track this one.")


async def _send_whatsapp_text(wa_id: str, text: str) -> None:
    """Send a plain text WhatsApp message."""
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": wa_id,
        "type": "text",
        "text": {"body": text},
    }
    try:
        async with httpx.AsyncClient() as client:
            await client.post(
                f"{WHATSAPP_API_BASE}/{settings.whatsapp_phone_number_id}/messages",
                headers={
                    "Authorization": f"Bearer {settings.whatsapp_access_token}",
                    "Content-Type": "application/json",
                },
                json=payload,
                timeout=10,
            )
    except Exception as exc:  # noqa: BLE001
        logfire.error("WhatsApp text send error", error=str(exc))
