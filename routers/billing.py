"""
routers/billing.py — Lemon Squeezy billing integration.

Flow:
  1. User clicks upgrade → frontend calls GET /api/billing/checkout-url?plan=workspace&org_id=xxx
  2. Frontend opens the returned LS hosted checkout URL in a new tab
  3. User pays on Lemon Squeezy's page
  4. LS sends a webhook to POST /api/billing/webhook
  5. We verify the signature, find the org via custom_data, update plan in DB

Webhook events handled:
  subscription_created        → activate plan
  subscription_updated        → update renewal date / status
  subscription_cancelled      → mark canceled, keep access until period ends
  subscription_expired        → downgrade to sandbox
  subscription_payment_failed → set past_due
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


def _variant_to_plan() -> dict[str, str]:
    """Map LS variant ID string → internal plan key."""
    return {
        settings.lemonsqueezy_variant_professional: "professional",
        settings.lemonsqueezy_variant_workspace:    "workspace",
        settings.lemonsqueezy_variant_growth:       "growth",
    }


def _verify_ls_signature(raw_body: bytes, signature: str) -> bool:
    secret = settings.lemonsqueezy_webhook_secret
    if not secret or not signature:
        return False
    expected = hmac.new(
        secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


# ── Checkout URL ──────────────────────────────────────────────────────────────

@router.get("/api/billing/checkout-url")
async def get_checkout_url(request: Request, plan: str, org_id: str = "", email: str = ""):
    """
    Returns the Lemon Squeezy hosted checkout URL for the requested plan.
    Passes org_id + plan_key as custom_data so the webhook can identify the org.
    If org_id is not provided, looks it up from the authenticated user's account.
    """
    variant_map = {
        "professional": settings.lemonsqueezy_variant_professional,
        "workspace":    settings.lemonsqueezy_variant_workspace,
        "growth":       settings.lemonsqueezy_variant_growth,
    }
    plan_lower = plan.lower()
    variant_id = variant_map.get(plan_lower, "")
    if not variant_id or not variant_id.strip():
        raise HTTPException(status_code=400, detail=f"Plan '{plan}' not configured — set variant IDs in .env")

    # Resolve org_id from the authenticated user if not passed by frontend
    if not org_id:
        try:
            from routers.auth_api import _require_user
            from db.client import get_org_by_admin_user_id, get_org_by_admin_email
            auth_header = request.headers.get("Authorization", "")
            user = await _require_user(auth_header)
            org = await get_org_by_admin_user_id(str(user["id"]))
            if not org:
                org = await get_org_by_admin_email(user["email"])
            if org:
                org_id = str(org["id"])
            if not email:
                email = user.get("email", "")
        except Exception:
            pass

    store_slug = settings.lemonsqueezy_store_slug or "commitment-crawler"
    base   = f"https://{store_slug}.lemonsqueezy.com/checkout/buy/{variant_id}"
    params = [
        f"checkout[custom][org_id]={org_id}",
        f"checkout[custom][plan_key]={plan_lower}",
    ]
    if email:
        params.append(f"checkout[email]={email}")

    url      = base + "?" + "&".join(params)
    plan_cfg = PLAN_CONFIG.get(plan_lower, {})
    return {"url": url, "plan": plan_lower, "price_display": plan_cfg.get("price_display", ""), "org_id": org_id}


# ── Webhook handler ────────────────────────────────────────────────────────────

@router.post("/api/billing/webhook")
async def lemon_squeezy_webhook(
    request: Request,
    x_signature: str = Header(default="", alias="X-Signature"),
):
    raw_body = await request.body()

    if not _verify_ls_signature(raw_body, x_signature):
        logfire.warn("LS webhook: invalid signature")
        raise HTTPException(status_code=401, detail="Invalid webhook signature")

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    meta       = payload.get("meta", {})
    event_name = meta.get("event_name", "")
    custom     = meta.get("custom_data", {}) or {}
    data       = payload.get("data", {})
    attrs      = data.get("attributes", {})

    org_id   = str(custom.get("org_id", "")).strip()
    plan_key = str(custom.get("plan_key", "")).strip()

    # Fallback: resolve plan from variant_id if custom_data is missing
    if not plan_key:
        variant_id = str(attrs.get("variant_id", ""))
        plan_key   = _variant_to_plan().get(variant_id, "")

    print(f"[billing] event={event_name} org={org_id} plan={plan_key}")
    logfire.info("LS webhook", event=event_name, org=org_id, plan=plan_key)

    if not org_id:
        logfire.warn("LS webhook: org_id missing", event=event_name)
        return {"ok": True, "note": "org_id missing — no action taken"}

    org = await get_org_by_id(org_id)
    if not org:
        logfire.warn("LS webhook: org not found", org_id=org_id)
        return {"ok": True, "note": "org not found"}

    # Extract quantity (seats purchased) — this is how many users the admin paid for
    paid_seats = int(attrs.get("quantity") or attrs.get("seats") or 0) or None

    if event_name in ("subscription_created", "subscription_resumed"):
        expires_at      = _parse_ls_date(attrs.get("renews_at") or attrs.get("ends_at"), default_days=31)
        subscription_id = str(data.get("id", ""))
        effective_plan  = plan_key or "workspace"
        # Enforce plan minimum seats
        plan_cfg   = PLAN_CONFIG.get(effective_plan, {})
        min_seats  = plan_cfg.get("user_min", 1)
        if paid_seats and paid_seats < min_seats:
            paid_seats = min_seats   # never grant fewer seats than plan minimum

        await update_org_plan(
            org_id=org_id,
            plan_key=effective_plan,
            plan_status="active",
            plan_expires_at=expires_at,
            paid_seats=paid_seats,
            subscription_id=subscription_id,
        )
        admin_email = org.get("admin_email", "")
        if admin_email:
            await send_plan_upgrade_email(
                to=admin_email,
                plan_name=plan_cfg.get("display_name", effective_plan.title()),
                workspace_name=org.get("slack_team_name", "your workspace"),
            )
        logfire.info("Plan activated", org=org_id, plan=effective_plan, seats=paid_seats)

    elif event_name in ("subscription_updated", "subscription_payment_success"):
        status     = attrs.get("status", "active")
        expires_at = _parse_ls_date(attrs.get("renews_at") or attrs.get("ends_at"), default_days=31)
        await update_org_plan(
            org_id=org_id,
            plan_key=plan_key or org.get("plan", "sandbox"),
            plan_status=_map_ls_status(status),
            plan_expires_at=expires_at,
            paid_seats=paid_seats,
        )

    elif event_name == "subscription_cancelled":
        expires_at = _parse_ls_date(attrs.get("ends_at"), default_days=0)
        await update_org_plan(
            org_id=org_id,
            plan_key=org.get("plan", "sandbox"),
            plan_status="canceled",
            plan_expires_at=expires_at,
        )

    elif event_name == "subscription_expired":
        await update_org_plan(
            org_id=org_id,
            plan_key="sandbox",
            plan_status="expired",
            plan_expires_at=datetime.now(timezone.utc),
        )

    elif event_name == "subscription_payment_failed":
        await update_org_plan(
            org_id=org_id,
            plan_key=org.get("plan", "sandbox"),
            plan_status="past_due",
            plan_expires_at=org.get("plan_expires_at"),
        )
        logfire.warn("Payment failed → past_due", org=org_id)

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


# ── Helpers ───────────────────────────────────────────────────────────────────

def _parse_ls_date(raw: "str | None", default_days: int = 31) -> datetime:
    if raw:
        try:
            return datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except (ValueError, TypeError):
            pass
    return datetime.now(timezone.utc) + timedelta(days=default_days)


def _map_ls_status(ls_status: str) -> str:
    return {
        "active":    "active",
        "past_due":  "past_due",
        "unpaid":    "past_due",
        "cancelled": "canceled",
        "expired":   "expired",
        "paused":    "canceled",
        "on_trial":  "active",
    }.get(ls_status, "active")
