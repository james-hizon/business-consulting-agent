import os, functools, uuid
from langfuse import Langfuse

_lf: Langfuse | None = None


def get_langfuse() -> Langfuse:
    global _lf
    if _lf is None:
        kwargs: dict = {
            "public_key": os.getenv("LANGFUSE_PUBLIC_KEY", ""),
            "secret_key": os.getenv("LANGFUSE_SECRET_KEY", ""),
        }
        host = os.getenv("LANGFUSE_BASE_URL") or os.getenv("LANGFUSE_HOST", "")
        if host:
            kwargs["host"] = host
        _lf = Langfuse(**kwargs)
    return _lf


def trace_agent(agent_name: str):
    """Decorator that wraps an async agent node with Langfuse tracing."""
    def decorator(fn):
        @functools.wraps(fn)
        async def wrapper(state, *args, **kwargs):
            lf = get_langfuse()
            trace = lf.trace(
                name=agent_name,
                session_id=state.get("session_id", "unknown"),
                input={
                    "stage": state.get("conversation_stage"),
                    "message": str(state["messages"][-1].content)[:200] if state.get("messages") else "",
                },
            )
            try:
                result = await fn(state, *args, **kwargs)
                trace.update(
                    output={"model": result.get("model_used", ""), "stage": result.get("conversation_stage")},
                    level="DEFAULT",
                )
                return result
            except Exception as e:
                trace.update(level="ERROR", status_message=str(e))
                raise
        return wrapper
    return decorator


def log_event(name: str, session_id: str, data: dict):
    """Fire-and-forget event logging."""
    try:
        get_langfuse().event(name=name, session_id=session_id, input=data)
    except Exception:
        pass