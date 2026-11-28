"""Few-shot example retrieval: embed the question, pull the most similar solved examples.

The example bank (bench/examples.jsonl) is disjoint from the test set (bench/test.jsonl), so
the benchmark never leaks gold SQL into prompts.
"""
from __future__ import annotations

import json
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np

from .config import ROOT, settings

BANK = ROOT / "bench" / "examples.jsonl"
_lock = threading.Lock()


@lru_cache(maxsize=1)
def _model():
    import os

    from fastembed import TextEmbedding
    return TextEmbedding(settings.embed_model, cache_dir=os.environ.get("FASTEMBED_CACHE_PATH") or None)


@lru_cache(maxsize=1)
def _bank() -> tuple[list[dict], np.ndarray]:
    if not BANK.exists():
        return [], np.zeros((0, 384), dtype=np.float32)
    ex = [json.loads(l) for l in BANK.read_text(encoding="utf-8").splitlines() if l.strip()]
    with _lock:
        v = np.array(list(_model().embed([e["question"] for e in ex])), dtype=np.float32)
    return ex, v / np.linalg.norm(v, axis=1, keepdims=True)


def retrieve(question: str, k: int = 3) -> list[dict]:
    ex, mat = _bank()
    if not ex or k <= 0:
        return []
    with _lock:
        q = np.array(list(_model().embed([question])), dtype=np.float32)[0]
    q /= np.linalg.norm(q)
    order = np.argsort(-(mat @ q))[:k]
    return [ex[i] for i in order]


def render(examples: list[dict]) -> str:
    return "\n\n".join(f"Q: {e['question']}\nSQL:\n{e['sql']}" for e in examples)
