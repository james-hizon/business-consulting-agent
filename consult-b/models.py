import re

from pydantic import BaseModel, Field, field_validator

_UUID_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$",
    re.IGNORECASE,
)


class ChatRequest(BaseModel):
    session_id: str
    message: str
    stage: int = Field(default=1, ge=1, le=16)
    business_profile: dict = Field(default_factory=dict)
    target_metric: str | None = None
    action_follow_up_step: int = Field(default=0, ge=0)
    user_id: str | None = None
    ui_context: dict = Field(default_factory=dict)

    @field_validator("user_id")
    @classmethod
    def validate_user_id(cls, v: str | None) -> str | None:
        if v is not None and not _UUID_RE.match(v):
            raise ValueError("user_id must be a valid UUID v4")
        return v


class ChatResponse(BaseModel):
    message: str
    cache_hit: bool = False
    model_used: str = ""
    escalate: bool = False
    error: bool = False
    trace_id: str = ""
    conversation_stage: int = 1
    business_profile: dict = Field(default_factory=dict)
    target_metric: str | None = None
    report: dict = Field(default_factory=dict)
    action_follow_up_step: int = 0
    priority_shifted: bool = False
    paywall_triggered: bool = False
    custom_metrics: list[dict] = Field(default_factory=list)
    vertical: str | None = None
    business_subtype: str | None = None
    active_agent: str = ""


class CheckoutRequest(BaseModel):
    user_id: str
    session_id: str
    plan: str = "pro"

    @field_validator("user_id")
    @classmethod
    def validate_user_id(cls, v: str) -> str:
        if not _UUID_RE.match(v):
            raise ValueError("user_id must be a valid UUID v4")
        return v

    @field_validator("plan")
    @classmethod
    def validate_plan(cls, v: str) -> str:
        if v not in ("pro", "growth", "max"):
            raise ValueError("plan must be one of: pro, growth, max")
        return v


class CheckoutResponse(BaseModel):
    url: str
    checkout_session_id: str


class ResetRequest(BaseModel):
    user_id: str
    # Client's current stage — reset is locked below stage 9 (pre-paywall) as an
    # anti-abuse measure: every profiling conversation costs real LLM tokens
    # whether or not it converts to a paid signup, so letting someone reset and
    # restart it freely pre-paywall is an uncapped cost lever. (Persistence
    # itself is no longer stage-gated — see profile_store.save's callers in
    # main.py — this lock is purely about limiting free re-runs, not about
    # whether there's anything to delete.) Required, no default, so a caller
    # can't silently skip declaring it.
    stage: int

    @field_validator("user_id")
    @classmethod
    def validate_user_id(cls, v: str) -> str:
        if not _UUID_RE.match(v):
            raise ValueError("user_id must be a valid UUID v4")
        return v


class RestoreRequest(BaseModel):
    user_id: str

    @field_validator("user_id")
    @classmethod
    def validate_user_id(cls, v: str) -> str:
        if not _UUID_RE.match(v):
            raise ValueError("user_id must be a valid UUID v4")
        return v


class DevBypassPaywallRequest(BaseModel):
    user_id: str
    # No default — human-consultant access is now Max-plan-only, so a tester
    # must always say which plan they're simulating rather than silently
    # landing on whichever plan a default would imply.
    plan: str

    @field_validator("user_id")
    @classmethod
    def validate_user_id(cls, v: str) -> str:
        if not _UUID_RE.match(v):
            raise ValueError("user_id must be a valid UUID v4")
        return v

    @field_validator("plan")
    @classmethod
    def validate_plan(cls, v: str) -> str:
        if v not in ("pro", "growth", "max"):
            raise ValueError("plan must be one of: pro, growth, max")
        return v


class HealthResponse(BaseModel):
    status: str
    redis: bool


class FlagRequest(BaseModel):
    session_id: str
    reason: str
    message: str
