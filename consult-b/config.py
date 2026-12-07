from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=("../.env.local", ".env"),  # prefer parent .env.local, fall back to local .env
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    groq_api_key: str
    groq_model: str = "llama-3.3-70b-versatile"       # maps to GROQ_MODEL
    groq_fast_model: str = "llama-3.1-8b-instant"     # maps to GROQ_FAST_MODEL
    # Backup providers used only after every Groq model is exhausted — see
    # core/llm_utils.PROVIDER_CHAIN. Both optional: if unset, the fallback
    # chain simply stops at Groq (same as today). $0-budget by design: Gemini
    # uses only free-tier Flash models, OpenRouter uses only ":free"-suffixed
    # model IDs — neither can draw from a paid balance regardless of whether
    # a payment method exists on the account.
    gemini_api_key: str = ""
    openrouter_api_key: str = ""
    redis_url: str = "redis://localhost:6379"
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_base_url: str = ""                        # maps to LANGFUSE_BASE_URL
    api_key: str = "dev-key"
    # Supabase — accepts either SUPABASE_URL or NEXT_PUBLIC_SUPABASE_URL from ../.env.local
    stripe_restricted_api_key: str = ""
    stripe_webhook_secret: str = ""
    # 3-tier launch pricing per plan: first 10 subscribers get tier 1, the next
    # 90 (up to 100 total) get tier 2, everyone after gets the regular price.
    # Existing subscriptions are unaffected by later tier changes — Stripe locks
    # in whatever price a subscription was created with.
    stripe_pro_monthly_price_id_297: str = ""     # tier 1 (first 10)
    stripe_pro_monthly_price_id_397: str = ""     # tier 2 (next 90)
    stripe_pro_monthly_price_id_497: str = ""     # regular
    stripe_growth_monthly_price_id_497: str = ""  # tier 1 (first 10)
    stripe_growth_monthly_price_id_797: str = ""  # tier 2 (next 90)
    stripe_growth_monthly_price_id_997: str = ""  # regular
    stripe_max_monthly_price_id_10000: str = ""   # tier 1 (first 10)
    stripe_max_monthly_price_id_20000: str = ""   # tier 2 (next 90)
    stripe_max_monthly_price_id_30000: str = ""   # regular
    stripe_success_url: str = "https://provensuccess.ai/dashboard/payment/success?session_id={CHECKOUT_SESSION_ID}"
    stripe_cancel_url: str = "https://provensuccess.ai/dashboard/conversation?payment_cancelled=true"
    supabase_url: str = Field(
        default="",
        validation_alias=AliasChoices("supabase_url", "next_public_supabase_url"),
    )
    supabase_service_role_key: str = ""
    # Dev-only paywall bypass (/dev/bypass-paywall) — defaults OFF. This is a
    # second, independent gate on top of the Next.js proxy's localhost check
    # (src/app/api/consult-b/[...path]/route.ts): that proxy only skips the
    # verified_companies check on localhost, it doesn't stop a real
    # authenticated/verified user from reaching this endpoint in production.
    # Only set ENABLE_DEV_BYPASS=true in a local .env.local — never in a
    # deployed environment, or any verified user could activate a free
    # subscription without paying.
    enable_dev_bypass: bool = False
    # Comma-separated allowed origins, e.g. "https://yourapp.up.railway.app,https://yourdomain.com"
    allowed_origins: str = "http://localhost:3000,http://localhost:3001"
    semantic_cache_threshold: float = 0.88
    semantic_cache_ttl: int = 3600
    port: int = 8100


settings = Settings()

# Expose keys to the process env so LangChain/Groq clients can find them
import os as _os
_os.environ.setdefault("GROQ_API_KEY", settings.groq_api_key)
if settings.gemini_api_key:
    _os.environ.setdefault("GEMINI_API_KEY", settings.gemini_api_key)
if settings.openrouter_api_key:
    _os.environ.setdefault("OPENROUTER_API_KEY", settings.openrouter_api_key)
if settings.langfuse_public_key:
    _os.environ.setdefault("LANGFUSE_PUBLIC_KEY", settings.langfuse_public_key)
if settings.langfuse_secret_key:
    _os.environ.setdefault("LANGFUSE_SECRET_KEY", settings.langfuse_secret_key)