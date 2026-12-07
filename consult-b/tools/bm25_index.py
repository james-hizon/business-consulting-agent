"""Minimal in-memory BM25 index used by the frameworks retriever.

No Qdrant, no Docker, no embeddings — pure Python, zero extra dependencies.
"""

from __future__ import annotations

import math
import re

_K1 = 1.5
_B = 0.75

# Small, tiny-corpus-safe stopword list. With only dozens of docs, a common
# word appearing in just 1-2 of them by chance gets an inflated IDF and can
# outrank actually-relevant matches (confirmed live: "should" outranked a
# pricing framework for a pricing query before this filter was added).
_STOPWORDS = frozenset("""
    a an the this that these those i you he she it we they my your his her
    its our their is am are was were be been being do does did doing have
    has had having will would shall should can could may might must
    to of in on at by for with from as if but not no so and or
""".split())


def tokenize(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z]+", text.lower()) if t not in _STOPWORDS]


class BM25Index:
    def __init__(self, docs: list[dict]) -> None:
        self.docs = docs
        self._corpus = [tokenize(d["text"]) for d in docs]
        N = len(self._corpus)
        avg_len = sum(len(t) for t in self._corpus) / max(N, 1)

        df: dict[str, int] = {}
        for tokens in self._corpus:
            for tok in set(tokens):
                df[tok] = df.get(tok, 0) + 1

        self._idf = {tok: math.log((N - freq + 0.5) / (freq + 0.5) + 1)
                     for tok, freq in df.items()}
        self._avg_len = avg_len

    def search(self, query: str, top_k: int = 5) -> list[dict]:
        q_tokens = tokenize(query)
        scores: list[tuple[float, int]] = []
        for i, tokens in enumerate(self._corpus):
            tf_map: dict[str, int] = {}
            for t in tokens:
                tf_map[t] = tf_map.get(t, 0) + 1
            dl = len(tokens)
            score = 0.0
            for tok in q_tokens:
                if tok not in self._idf:
                    continue
                tf = tf_map.get(tok, 0)
                score += self._idf[tok] * (
                    tf * (_K1 + 1) / (tf + _K1 * (1 - _B + _B * dl / self._avg_len))
                )
            if score > 0:
                scores.append((score, i))
        scores.sort(reverse=True)
        return [self.docs[i] for _, i in scores[:top_k]]
