"""In-memory BM25 retriever over the business frameworks catalog.

Parses consult-b/data/frameworks.md directly at import time — no separate
extraction/build step. No Qdrant, no Docker, no embeddings.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from tools.bm25_index import BM25Index

logger = logging.getLogger(__name__)

_FRAMEWORKS_MD = Path(__file__).parent.parent / "data/frameworks.md"

_SECTION_RE = re.compile(r"^## \d+\.\s*(.+)$")
_TABLE_ROW_RE = re.compile(r"^\|(.+)\|$")
_BULLET_RE = re.compile(r"^-\s*\*\*(.+?)\*\*\s*(?:\(.*?\))?\s*—\s*(.+)$")


def _clean(cell: str) -> str:
    return cell.strip().strip("*").strip()


def _load_index() -> BM25Index | None:
    if not _FRAMEWORKS_MD.exists():
        logger.warning("Frameworks catalog not found at: %s", _FRAMEWORKS_MD)
        return None

    docs: list[dict] = []
    section = ""
    for line in _FRAMEWORKS_MD.read_text().splitlines():
        section_match = _SECTION_RE.match(line)
        if section_match:
            section = section_match.group(1).strip()
            continue

        bullet_match = _BULLET_RE.match(line)
        if bullet_match:
            name, desc = bullet_match.groups()
            docs.append({
                "text": f"{name}: {desc.strip()}",
                "framework_name": name,
                "section": section,
            })
            continue

        row_match = _TABLE_ROW_RE.match(line)
        if not row_match:
            continue
        cells = [_clean(c) for c in row_match.group(1).split("|")]
        # Only the 5-column "Original | RevSharrk-safe name | Description |
        # When to use it | Legal note" tables carry enough text to be worth
        # indexing — skip the 2-column quick-reference table and separator rows.
        if len(cells) != 5 or set(cells[0]) <= {"-", " "}:
            continue
        original, safe_name, description, when_to_use, legal_note = cells
        if safe_name in {"RevSharrk-safe name"}:
            continue
        docs.append({
            "text": f"{safe_name}: {description} {when_to_use}",
            "framework_name": safe_name,
            "original_source": original,
            "section": section,
            "legal_note": legal_note,
        })

    logger.info("Framework BM25 index loaded: %d entries", len(docs))
    return BM25Index(docs)


# Set by preload() (kicked off in a background thread from main.py's lifespan
# startup) rather than run inline on import, so index building overlaps the
# Cloud Run cold-start window instead of blocking the first RAG turn.
_INDEX: BM25Index | None = None


def preload() -> None:
    global _INDEX
    if _INDEX is None:
        _INDEX = _load_index()


def search(query: str, top_k: int = 5) -> list[dict]:
    """Return top_k frameworks most relevant to a business query."""
    preload()
    if _INDEX is None:
        return []
    return _INDEX.search(query, top_k=top_k)
