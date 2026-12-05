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

    # ── LLM inference — provider-agnostic ─────────────────────────────────────
    # Set LLM_BASE_URL + LLM_API_KEY to swap providers without touching code.
    #
    # OpenRouter (recommended default):
    #   LLM_BASE_URL=https://openrouter.ai/api/v1
    #   LLM_API_KEY=<openrouter key>  (or keep OPENROUTER_API_KEY — see below)
    #
    # Groq:
    #   LLM_BASE_URL=https://api.groq.com/openai/v1
    #   LLM_API_KEY=<groq key>        (or keep GROQ_API_KEY — see below)
    #
    # Cerebras (free, no daily TPD cap — console.cerebras.ai):
    #   LLM_BASE_URL=https://api.cerebras.ai/v1
    #   LLM_API_KEY=<cerebras key>
    #   GROQ_MODEL=llama-3.3-70b     (no "-versatile" suffix on Cerebras)
    #
    # OpenRouter (pay-per-token, free tier on some models — openrouter.ai):
    #   LLM_BASE_URL=https://openrouter.ai/api/v1
    #   LLM_API_KEY=<openrouter key>
    #   GROQ_MODEL=meta-llama/llama-3.3-70b-instruct:free
    #
    # Together AI (pay-per-token, $1 free credit — api.together.xyz):
    #   LLM_BASE_URL=https://api.together.xyz/v1
    #   LLM_API_KEY=<together key>
    #   GROQ_MODEL=meta-llama/Llama-3-70b-chat-hf
    llm_base_url: str = "https://openrouter.ai/api/v1"
    llm_api_key: str = ""  # Falls back to groq_api_key when empty
    # Comma-separated fallback models tried in order when the primary fails.
    # OpenRouter default: gpt-oss 20B, then the provider's own auto-router.
    llm_fallback_models: str = "openai/gpt-oss-20b,openrouter/auto"

    @property
    def fallback_model_list(self) -> list[str]:
        return [m.strip() for m in self.llm_fallback_models.split(",") if m.strip()]

    # ── Groq (free LLM inference) ──────────────────────────────────────────────
    groq_api_key: str = ""
    # Primary extraction model. PREPENDED to FALLBACK_MODELS in
    # services/extractor.py, so this decides what actually runs first.
    groq_model: str = "openai/gpt-oss-120b"
    # Groq service tier: "" (omit — works on every plan), "on_demand", "flex",
    # or "auto". "auto" and "flex" require a paid Groq plan; sending them on
    # the free tier returns HTTP 400 on EVERY request. Leave empty unless you
    # have confirmed your plan supports the tier you set.
    groq_service_tier: str = ""

    # ── OpenRouter (secondary LLM provider — tried when all Groq models fail) ──
    # Sign up at https://openrouter.ai — pay-per-token, no daily TPD cap.
    # When openrouter_api_key is set, OpenRouter becomes the last resort:
    #   Groq primary → Groq fallbacks → OpenRouter → safe default.
    # Free-tier models (suffix :free) have their own per-model rate limits.
    openrouter_api_key: str = ""
    # "openrouter/free" is OpenRouter's own smart router — it automatically
    # picks a currently-available free model that supports the features your
    # request needs (structured outputs, etc.). This is more robust than
    # hardcoding specific model IDs since free model availability changes often.
    # Override with a specific model ID (e.g. "deepseek/deepseek-r1:free") if
    # you need deterministic model selection.
    openrouter_model: str = "openai/gpt-oss-120b"
    openrouter_fallback_model: str = "openrouter/auto"   # last resort if primary unavailable

    # ── Cascade: escalate uncertain positives to a stronger model ─────────────
    # When the primary model returns is_commitment=True but confidence_score is
    # below this threshold, the call is re-run with cascade_model for a second
    # opinion. The cascade result replaces the primary result.
    # Set to 1.0 to disable cascade entirely (no escalation ever fires).
    cascade_confidence_threshold: float = 0.90
    cascade_model: str = "openai/gpt-4o"   # via OpenRouter — uses openrouter_api_key

    # ── Together AI (tertiary LLM provider — tried when both Groq and OpenRouter fail) ──
    # Sign up at https://api.together.xyz — $1 free credit for new accounts, no daily TPD cap.
    # OpenAI-compatible API; just set TOGETHER_API_KEY and optionally override the models.
    together_api_key: str = ""
    together_model: str = "meta-llama/Llama-3.3-70b-instruct-turbo"
    together_fallback_model: str = "meta-llama/Llama-3.1-8B-Instruct-Turbo"

    # ── Modal (self-hosted vLLM — deploy modal_serve.py to get the URL) ───────
    # Run: modal deploy modal_serve.py
    # Then set MODAL_ENDPOINT_URL to the printed URL (without /v1 suffix).
    # MODAL_MODEL_NAME must match SERVED_MODEL_NAME in modal_serve.py (default: "llm").
    #
    # When set, --provider modal pins the eval harness to this endpoint.
    # For production use, wire it into extractor.py's primary chain by checking
    # modal_endpoint_url before the Groq chain (see services/extractor.py comments).
    modal_endpoint_url: str = ""    # e.g. https://<workspace>--commitment-llm-serve.modal.run
    modal_model_name: str = "llm"   # must match SERVED_MODEL_NAME in modal_serve.py

    @property
    def modal_api_url(self) -> str:
        """Full /v1 base URL for the OpenAI SDK."""
        url = self.modal_endpoint_url.rstrip("/")
        return f"{url}/v1" if url else ""

    @property
    def active_llm_provider(self) -> str:
        """Best-effort provider label inferred from the configured base URL."""
        base = self.llm_base_url.lower()
        if "openrouter.ai" in base:
            return "OpenRouter"
        if "groq.com" in base:
            return "Groq"
        if "together.xyz" in base:
            return "Together AI"
        if "cerebras.ai" in base:
            return "Cerebras"
        if self.modal_endpoint_url and self.modal_api_url == self.llm_base_url:
            return "Modal"
        return "Custom LLM"

    @property
    def active_llm_api_key(self) -> str:
        """
        The API key for the configured primary base URL.

        If LLM_API_KEY is explicitly set, use it. Otherwise infer the most
        likely key from LLM_BASE_URL so `LLM_BASE_URL=openrouter` does not
        accidentally send a Groq key to OpenRouter.
        """
        if self.llm_api_key:
            return self.llm_api_key

        base = self.llm_base_url.lower()
        if "openrouter.ai" in base:
            return self.openrouter_api_key or self.groq_api_key or self.together_api_key
        if "groq.com" in base:
            return self.groq_api_key or self.openrouter_api_key or self.together_api_key
        if "together.xyz" in base:
            return self.together_api_key or self.openrouter_api_key or self.groq_api_key
        if "cerebras.ai" in base:
            return self.llm_api_key
        return self.llm_api_key or self.openrouter_api_key or self.groq_api_key or self.together_api_key

    @property
    def has_primary_llm_credentials(self) -> bool:
        return bool(self.active_llm_api_key)

    @property
    def primary_uses_openrouter(self) -> bool:
        return "openrouter.ai" in self.llm_base_url.lower()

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
    whatsapp_verify_token: str = ""   # Set a random value here AND in the Meta dashboard

    # ── Gmail OAuth ────────────────────────────────────────────────────────────
    gmail_client_id: str = ""
    gmail_client_secret: str = ""

    # ── Reddit API (growth / opportunity scanner) ──────────────────────────────
    # Register at https://www.reddit.com/prefs/apps → "script" app type.
    # Set REDDIT_USERNAME + REDDIT_PASSWORD to your bot account credentials.
    reddit_client_id: str = ""
    reddit_client_secret: str = ""
    reddit_username: str = ""
    reddit_password: str = ""

    # ── Logfire ────────────────────────────────────────────────────────────────
    logfire_token: str = ""

    # ── Encryption (tokens at rest) ────────────────────────────────────────────
    # Generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    encryption_key: str = ""   # if empty, tokens stored as plaintext (backward compat)

    # ── Auth (JWT) ─────────────────────────────────────────────────────────────
    jwt_secret: str = "change-this-to-a-long-random-secret-in-production"
    jwt_algorithm: str = "HS256"
    jwt_expiry_days: int = 7   # session cookie lifetime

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
    admin_emails: str = ""   # Legacy alias for SUPERADMIN_EMAILS
    superadmin_emails: str = ""   # Comma-separated emails allowed to access /admin
    indexnow_key: str = ""
    indexnow_auto_submit: bool = False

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
        """Return the legacy admin email allowlist."""
        return {e.strip().lower() for e in self.admin_emails.split(",") if e.strip()}

    @property
    def superadmin_email_set(self) -> set[str]:
        """Return the platform-owner allowlist for /admin access.

        Falls back to ADMIN_EMAILS so existing deployments keep working until
        they migrate to the clearer SUPERADMIN_EMAILS name.
        """
        if self.superadmin_emails.strip():
            return {e.strip().lower() for e in self.superadmin_emails.split(",") if e.strip()}
        return self.admin_email_set


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
