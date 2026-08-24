"""Reinsurance business classification from an archived filing.

A grade A source does not make a semantically wrong claim valid: the excerpt
has to say the entity assumes reinsurance risk. Buying reinsurance, holding
recoverables or naming reinsurers never classifies an entity.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Any

import yaml

from firm_scout.extract.sections import Section, find_sections
from firm_scout.text import NORMALIZED_TEXT_V1, Excerpt, normalize_text_v1

EXCERPT_BEFORE = 120
EXCERPT_AFTER = 220


@dataclass(frozen=True)
class Classification:
    business_classification: str
    reinsurance_role: str
    signal_id: str | None
    section_id: str | None
    excerpt: Excerpt | None
    extraction_confidence: float
    positive_signals: tuple[str, ...] = ()
    negative_signals: tuple[str, ...] = ()
    observed_activities: tuple[str, ...] = ()
    human_review_reasons: tuple[str, ...] = field(default=())

    @property
    def accepted(self) -> bool:
        return self.reinsurance_role == "assumes_reinsurance_risk"

    def basis(self) -> dict[str, Any]:
        return {
            "signal_id": self.signal_id,
            "section_id": self.section_id,
            "extraction_confidence": self.extraction_confidence,
            "positive_signals": list(self.positive_signals),
            "negative_signals": list(self.negative_signals),
            "observed_reinsurance_activities": list(self.observed_activities),
        }


class ClassificationRules:
    def __init__(self, path: Path):
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.version = str(payload["version"])
        self.sections: list[dict[str, Any]] = payload["sections"]
        self.positive: list[dict[str, Any]] = payload["positive_signals"]
        self.negative: list[dict[str, Any]] = payload["negative_signals"]
        self.acceptance: dict[str, Any] = payload["acceptance"]
        self.short_name_blocklist = {
            str(item).casefold() for item in payload.get("entity_short_name_blocklist", [])
        }
        self.rules_hash = sha256(path.read_bytes()).hexdigest()


def entity_short_name(legal_name: str, blocklist: set[str] | None = None) -> str | None:
    """First token of the registrant name, when it is usable as a sentence subject.

    A generic industry word is never usable: it turns textbook definitions into
    apparent self-descriptions.
    """
    token = re.split(r"[\s,]+", legal_name.strip())[0].strip(".,")
    if len(token) < 4 or token.casefold() in (blocklist or set()):
        return None
    return token


def classify(raw: bytes, rules: ClassificationRules, *, legal_name: str) -> Classification:
    text = normalize_text_v1(raw)
    short_name = entity_short_name(legal_name, rules.short_name_blocklist)
    negatives = tuple(
        signal["id"]
        for signal in rules.negative
        if re.search(signal["pattern"], text, re.IGNORECASE)
    )

    for section in find_sections(text, rules.sections):
        hit = _best_signal(text, section, rules, short_name)
        if hit is None:
            continue
        signal, match = hit
        return _build(signal, match, section, text, negatives, rules)

    # No positive signal. Observing ceded reinsurance, recoverables or "our
    # reinsurers" shows the entity BUYS reinsurance; it does not show that it
    # only buys, and it certainly does not rule out assumed operations the
    # scanned sections never mention. Absence stays unknown.
    return Classification(
        business_classification="unknown",
        reinsurance_role="unknown",
        signal_id=None,
        section_id=None,
        excerpt=None,
        extraction_confidence=0.0,
        negative_signals=negatives,
        observed_activities=("purchases_or_cedes_reinsurance",) if negatives else (),
        human_review_reasons=(),
    )


def _best_signal(
    text: str, section: Section, rules: ClassificationRules, short_name: str | None
) -> tuple[dict[str, Any], re.Match[str]] | None:
    """Strongest pattern first (config order), earliest occurrence within it."""
    window = text[section.start : section.end]
    unambiguous_only = _spec_for(rules, section.section_id).get("unambiguous_only", False)
    for signal in rules.positive:
        if unambiguous_only and not signal.get("unambiguous"):
            continue
        pattern = signal["pattern"]
        if "{entity_short_name}" in pattern:
            if not short_name:
                continue
            pattern = pattern.replace("{entity_short_name}", re.escape(short_name))
        match = re.search(pattern, window)
        if match is not None:
            return signal, match
    return None


def _spec_for(rules: ClassificationRules, section_id: str) -> dict[str, Any]:
    return next(spec for spec in rules.sections if spec["id"] == section_id)


def _build(
    signal: dict[str, Any],
    match: re.Match[str],
    section: Section,
    text: str,
    negatives: tuple[str, ...],
    rules: ClassificationRules,
) -> Classification:
    absolute = section.start + match.start()
    start = max(0, absolute - EXCERPT_BEFORE)
    end = min(len(text), section.start + match.end() + EXCERPT_AFTER)
    excerpt_text = text[start:end]
    scope = match.groupdict().get("scope") or match.group(0)

    classification = signal["classification"]
    mixed_pattern = signal.get("mixed_if_scope_matches")
    if mixed_pattern and re.search(mixed_pattern, scope, re.IGNORECASE):
        classification = "insurance_and_reinsurance_group"

    confidence = float(signal["extraction_confidence"])
    reasons: list[str] = []
    if section.out_of_section:
        confidence = round(confidence * 0.8, 4)
        reasons.append("classified_outside_item_1_and_segment_sections")
    if signal.get("always_needs_human_review"):
        reasons.append("classification_rests_on_an_assumed_reinsurance_line_item")
    excerpt_negatives = [
        item["id"]
        for item in rules.negative
        if re.search(item["pattern"], excerpt_text, re.IGNORECASE)
    ]
    if excerpt_negatives:
        reasons.append("excerpt_mixes_positive_and_negative_reinsurance_language")
    floor = rules.acceptance.get("human_review_when", {}).get("extraction_confidence_below")
    if floor is not None and confidence < float(floor):
        reasons.append("classification_extraction_confidence_below_threshold")

    observed = ["assumes_reinsurance_risk"]
    if negatives:
        observed.append("purchases_or_cedes_reinsurance")
    return Classification(
        business_classification=classification,
        reinsurance_role=signal["role"],
        observed_activities=tuple(sorted(observed)),
        signal_id=signal["id"],
        section_id=section.section_id,
        excerpt=Excerpt(
            text=excerpt_text,
            representation=NORMALIZED_TEXT_V1,
            char_offset=start,
            char_length=len(excerpt_text),
            detail={
                "rule_id": f"classification:{signal['id']}",
                "section_id": section.section_id,
                "matched_scope": scope,
            },
        ),
        extraction_confidence=confidence,
        positive_signals=(signal["id"],),
        negative_signals=negatives,
        human_review_reasons=tuple(reasons),
    )
