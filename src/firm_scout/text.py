"""Deterministic text representations and locators.

Claim locators point into a NAMED representation of an archived document, so
an excerpt can be recomputed byte-for-byte from the stored source. Changing a
representation means minting a new version, never editing one in place.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from functools import lru_cache

NORMALIZED_TEXT_V1 = "normalized_text_v1"
RAW_TEXT_V1 = "raw_text_v1"
INLINE_XBRL_V1 = "inline_xbrl_v1"

_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"[\s ]+")


def decode(raw: bytes) -> str:
    """Decode archived bytes exactly the same way on every run."""
    return raw.decode("utf-8", errors="replace")


@lru_cache(maxsize=4)
def normalize_text_v1(raw: bytes) -> str:
    """HTML -> single-spaced plain text. Pure function of the archived bytes."""
    text = _TAG.sub(" ", decode(raw))
    text = html.unescape(text)
    return _SPACE.sub(" ", text).strip()


def normalize_inline_value(value: str) -> str:
    """Normalize the inner text of an inline-XBRL fact."""
    return _SPACE.sub(" ", html.unescape(_TAG.sub("", value))).strip()


@dataclass(frozen=True)
class Excerpt:
    text: str
    representation: str
    char_offset: int
    char_length: int
    detail: dict[str, str]

    def locator(self) -> dict[str, object]:
        return {
            "representation": self.representation,
            "char_offset": self.char_offset,
            "char_length": self.char_length,
            **self.detail,
        }


def verify_excerpt(raw: bytes, excerpt: Excerpt) -> bool:
    """Recompute an excerpt from the archived bytes — the locator must hold."""
    if excerpt.representation == NORMALIZED_TEXT_V1:
        source = normalize_text_v1(raw)
    elif excerpt.representation in (INLINE_XBRL_V1, RAW_TEXT_V1):
        source = decode(raw)
    else:
        return False
    window = source[excerpt.char_offset : excerpt.char_offset + excerpt.char_length]
    if excerpt.representation == INLINE_XBRL_V1:
        return normalize_inline_value(window) == excerpt.text
    return window == excerpt.text
