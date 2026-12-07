"""Cross-session profile persistence using Supabase (consult_b_profiles table).

Same Supabase project as the main app; prefixed table avoids collision.
Service role key is used server-side only — never exposed to clients.
RLS is enabled on the table; service role bypasses it automatically.
Add user-facing RLS policies here once Supabase Auth is integrated.
"""

from __future__ import annotations

import logging
from typing import Any

from supabase import AsyncClient, acreate_client

from config import settings

logger = logging.getLogger(__name__)

_TABLE = "consult_b_profiles"
KEEP_LAST = 20  # messages kept verbatim; older turns are summarized

_client: AsyncClient | None = None


async def _get_client() -> AsyncClient:
    global _client
    if _client is None:
        if not settings.supabase_url or not settings.supabase_service_role_key:
            raise RuntimeError(
                "SUPABASE_URL (or NEXT_PUBLIC_SUPABASE_URL) and "
                "SUPABASE_SERVICE_ROLE_KEY must be set in .env.local"
            )
        _client = await acreate_client(settings.supabase_url, settings.supabase_service_role_key)
    return _client


async def is_subscribed(user_id: str) -> bool:
    """True only when the user's Stripe subscription is active. Default-deny on any error."""
    try:
        client = await _get_client()
        res = (
            await client.table("users")
            .select("subscription_status")
            .eq("id", user_id)
            .maybe_single()
            .execute()
        )
        return bool(res and res.data) and res.data.get("subscription_status") == "active"
    except Exception as exc:
        logger.error("profile_store.is_subscribed failed for %s: %s", user_id, exc)
        return False


async def get_user_email(user_id: str) -> str | None:
    """Trusted email for this user, from the users table — never from client-suppliable state."""
    try:
        client = await _get_client()
        res = (
            await client.table("users")
            .select("email")
            .eq("id", user_id)
            .maybe_single()
            .execute()
        )
        return res.data.get("email") if res and res.data else None
    except Exception as exc:
        logger.error("profile_store.get_user_email failed for %s: %s", user_id, exc)
        return None


async def delete(user_id: str) -> None:
    """Permanently wipe all persisted state for a user (the 'Complete Reset' UI action)."""
    try:
        client = await _get_client()
        await client.table(_TABLE).delete().eq("user_id", user_id).execute()
    except Exception as exc:
        logger.error("profile_store.delete failed for %s: %s", user_id, exc)
        raise


async def load(user_id: str) -> dict[str, Any] | None:
    """Return all persisted state for a user, or None if not found."""
    try:
        client = await _get_client()
        res = (
            await client.table(_TABLE)
            .select("profile,report,target_metric,stage,user_preferences,rejected_actions,messages,messages_summary,custom_metrics")
            .eq("user_id", user_id)
            .maybe_single()
            .execute()
        )
        if not res or not res.data:
            return None
        d = res.data
        return {
            "business_profile": d.get("profile") or {},
            "report":           d.get("report") or {},
            "target_metric":    d.get("target_metric"),
            "stage":            d.get("stage", 9),
            "user_preferences": d.get("user_preferences") or [],
            "rejected_actions": d.get("rejected_actions") or [],
            "messages":         d.get("messages") or [],
            "messages_summary": d.get("messages_summary"),
            "custom_metrics":   d.get("custom_metrics") or [],
        }
    except Exception as exc:
        logger.error("profile_store.load failed for %s: %s", user_id, exc)
        return None


async def save(
    user_id: str,
    profile: dict,
    report: dict,
    target_metric: str | None,
    stage: int,
    user_preferences: list,
    rejected_actions: list,
    messages: list,           # list of {type, content} dicts — already trimmed to KEEP_LAST
    messages_summary: str | None,
    custom_metrics: list | None = None,
) -> None:
    """Upsert full state for a user."""
    try:
        client = await _get_client()
        await client.table(_TABLE).upsert(
            {
                "user_id":          user_id,
                "profile":          profile,
                "report":           report or {},
                "target_metric":    target_metric,
                "stage":            stage,
                "user_preferences": user_preferences or [],
                "rejected_actions": rejected_actions or [],
                "messages":         messages or [],
                "messages_summary": messages_summary,
                "custom_metrics":   custom_metrics or [],
            },
            on_conflict="user_id",
        ).execute()
    except Exception as exc:
        logger.error("profile_store.save failed for %s: %s", user_id, exc)
        raise