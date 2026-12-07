"""Per-utterance language detection for Hindi (Devanagari), Hinglish, and English."""

from __future__ import annotations

import re

_DEVANAGARI_RE = re.compile(r"[\u0900-\u097F]")

# Common Romanized Hindi (Hinglish) markers for lightweight deterministic Phase 1 detection.
_HINGLISH_MARKERS = {
    "aaj",
    "aap",
    "aapka",
    "acha",
    "achha",
    "aur",
    "batao",
    "bhai",
    "chahiye",
    "chal",
    "chalo",
    "dekho",
    "hai",
    "hain",
    "haan",
    "ham",
    "hum",
    "kaam",
    "kab",
    "kahan",
    "kaise",
    "kal",
    "kar",
    "karna",
    "karo",
    "kya",
    "kyu",
    "kyun",
    "main",
    "maine",
    "mera",
    "meri",
    "mere",
    "mujhe",
    "nahi",
    "nahin",
    "namaste",
    "padh",
    "raha",
    "rahi",
    "rakho",
    "samjhao",
    "theek",
    "thik",
    "tum",
    "yaar",
}


def detect_language(text: str) -> str:
    """Detect 'hi' (Devanagari), 'hi-Latn' (Hinglish), or 'en' per utterance."""
    if _DEVANAGARI_RE.search(text):
        return "hi"
    tokens = re.findall(r"[a-zA-Z]+", text.lower())
    if any(tok in _HINGLISH_MARKERS for tok in tokens):
        return "hi-Latn"
    return "en"
