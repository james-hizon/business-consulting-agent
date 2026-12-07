from fastapi import HTTPException, Request
from slowapi import Limiter
from slowapi.util import get_remote_address
import bleach

limiter = Limiter(key_func=get_remote_address)


async def verify_api_key(api_key: str) -> None:
    from config import settings
    if not settings.api_key or api_key != settings.api_key:
        raise HTTPException(status_code=401, detail="Invalid API key")


def sanitize_input(text: str) -> str:
    """Strip HTML/JS from user input."""
    return bleach.clean(text, tags=[], strip=True).strip()


def check_input_length(text: str, max_chars: int = 2000) -> str:
    if len(text) > max_chars:
        raise HTTPException(status_code=400, detail=f"Message too long (max {max_chars} chars)")
    return text