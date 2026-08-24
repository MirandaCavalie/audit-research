"""Deterministic 10-K section spans.

Classifying a business from the first "reinsur" in the whole filing reads Risk
Factors and recoverables notes as if they described the business. They do not:
they describe reinsurance the registrant BUYS. So classification searches
sections in priority order, and anything found outside them is flagged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class Section:
    section_id: str
    start: int
    end: int
    out_of_section: bool

    @property
    def length(self) -> int:
        return self.end - self.start


def find_sections(text: str, specs: list[dict[str, Any]]) -> list[Section]:
    """Candidate spans in configured priority order. Always ends with a fallback."""
    sections: list[Section] = []
    for spec in specs:
        if spec.get("whole_document"):
            sections.append(Section(spec["id"], 0, len(text), bool(spec.get("out_of_section"))))
            continue
        found = _spans_for(text, spec)
        if found:
            sections.append(found)
    return sections


def _spans_for(text: str, spec: dict[str, Any]) -> Section | None:
    start_pattern = re.compile(spec["start"], re.IGNORECASE)
    end_pattern = re.compile(spec["end"], re.IGNORECASE) if spec.get("end") else None
    minimum = int(spec.get("min_length", 0))
    window = int(spec.get("window", 0))
    for match in start_pattern.finditer(text):
        start = match.end()
        if end_pattern is not None:
            end_match = end_pattern.search(text, start)
            if end_match is None:
                continue
            end = end_match.start()
        else:
            end = min(len(text), start + window) if window else len(text)
        if end - start >= minimum:
            # First span that is long enough: a table-of-contents hit is a few
            # dozen characters and never clears the floor.
            return Section(spec["id"], start, end, bool(spec.get("out_of_section")))
    return None
