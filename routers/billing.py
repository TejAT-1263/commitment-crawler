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
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Request, Header, HTTPException

from config import settings
from db.client import (
    get_org_by_id,
    update_org_plan,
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
        except Exception:
            pass

    plan_cfg = PLAN_CONFIG.get(plan_lower, {})
    return {
        "price_id":    price_id,
        "client_token": settings.paddle_client_token,
        "environment": settings.paddle_environment,
        "plan":        plan_lower,
        "price_display": plan_cfg.get("price_display", ""),
        "org_id":      org_id,
        "email":       email,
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
        expires_at     = _parse_paddle_date(data.get("next_billed_at"), default_days=31)
        effective_plan = plan_key or "workspace"
        plan_cfg       = PLAN_CONFIG.get(effective_plan, {})

        await update_org_plan(
            org_id=org_id,
            plan_key=effective_plan,
            plan_status="active",
            plan_expires_at=expires_at,
            subscription_id=subscription_id,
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
        status     = data.get("status", "active")
        expires_at = _parse_paddle_date(data.get("next_billed_at"), default_days=31)
        await update_org_plan(
            org_id=org_id,
            plan_key=plan_key or org.get("plan", "sandbox"),
            plan_status=_map_paddle_status(status),
            plan_expires_at=expires_at,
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
        "plan":          plan_key,
        "display_name":  plan_cfg["display_name"],
        "price_display": plan_cfg["price_display"],
        "status":        org.get("plan_status", "none"),
        "expires_at":    org.get("plan_expires_at"),
    }
