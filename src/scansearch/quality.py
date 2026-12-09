"""Measure OCR accuracy against known reference text."""

from __future__ import annotations

import re


def normalize(text: str) -> str:
    text = text.replace("­", "").replace("ﬁ", "fi").replace("ﬂ", "fl")
    return re.sub(r"\s+", " ", text).strip()


def levenshtein(a: str, b: str) -> int:
    if len(a) < len(b):
        a, b = b, a
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def char_error_rate(reference: str, hypothesis: str) -> float:
    ref, hyp = normalize(reference), normalize(hypothesis)
    if not ref:
        return 0.0 if not hyp else 1.0
    return levenshtein(ref, hyp) / len(ref)


def word_recall(reference: str, hypothesis: str) -> float:
    """Fraction of reference words that can be found by searching the OCR text."""
    ref_words = re.findall(r"\w+", reference.lower())
    hyp_words = set(re.findall(r"\w+", hypothesis.lower()))
    if not ref_words:
        return 1.0
    return sum(1 for w in ref_words if w in hyp_words) / len(ref_words)
