"""
config.py — Centralised settings loaded from .env
All modules import `settings` from here; never read os.environ directly.
"""
import os
import ssl
import certifi

os.environ.setdefault("LOGFIRE_IGNORE_NO_CONFIG", "1")

# ── macOS SSL fix ──────────────────────────────────────────────────────────────
# Python on macOS ships without CA certificates. aiohttp (used by slack-sdk)
# calls ssl.create_default_context() internally. Patching it here — before any
# network code imports — makes every Slack API call use certifi's cert bundle.
_orig_create_default_context = ssl.create_default_context

def _certifi_ssl_context(*args, **kwargs):
    kwargs.setdefault("cafile", certifi.where())
    return _orig_create_default_context(*args, **kwargs)

ssl.create_default_context = _certifi_ssl_context

from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")

    # ── Slack ──────────────────────────────────────────────────────────────────
    slack_bot_token: str = ""          # Default/dev token (single-workspace mode)
    slack_signing_secret: str = ""
    slack_client_id: str = ""          # Required for multi-tenant OAuth install
    slack_client_secret: str = ""      # Required for multi-tenant OAuth install

    # ── Groq (free LLM inference) ──────────────────────────────────────────────
    groq_api_key: str = ""
    groq_model: str = "llama-3.1-8b-instant"

    # ── OpenRouter (kept for future use) ───────────────────────────────────────
    openrouter_api_key: str = ""
    openrouter_model: str = "meta-llama/llama-3.1-8b-instruct:free"

    # ── Supabase ───────────────────────────────────────────────────────────────
    supabase_url: str = ""
    supabase_service_key: str = ""

    # ── Composio ───────────────────────────────────────────────────────────────
    composio_api_key: str = ""

    # ── WhatsApp Cloud API ─────────────────────────────────────────────────────
    whatsapp_access_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_verify_token: str = "commitment_crawler_verify"   # Set this in Meta dashboard

    # ── Gmail OAuth ────────────────────────────────────────────────────────────
    gmail_client_id: str = ""
    gmail_client_secret: str = ""

    # ── Logfire ────────────────────────────────────────────────────────────────
    logfire_token: str = ""

    # ── Auth (JWT) ─────────────────────────────────────────────────────────────
    jwt_secret: str = "change-this-to-a-long-random-secret-in-production"
    jwt_algorithm: str = "HS256"
    jwt_expiry_days: int = 30

    # ── Calendar / OAuth URL tokens ────────────────────────────────────────────
    # Separate from jwt_secret so a JWT compromise doesn't also expose calendar links.
    # Generate with: python -c "import secrets; print(secrets.token_hex(32))"
    # Falls back to jwt_secret for backwards compatibility if not set.
    calendar_token_secret: str = ""

    # ── Razorpay ───────────────────────────────────────────────────────────────
    razorpay_key_id: str = ""          # rzp_live_xxx  (safe for frontend)
    razorpay_key_secret: str = ""      # private — never expose to frontend
    razorpay_webhook_secret: str = ""  # set in Razorpay dashboard → Webhooks
    # Plan IDs — create these in Razorpay Dashboard → Products → Plans
    razorpay_plan_professional: str = ""   # e.g. plan_xxx
    razorpay_plan_workspace: str = ""
    razorpay_plan_self_hosted: str = ""

    # ── Email (Resend) ─────────────────────────────────────────────────────────
    resend_api_key: str = ""
    from_email: str = "Commitment Crawler <noreply@commitmentcrawler.com>"

    # ── App ────────────────────────────────────────────────────────────────────
    app_env: str = "development"
    app_base_url: str = "http://localhost:8000"
    dashboard_token: str = "change-me-in-production"   # Simple token for dashboard access

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
