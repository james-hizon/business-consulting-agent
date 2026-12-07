"""Load .env.local (parent dir) before any tests run."""
import os
from pathlib import Path
from dotenv import load_dotenv
import pytest

load_dotenv(Path(__file__).parent.parent.parent / ".env.local")

# Live-model evals (golden dataset, integration) run only when a real key is
# present. Record that before filling placeholders, so unit tests can build
# settings and clients offline without ever calling a model.
os.environ["CONSULT_B_LIVE_EVALS"] = "1" if os.environ.get("GROQ_API_KEY") else ""
for _var in ("GROQ_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY"):
    os.environ.setdefault(_var, "offline-placeholder")


@pytest.fixture(autouse=True)
def _reset_llm_model_cooldowns():
    """core.llm_utils' per-model cooldown cache is process-global (by design —
    it needs to be shared across call sites/requests in production), but that
    means tests reusing literal model names like "model-a" across different
    test functions would otherwise leak cooldown state between them."""
    from core.llm_utils import _reset_model_cooldowns
    _reset_model_cooldowns()
    yield
    _reset_model_cooldowns()
