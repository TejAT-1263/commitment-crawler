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

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from functools import lru_cache


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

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

    # ── Google Calendar OAuth ──────────────────────────────────────────────────
    google_client_id: str = ""
    google_client_secret: str = ""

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

    # ── Encryption (tokens at rest) ────────────────────────────────────────────
    # Generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    encryption_key: str = ""   # if empty, tokens stored as plaintext (backward compat)

    # ── Auth (JWT) ─────────────────────────────────────────────────────────────
    jwt_secret: str = "change-this-to-a-long-random-secret-in-production"
    jwt_algorithm: str = "HS256"
    jwt_expiry_days: int = 30

    # ── Paddle Billing ────────────────────────────────────────────────────────
    paddle_api_key: str = ""               # from Paddle dashboard → Developer → Authentication
    paddle_client_token: str = ""          # from Paddle dashboard → Developer → Client-side token (safe for frontend)
    paddle_webhook_secret: str = ""        # from Paddle dashboard → Notifications → secret key
    paddle_environment: str = "sandbox"    # "sandbox" or "production"
    # Price IDs — create these in Paddle dashboard → Catalog → Prices
    paddle_price_professional: str = ""    # $9/mo flat — 1 user
    paddle_price_workspace: str = ""       # $7/user/mo (per-seat) — 2-20 users
    paddle_price_growth: str = ""          # $5/user/mo (per-seat) — 20-100 users

    # ── Email ──────────────────────────────────────────────────────────────────
    resend_api_key: str = ""
    brevo_api_key: str = ""
    from_email: str = "Commitment Crawler <noreply@commitmentcrawler.com>"
    brevo_from_email: str = "commitmentcrawler@gmail.com"
    brevo_from_name: str = "Commitment Crawler"

    # ── App ────────────────────────────────────────────────────────────────────
    app_env: str = "development"
    app_base_url: str = "http://localhost:8000"
    admin_emails: str = ""   # Comma-separated list of emails that can access /admin

    @field_validator("app_base_url")
    @classmethod
    def _ensure_scheme(cls, v: str) -> str:
        if v and not v.startswith(("http://", "https://")):
            return f"https://{v}"
        return v

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def admin_email_set(self) -> set[str]:
        """Return the set of lowercase admin emails."""
        return {e.strip().lower() for e in self.admin_emails.split(",") if e.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
