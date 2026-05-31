"""
routers/billing.py — Razorpay billing (Standard Checkout + Subscriptions).

Endpoints
---------
POST /api/billing/create-order         — Create a Razorpay order (Standard Checkout, one-time)
POST /api/billing/verify-payment       — Verify HMAC signature after Standard Checkout succeeds
POST /api/billing/create-subscription  — Create a Razorpay subscription (recurring, needs plan IDs)
POST /api/billing/webhook              — Handle Razorpay webhook events (HMAC-verified)
POST /api/billing/cancel               — Cancel the active subscription

Standard Checkout flow (active — works with test keys, no dashboard plan setup needed):
  1. Frontend calls /api/billing/create-order with plan key
  2. Backend creates a Razorpay Order and returns order_id + amount
  3. Frontend opens Razorpay Checkout popup with order_id
  4. On success: frontend sends payment_id + order_id + signature to /api/billing/verify-payment
  5. Backend verifies HMAC-SHA256 and activates the plan

Subscription flow (for future recurring billing — requires plan IDs in Razorpay dashboard):
  1. Frontend calls /api/billing/create-subscription with plan key
  2. Backend creates Razorpay subscription, stores subscription_id in org, returns it
  3. Frontend opens Razorpay Checkout popup with subscription_id
  4. Razorpay sends webhook events → we update org plan accordingly

Webhook events handled:
  subscription.activated  → set plan active, extend expiry to next billing date
  subscription.charged    → extend plan_expires_at (renewal succeeded)
  subscription.cancelled  → set plan_status=canceled, keep plan until current period ends
  subscription.halted     → payment failed 3+ times, immediately set past_due → sandbox enforced
  invoice.payment_failed  → set plan_status=past_due
"""
import hashlib
import hmac
import json
import logfire
from datetime import datetime, timezone, timedelta
from typing import Optional

import razorpay
from fastapi import APIRouter, Request, Header, HTTPException
from fastapi.responses import JSONResponse

from config import settings
from db.client import (
    update_org_plan,
    get_org_by_admin_user_id,
    get_org_by_admin_email,
    get_org_by_id,
    PLAN_CONFIG,
)
from routers.auth_api import _require_user
from services.emailer import send_plan_upgrade_email

router = APIRouter(tags=["billing"])

# Amount in paise (INR) for each plan — 1 INR = 100 paise
_PLAN_AMOUNTS_PAISE: dict[str, int] = {
    "professional": 74900,   # ₹749 / user / month (~$9)
    "workspace":    409900,  # ₹4,099 / month — up to 20 users (~$49)
    "growth":       824900,  # ₹8,249 / month — up to 50 users (~$99)
}


# ── Razorpay client ────────────────────────────────────────────────────────────

def _rzp() -> razorpay.Client:
    return razorpay.Client(auth=(settings.razorpay_key_id, settings.razorpay_key_secret))


# ── Plan ID lookup ─────────────────────────────────────────────────────────────

_PLAN_ID_MAP = {
    "professional": lambda: settings.razorpay_plan_professional,
    "workspace":    lambda: settings.razorpay_plan_workspace,
    "growth":       lambda: settings.razorpay_plan_growth,
}


def _get_plan_id(plan_key: str) -> Optional[str]:
    getter = _PLAN_ID_MAP.get(plan_key)
    if not getter:
        return None
    return getter() or None


# ── Standard Checkout: create order ───────────────────────────────────────────

@router.post("/api/billing/create-order")
async def create_order(
    request: Request,
    authorization: Optional[str] = Header(None),
):
    """
    Authenticated — create a Razorpay Order for one-time plan payment.
    Returns { order_id, amount, currency, key_id, plan_display, email, name }.
    Frontend opens Razorpay checkout popup with order_id, then calls /verify-payment.
    """
    user = await _require_user(authorization)
    user_id = str(user["id"])
    email = user["email"]

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    plan_key = (body.get("plan") or "").strip().lower()
    amount_paise = _PLAN_AMOUNTS_PAISE.get(plan_key)
    if amount_paise is None:
        return JSONResponse(
            {"error": f"Invalid plan '{plan_key}'. Choose: professional, workspace, or self_hosted."},
            status_code=400,
        )
    if amount_paise < 100:
        return JSONResponse({"error": "Amount must be at least 100 paise."}, status_code=400)

    # Find linked org (optional — checkout works without Slack connected)
    org = await get_org_by_admin_user_id(user_id)
    if not org:
        org = await get_org_by_admin_email(email)

    plan_cfg = PLAN_CONFIG.get(plan_key, PLAN_CONFIG["sandbox"])
    org_id_short = str(org["id"])[:8] if org else user_id[:8]
    receipt = f"cc_{plan_key}_{org_id_short}"

    notes: dict = {"plan_key": plan_key, "admin_email": email, "user_id": user_id}
    if org:
        notes["org_id"] = str(org["id"])

    try:
        rzp = _rzp()
        order = rzp.order.create({
            "amount":   amount_paise,
            "currency": "INR",
            "receipt":  receipt,
            "notes":    notes,
        })
    except Exception as exc:
        print(f"[billing] Razorpay order create FAILED user={user_id}: {exc}")
        return JSONResponse({"error": "Payment gateway error. Please try again."}, status_code=502)

    return JSONResponse({
        "order_id":      order["id"],
        "amount":        order["amount"],
        "currency":      order["currency"],
        "key_id":        settings.razorpay_key_id,
        "plan_display":  plan_cfg["display_name"],
        "price_display": plan_cfg["price_display"],
        "email":         email,
        "name":          user.get("full_name") or "",
    })


# ── Standard Checkout: verify payment ─────────────────────────────────────────

@router.post("/api/billing/verify-payment")
async def verify_payment(
    request: Request,
    authorization: Optional[str] = Header(None),
):
    """
    Called by frontend after Razorpay checkout succeeds.
    Verifies HMAC-SHA256(order_id|payment_id, KEY_SECRET) then activates plan.
    Returns 400 on signature mismatch — never activates plan in that case.
    """
    user = await _require_user(authorization)
    user_id = str(user["id"])
    email = user["email"]

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    payment_id = (body.get("razorpay_payment_id") or "").strip()
    order_id   = (body.get("razorpay_order_id") or "").strip()
    signature  = (body.get("razorpay_signature") or "").strip()
    plan_key   = (body.get("plan") or "").strip().lower()

    if not payment_id or not order_id or not signature:
        return JSONResponse({"error": "Missing payment_id, order_id, or signature."}, status_code=400)

    # Verify HMAC-SHA256
    expected = hmac.new(
        settings.razorpay_key_secret.encode("utf-8"),
        f"{order_id}|{payment_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected, signature):
        print(f"[billing] verify-payment: signature mismatch order={order_id} payment={payment_id}")
        return JSONResponse({"error": "Payment signature verification failed."}, status_code=400)

    # Signature valid — activate the plan if org is linked, log it either way
    if plan_key not in PLAN_CONFIG or plan_key == "sandbox":
        return JSONResponse({"error": "Invalid plan."}, status_code=400)

    org = await get_org_by_admin_user_id(user_id)
    if not org:
        org = await get_org_by_admin_email(email)

    expires_at = _default_expiry()  # 31 days from now

    if org:
        await update_org_plan(str(org["id"]), plan_key, plan_status="active", plan_expires_at=expires_at)
        print(f"[billing] Payment verified — org={org['id']} plan={plan_key} payment={payment_id}")
    else:
        # No Slack org yet — payment recorded, plan will activate once they connect Slack
        print(f"[billing] Payment verified (no org yet) — user={user_id} plan={plan_key} payment={payment_id}")

    return JSONResponse({
        "ok":      True,
        "plan":    plan_key,
        "expires": expires_at.date().isoformat(),
    })


# ── Create subscription ────────────────────────────────────────────────────────

@router.post("/api/billing/create-subscription")
async def create_subscription(
    request: Request,
    authorization: Optional[str] = Header(None),
):
    """
    Authenticated — creates a Razorpay subscription for the requesting user's org.
    Returns { subscription_id, key_id, plan_display, email, name } for checkout.js.
    """
    user = await _require_user(authorization)
    user_id = str(user["id"])
    email = user["email"]

    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)

    plan_key = (body.get("plan") or "").strip().lower()
    if plan_key not in _PLAN_ID_MAP:
        return JSONResponse(
            {"error": f"Invalid plan '{plan_key}'. Choose: professional, workspace, or self_hosted."},
            status_code=400,
        )

    plan_id = _get_plan_id(plan_key)
    if not plan_id:
        return JSONResponse(
            {"error": f"Plan '{plan_key}' is not configured yet. Contact support."},
            status_code=503,
        )

    # Find linked org
    org = await get_org_by_admin_user_id(user_id)
    if not org:
        org = await get_org_by_admin_email(email)
    if not org:
        return JSONResponse(
            {"error": "No Slack workspace linked to your account. Install the bot first."},
            status_code=400,
        )

    org_id = str(org["id"])
    plan_cfg = PLAN_CONFIG.get(plan_key, PLAN_CONFIG["sandbox"])

    # Create Razorpay subscription
    try:
        rzp = _rzp()
        sub = rzp.subscription.create({
            "plan_id": plan_id,
            "total_count": 12,   # up to 12 billing cycles; auto-renews unless cancelled
            "quantity": 1,
            "notify_info": {
                "notify_email": 1,
                "notify_sms": 0,
                "notify_whatsapp": 0,
            },
            "notes": {
                "org_id": org_id,
                "plan_key": plan_key,
                "admin_email": email,
            },
        })
    except Exception as exc:
        print(f"[billing] Razorpay subscription create FAILED org={org_id}: {exc}")
        return JSONResponse({"error": "Payment gateway error. Please try again."}, status_code=502)

    sub_id = sub.get("id")
    if not sub_id:
        return JSONResponse({"error": "No subscription ID returned. Contact support."}, status_code=502)

    # Persist subscription_id on org so webhook can find the org
    await _store_subscription_id(org_id, sub_id)

    return JSONResponse({
        "subscription_id": sub_id,
        "key_id": settings.razorpay_key_id,
        "plan_display": plan_cfg["display_name"],
        "price_display": plan_cfg["price_display"],
        "email": email,
        "name": user.get("full_name") or "",
    })


# ── Cancel subscription ────────────────────────────────────────────────────────

@router.post("/api/billing/cancel")
async def cancel_subscription(
    request: Request,
    authorization: Optional[str] = Header(None),
):
    """Cancel the active Razorpay subscription. Stays active until period end."""
    user = await _require_user(authorization)
    user_id = str(user["id"])
    email = user["email"]

    org = await get_org_by_admin_user_id(user_id)
    if not org:
        org = await get_org_by_admin_email(email)
    if not org:
        return JSONResponse({"error": "No linked org found."}, status_code=400)

    sub_id = org.get("razorpay_subscription_id")
    if not sub_id:
        return JSONResponse({"error": "No active subscription found."}, status_code=404)

    try:
        rzp = _rzp()
        # cancel_at_cycle_end=1 lets the subscription run until period ends
        rzp.subscription.cancel(sub_id, {"cancel_at_cycle_end": 1})
    except Exception as exc:
        print(f"[billing] cancel subscription FAILED sub={sub_id}: {exc}")
        return JSONResponse({"error": "Failed to cancel. Contact support@commitmentcrawler.com."}, status_code=502)

    # Mark as cancelled immediately so UI reflects this
    await update_org_plan(str(org["id"]), org.get("plan", "sandbox"), plan_status="canceled")

    return JSONResponse({"ok": True, "message": "Subscription cancelled. Your plan stays active until the current billing period ends."})


# ── Webhook ────────────────────────────────────────────────────────────────────

@router.post("/api/billing/webhook")
async def razorpay_webhook(
    request: Request,
    x_razorpay_signature: Optional[str] = Header(None),
):
    """
    Razorpay sends POST to this endpoint on subscription lifecycle events.
    We verify the HMAC-SHA256 signature before processing.
    """
    body_bytes = await request.body()

    # Verify signature
    if not _verify_webhook_signature(body_bytes, x_razorpay_signature):
        print("[billing] Webhook signature verification FAILED")
        raise HTTPException(status_code=400, detail="Invalid signature")

    try:
        payload = json.loads(body_bytes)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON body")

    event = payload.get("event", "")
    print(f"[billing] Webhook received: {event}")

    # Route to handlers
    handler = _WEBHOOK_HANDLERS.get(event)
    if handler:
        try:
            await handler(payload)
        except Exception as exc:
            print(f"[billing] Webhook handler for {event} FAILED: {exc}")
            # Always return 200 so Razorpay doesn't retry endlessly
    else:
        print(f"[billing] Unhandled webhook event: {event}")

    return JSONResponse({"ok": True})


def _verify_webhook_signature(body: bytes, signature: Optional[str]) -> bool:
    """Return True if the HMAC-SHA256 signature matches."""
    if not signature or not settings.razorpay_webhook_secret:
        return False
    try:
        expected = hmac.new(
            settings.razorpay_webhook_secret.encode("utf-8"),
            body,
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(expected, signature)
    except Exception:
        return False


# ── Event handlers ─────────────────────────────────────────────────────────────

async def _handle_subscription_activated(payload: dict) -> None:
    """Subscription activated — mark plan as active with billing period expiry."""
    sub = _extract_subscription(payload)
    if not sub:
        return

    org_id, plan_key = _org_from_sub(sub)
    if not org_id:
        return

    # current_end is Unix timestamp of the current billing period end
    current_end = sub.get("current_end")
    expires_at = _unix_to_dt(current_end) if current_end else _default_expiry()

    await update_org_plan(org_id, plan_key, plan_status="active", plan_expires_at=expires_at)
    print(f"[billing] {org_id} activated on plan={plan_key}, expires={expires_at.date()}")

    # Send upgrade confirmation email to admin
    try:
        org = await get_org_by_id(org_id)
        admin_email = org.get("admin_email", "") if org else ""
        workspace   = org.get("slack_team_name", "your workspace") if org else "your workspace"
        plan_name   = PLAN_CONFIG.get(plan_key, {}).get("display_name", plan_key.title())
        if admin_email:
            await send_plan_upgrade_email(to=admin_email, plan_name=plan_name, workspace_name=workspace)
    except Exception as exc:
        logfire.error("Plan upgrade email failed", org_id=org_id, error=str(exc))


async def _handle_subscription_charged(payload: dict) -> None:
    """Renewal payment succeeded — extend plan expiry."""
    sub = _extract_subscription(payload)
    if not sub:
        return

    org_id, plan_key = _org_from_sub(sub)
    if not org_id:
        return

    current_end = sub.get("current_end")
    expires_at = _unix_to_dt(current_end) if current_end else _default_expiry()

    await update_org_plan(org_id, plan_key, plan_status="active", plan_expires_at=expires_at)
    print(f"[billing] {org_id} renewed plan={plan_key}, new expiry={expires_at.date()}")


async def _handle_subscription_cancelled(payload: dict) -> None:
    """
    Admin cancelled — subscription stays active until period end.
    We set plan_status=canceled; get_effective_plan() still returns the real plan
    until plan_expires_at passes, then the daily job downgrades to sandbox.
    """
    sub = _extract_subscription(payload)
    if not sub:
        return

    org_id, plan_key = _org_from_sub(sub)
    if not org_id:
        return

    ended_at = sub.get("ended_at") or sub.get("current_end")
    expires_at = _unix_to_dt(ended_at) if ended_at else datetime.now(timezone.utc)

    await update_org_plan(org_id, plan_key, plan_status="canceled", plan_expires_at=expires_at)
    print(f"[billing] {org_id} cancelled, active until {expires_at.date()}")


async def _handle_subscription_halted(payload: dict) -> None:
    """
    Subscription halted after 3+ failed payments — immediately enforce sandbox.
    Razorpay docs: status goes to 'halted' → no more retries.
    """
    sub = _extract_subscription(payload)
    if not sub:
        return

    org_id, _ = _org_from_sub(sub)
    if not org_id:
        return

    # Immediate downgrade — set past_due status (get_effective_plan returns sandbox)
    await update_org_plan(org_id, "sandbox", plan_status="canceled")
    print(f"[billing] {org_id} halted — immediately downgraded to sandbox")


async def _handle_invoice_payment_failed(payload: dict) -> None:
    """
    Single invoice payment failed — mark as past_due (sandbox enforced by get_effective_plan).
    Razorpay will retry; if it keeps failing, subscription.halted fires.
    """
    sub = _extract_subscription_from_invoice(payload)
    if not sub:
        return

    org_id, plan_key = _org_from_sub(sub)
    if not org_id:
        return

    await update_org_plan(org_id, plan_key, plan_status="past_due")
    print(f"[billing] {org_id} payment failed → past_due")


_WEBHOOK_HANDLERS = {
    "subscription.activated":    _handle_subscription_activated,
    "subscription.charged":      _handle_subscription_charged,
    "subscription.cancelled":    _handle_subscription_cancelled,
    "subscription.halted":       _handle_subscription_halted,
    "invoice.payment_failed":    _handle_invoice_payment_failed,
}


# ── Payload extraction helpers ─────────────────────────────────────────────────

def _extract_subscription(payload: dict) -> Optional[dict]:
    """Extract subscription entity from webhook payload."""
    try:
        return payload["payload"]["subscription"]["entity"]
    except (KeyError, TypeError):
        return None


def _extract_subscription_from_invoice(payload: dict) -> Optional[dict]:
    """Extract subscription entity embedded inside an invoice webhook."""
    try:
        sub_id = payload["payload"]["invoice"]["entity"].get("subscription_id")
        if not sub_id:
            return None
        # We don't have the full subscription entity here, but notes are on the invoice
        invoice = payload["payload"]["invoice"]["entity"]
        return {
            "id": sub_id,
            "notes": invoice.get("notes", {}),
            "current_end": invoice.get("billing_end"),
        }
    except (KeyError, TypeError):
        return None


def _org_from_sub(sub: dict) -> tuple[Optional[str], str]:
    """
    Extract org_id and plan_key from subscription notes.
    Returns (org_id, plan_key) — plan_key defaults to 'sandbox' if missing.
    """
    notes = sub.get("notes") or {}
    if isinstance(notes, list):
        # Razorpay occasionally returns notes as an empty list
        return None, "sandbox"
    org_id = notes.get("org_id")
    plan_key = notes.get("plan_key") or "sandbox"
    return org_id, plan_key


def _unix_to_dt(ts) -> datetime:
    """Convert Unix timestamp (int or float) to UTC datetime."""
    try:
        return datetime.fromtimestamp(int(ts), tz=timezone.utc)
    except Exception:
        return _default_expiry()


def _default_expiry() -> datetime:
    """Fallback expiry: 31 days from now (one billing cycle)."""
    return datetime.now(timezone.utc) + timedelta(days=31)


# ── DB helper for subscription ID ─────────────────────────────────────────────

async def _store_subscription_id(org_id: str, sub_id: str) -> None:
    """Persist razorpay_subscription_id on the org so webhooks can find the org."""
    from db.client import _get_client
    client = _get_client()
    try:
        client.table("organizations").update(
            {"razorpay_subscription_id": sub_id}
        ).eq("id", org_id).execute()
    except Exception as exc:
        print(f"[billing] _store_subscription_id FAILED org={org_id}: {exc}")
