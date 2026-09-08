"""
routers/billing.py — Paddle Billing integration.

Flow:
  1. User clicks upgrade → frontend calls GET /api/billing/checkout-url?plan=workspace
  2. Backend returns { price_id, client_token, environment, org_id, email }
  3. Frontend opens Paddle.js overlay checkout with price_id + customData
  4. Paddle sends a webhook to POST /api/billing/webhook
  5. We verify the Paddle-Signature header, find the org via custom_data, update plan in DB

Webhook events handled:
  subscription.created        → activate plan
  subscription.updated        → update renewal date / status
  subscription.canceled       → mark canceled, keep access until period ends
  subscription.past_due       → set past_due
  transaction.completed       → backup activation for one-time or first payment
"""
import hashlib
import hmac
import json
import logfire
import aiohttp
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Request, Header, HTTPException
from pydantic import BaseModel

from config import settings
from db.client import (
    get_org_by_id,
    update_org_plan,
    get_org_user_count,
    PLAN_CONFIG,
)
from services.emailer import send_plan_upgrade_email

router = APIRouter(tags=["billing"])


# ── Helpers ───────────────────────────────────────────────────────────────────

def _price_to_plan() -> dict[str, str]:
    """Map Paddle price ID → internal plan key."""
    return {
        settings.paddle_price_professional: "professional",
        settings.paddle_price_workspace:    "workspace",
        settings.paddle_price_growth:       "growth",
    }


def _verify_paddle_signature(raw_body: bytes, paddle_signature: str) -> bool:
    """
    Paddle sends: Paddle-Signature: ts=<timestamp>;h1=<hash>
    We verify:   HMAC-SHA256( "<ts>:<raw_body>", webhook_secret ) == h1
    """
    secret = settings.paddle_webhook_secret
    if not secret or not paddle_signature:
        return False
    try:
        parts = dict(p.split("=", 1) for p in paddle_signature.split(";"))
        ts = parts.get("ts", "")
        h1 = parts.get("h1", "")
        signed_payload = f"{ts}:{raw_body.decode('utf-8')}"
        expected = hmac.new(
            secret.encode("utf-8"),
            signed_payload.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return hmac.compare_digest(expected, h1)
    except Exception:
        return False


def _map_paddle_status(paddle_status: str) -> str:
    return {
        "active":    "active",
        "trialing":  "active",
        "past_due":  "past_due",
        "paused":    "canceled",
        "canceled":  "canceled",
        "cancelled": "canceled",
    }.get(paddle_status, "active")


def _extract_quantity(data: dict) -> "int | None":
    """Pull items[0].quantity from a Paddle subscription payload — this is the
    purchased seat count, which becomes paid_seats (the real per-org user cap)."""
    items = data.get("items") or []
    if not items:
        return None
    try:
        qty = int(items[0].get("quantity"))
        return qty if qty > 0 else None
    except (TypeError, ValueError, KeyError):
        return None


def _parse_paddle_date(raw: "str | None", default_days: int = 31) -> datetime:
    if raw:
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except (ValueError, TypeError):
            pass
    return datetime.now(timezone.utc) + timedelta(days=default_days)


# ── Checkout info (for frontend Paddle.js overlay) ────────────────────────────

@router.get("/api/billing/checkout-url")
async def get_checkout_info(request: Request, plan: str, org_id: str = "", email: str = ""):
    """
    Returns the Paddle price_id + client_token so the frontend can open
    the Paddle.js overlay checkout directly — no redirect needed.
    Passes org_id + plan_key as customData so the webhook can identify the org.
    """
    price_map = {
        "professional": settings.paddle_price_professional,
        "workspace":    settings.paddle_price_workspace,
        "growth":       settings.paddle_price_growth,
    }
    plan_lower = plan.lower()
    price_id   = price_map.get(plan_lower, "")
    if not price_id or not price_id.strip():
        raise HTTPException(status_code=400, detail=f"Plan '{plan}' not configured — set PADDLE_PRICE_* in .env")

    # Resolve org_id + email from the authenticated user if not passed by frontend
    if not org_id or not email:
        try:
            from routers.auth_api import _require_user
            from db.client import get_org_by_admin_user_id, get_org_by_admin_email
            auth_header = request.headers.get("Authorization", "")
            user = await _require_user(auth_header)
            if not org_id:
                org = await get_org_by_admin_user_id(str(user["id"]))
                if not org:
                    org = await get_org_by_admin_email(user["email"])
                if org:
                    org_id = str(org["id"])
            if not email:
                email = user.get("email", "")
        except Exception as e:
            logfire.warn("checkout-url: could not resolve org from auth", error=str(e))

    plan_cfg = PLAN_CONFIG.get(plan_lower, {})

    # Per-seat plans (workspace, growth) bill quantity = number of active users,
    # floored at the plan's minimum seat count. Flat plans (professional) always
    # check out at quantity 1.
    user_min = plan_cfg.get("user_min")
    quantity = 1
    if user_min is not None and org_id:
        try:
            current_users = await get_org_user_count(org_id)
            quantity = max(current_users, user_min)
        except Exception:
            quantity = user_min

    return {
        "price_id":    price_id,
        "client_token": settings.paddle_client_token,
        "environment": settings.paddle_environment,
        "plan":        plan_lower,
        "price_display": plan_cfg.get("price_display", ""),
        "org_id":      org_id,
        "email":       email,
        "quantity":    quantity,
    }


# ── Webhook handler ────────────────────────────────────────────────────────────

@router.post("/api/billing/webhook")
async def paddle_webhook(
    request: Request,
    paddle_signature: str = Header(default="", alias="Paddle-Signature"),
):
    raw_body = await request.body()

    if not _verify_paddle_signature(raw_body, paddle_signature):
        logfire.warn("Paddle webhook: invalid signature")
        raise HTTPException(status_code=401, detail="Invalid webhook signature")

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    event_type = payload.get("event_type", "")
    data       = payload.get("data", {})

    # org_id and plan_key are passed as customData during checkout
    custom   = data.get("custom_data") or {}
    if isinstance(custom, str):
        try:
            custom = json.loads(custom)
        except Exception:
            custom = {}

    org_id   = str(custom.get("org_id", "")).strip()
    plan_key = str(custom.get("plan_key", "")).strip()

    # Fallback: resolve plan from price ID if custom_data is missing
    if not plan_key:
        items     = data.get("items") or []
        price_id  = items[0].get("price", {}).get("id", "") if items else ""
        plan_key  = _price_to_plan().get(price_id, "")

    logfire.info("Paddle webhook", event=event_type, org=org_id, plan=plan_key)
    print(f"[billing] event={event_type} org={org_id} plan={plan_key}")

    if not org_id:
        logfire.warn("Paddle webhook: org_id missing", event=event_type)
        return {"ok": True, "note": "org_id missing — no action taken"}

    org = await get_org_by_id(org_id)
    if not org:
        logfire.warn("Paddle webhook: org not found", org_id=org_id)
        return {"ok": True, "note": "org not found"}

    subscription_id = str(data.get("id", ""))

    if event_type in ("subscription.created", "subscription.activated"):
        expires_at          = _parse_paddle_date(data.get("next_billed_at"), default_days=31)
        effective_plan      = plan_key or "workspace"
        plan_cfg            = PLAN_CONFIG.get(effective_plan, {})
        paid_seats          = _extract_quantity(data)
        paddle_customer_id  = str(data.get("customer_id", "")).strip() or None

        await update_org_plan(
            org_id=org_id,
            plan_key=effective_plan,
            plan_status="active",
            plan_expires_at=expires_at,
            paid_seats=paid_seats,
            subscription_id=subscription_id,
            paddle_customer_id=paddle_customer_id,
        )
        admin_email = org.get("admin_email", "")
        if admin_email:
            await send_plan_upgrade_email(
                to=admin_email,
                plan_name=plan_cfg.get("display_name", effective_plan.title()),
                workspace_name=org.get("slack_team_name", "your workspace"),
            )
        logfire.info("Plan activated via Paddle", org=org_id, plan=effective_plan)

    elif event_type in ("subscription.updated", "transaction.completed"):
        status             = data.get("status", "active")
        expires_at         = _parse_paddle_date(data.get("next_billed_at"), default_days=31)
        paid_seats         = _extract_quantity(data)
        paddle_customer_id = str(data.get("customer_id", "")).strip() or None
        await update_org_plan(
            org_id=org_id,
            plan_key=plan_key or org.get("plan", "sandbox"),
            plan_status=_map_paddle_status(status),
            plan_expires_at=expires_at,
            paid_seats=paid_seats,
            paddle_customer_id=paddle_customer_id,
        )

    elif event_type == "subscription.canceled":
        expires_at = _parse_paddle_date(
            data.get("canceled_at") or data.get("current_billing_period", {}).get("ends_at"),
            default_days=0,
        )
        await update_org_plan(
            org_id=org_id,
            plan_key=org.get("plan", "sandbox"),
            plan_status="canceled",
            plan_expires_at=expires_at,
        )

    elif event_type == "subscription.past_due":
        await update_org_plan(
            org_id=org_id,
            plan_key=org.get("plan", "sandbox"),
            plan_status="past_due",
            plan_expires_at=org.get("plan_expires_at"),
        )
        logfire.warn("Paddle payment past due", org=org_id)

    elif event_type == "subscription.paused":
        await update_org_plan(
            org_id=org_id,
            plan_key=org.get("plan", "sandbox"),
            plan_status="canceled",
            plan_expires_at=org.get("plan_expires_at"),
        )

    return {"ok": True}


# ── Plan status (for dashboard) ───────────────────────────────────────────────

@router.get("/api/billing/status")
async def billing_status(request: Request):
    from routers.auth_api import _require_user
    from db.client import get_org_by_admin_user_id, get_effective_plan
    user_id, _ = await _require_user(request)
    org = await get_org_by_admin_user_id(user_id)
    if not org:
        return {"plan": "sandbox", "status": "none"}
    plan_key = get_effective_plan(org)
    plan_cfg = PLAN_CONFIG.get(plan_key, PLAN_CONFIG["sandbox"])
    return {
        "plan":               plan_key,
        "display_name":       plan_cfg["display_name"],
        "price_display":      plan_cfg["price_display"],
        "status":             org.get("plan_status", "none"),
        "expires_at":         org.get("plan_expires_at"),
        "paid_seats":         org.get("paid_seats"),
        "user_count":         await get_org_user_count(org["id"]),
        "paddle_customer_id": org.get("paddle_customer_id"),
    }


# ── Seat management (mid-cycle quantity changes on an existing subscription) ──

PADDLE_API_BASE = {
    "sandbox":    "https://sandbox-api.paddle.com",
    "production": "https://api.paddle.com",
}


class UpdateSeatsRequest(BaseModel):
    seats: int


@router.post("/api/billing/update-seats")
async def update_seats(request: Request, body: UpdateSeatsRequest):
    """
    Increase (or decrease) the seat count on an org's EXISTING Paddle subscription.
    Paddle prorates the charge for the remainder of the billing period automatically,
    then bills the new quantity from the next renewal onward. The resulting
    subscription.updated webhook is what actually persists paid_seats — this endpoint
    just requests the change from Paddle.
    """
    from routers.auth_api import _require_user
    from db.client import get_org_by_admin_user_id, get_org_by_admin_email

    auth_header = request.headers.get("Authorization", "")
    user = await _require_user(auth_header)
    org = await get_org_by_admin_user_id(str(user["id"])) or await get_org_by_admin_email(user["email"])
    if not org:
        raise HTTPException(status_code=404, detail="No organization found for this account")

    subscription_id = org.get("subscription_id")
    if not subscription_id:
        raise HTTPException(status_code=400, detail="No active subscription to modify — upgrade first")

    plan_key = org.get("plan", "sandbox")
    plan_cfg = PLAN_CONFIG.get(plan_key, {})
    user_min = plan_cfg.get("user_min")
    if user_min is None:
        raise HTTPException(status_code=400, detail=f"The {plan_cfg.get('display_name', plan_key)} plan does not support seat changes")

    seats = body.seats
    current_users = await get_org_user_count(org["id"])
    if seats < user_min:
        raise HTTPException(status_code=400, detail=f"{plan_cfg['display_name']} requires at least {user_min} seats")
    if seats < current_users:
        raise HTTPException(status_code=400, detail=f"You currently have {current_users} active users — cannot reduce below that")

    price_id = {
        "professional": settings.paddle_price_professional,
        "workspace":    settings.paddle_price_workspace,
        "growth":       settings.paddle_price_growth,
    }.get(plan_key, "")
    if not price_id:
        raise HTTPException(status_code=400, detail="Plan price not configured")

    if not settings.paddle_api_key:
        raise HTTPException(status_code=500, detail="Paddle API key not configured")

    api_base = PADDLE_API_BASE.get(settings.paddle_environment, PADDLE_API_BASE["sandbox"])
    url = f"{api_base}/subscriptions/{subscription_id}"
    payload = {
        "items": [{"price_id": price_id, "quantity": seats}],
        "proration_billing_mode": "prorated_immediately",
    }
    headers = {
        "Authorization": f"Bearer {settings.paddle_api_key}",
        "Content-Type": "application/json",
    }

    async with aiohttp.ClientSession() as session:
        async with session.patch(url, json=payload, headers=headers) as resp:
            resp_body = await resp.json()
            if resp.status >= 400:
                logfire.warn("Paddle subscription update failed", org=org["id"], status=resp.status, body=resp_body)
                raise HTTPException(status_code=502, detail="Paddle could not update the subscription — please try again or contact support")

    logfire.info("Seat update requested via Paddle", org=org["id"], subscription_id=subscription_id, new_seats=seats)
    return {
        "ok": True,
        "seats_requested": seats,
        "note": "Paddle will prorate the charge and confirm via webhook — your seat cap updates automatically once confirmed.",
    }
