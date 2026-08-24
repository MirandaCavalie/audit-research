"""Deterministic extraction of facts from archived SEC documents.

Every extracted fact carries a verbatim excerpt and a locator that can be
replayed against the archived bytes (see firm_scout.text.verify_excerpt). No
LLM is involved: an unmatched rule yields no fact, and no fact means
needs_evidence — never an inferred value.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Any

import yaml

from firm_scout.text import (
    INLINE_XBRL_V1,
    NORMALIZED_TEXT_V1,
    RAW_TEXT_V1,
    Excerpt,
    decode,
    normalize_inline_value,
    normalize_text_v1,
)


@dataclass(frozen=True)
class ExtractedFact:
    rule_id: str
    subject: str
    statement: str
    value: Any
    grade: str
    excerpt: Excerpt
    source_id: str
    groups: dict[str, str]
    extraction_confidence: float = 1.0


class ExtractionRules:
    def __init__(self, path: Path):
        payload = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.version = str(payload["version"])
        self.rules: list[dict[str, Any]] = payload["rules"]
        self.rules_hash = sha256(path.read_bytes()).hexdigest()

    def for_source(self, source: str) -> list[dict[str, Any]]:
        return [rule for rule in self.rules if rule["source"] == source]

    def by_id(self, rule_id: str) -> dict[str, Any]:
        return next(rule for rule in self.rules if rule["id"] == rule_id)


def _statement(rule: dict[str, Any], value: Any) -> str:
    return f"{rule.get('statement', rule['id'])} Value: {value}"


def apply_rule(
    rule: dict[str, Any], raw: bytes, source_id: str, template: dict[str, str] | None = None
) -> ExtractedFact | None:
    kind = rule["kind"]
    if kind == "json_field":
        return _json_field(rule, raw, source_id)
    if kind == "inline_xbrl":
        return _inline_xbrl(rule, raw, source_id)
    if kind == "regex":
        return _regex(rule, raw, source_id, template or {})
    raise ValueError(f"unsupported extraction rule kind: {kind}")


def _json_field(rule: dict[str, Any], raw: bytes, source_id: str) -> ExtractedFact | None:
    text = decode(raw)
    key = re.escape(rule["key"])
    pattern = re.compile(
        r'"' + key + r'"\s*:\s*("(?:[^"\\]|\\.)*"|-?\d+(?:\.\d+)?|null)'
    )
    match = pattern.search(text)
    if match is None:
        return None
    value = json.loads(match.group(1))
    excerpt = Excerpt(
        text=match.group(0),
        representation=RAW_TEXT_V1,
        char_offset=match.start(),
        char_length=len(match.group(0)),
        detail={"json_key": rule["key"], "rule_id": rule["id"]},
    )
    return ExtractedFact(
        rule_id=rule["id"],
        subject=rule["subject"],
        statement=_statement(rule, value),
        value=value,
        grade=rule["grade"],
        excerpt=excerpt,
        source_id=source_id,
        groups={},
        extraction_confidence=float(rule.get("extraction_confidence", 1.0)),
    )


def _inline_xbrl(rule: dict[str, Any], raw: bytes, source_id: str) -> ExtractedFact | None:
    text = decode(raw)
    tag = re.escape(rule["tag"])
    pattern = re.compile(
        r'<ix:non(?:Numeric|Fraction)[^>]*name="' + tag + r'"[^>]*>(.*?)'
        r"</ix:non(?:Numeric|Fraction)>",
        re.S,
    )
    match = pattern.search(text)
    if match is None:
        return None
    value = normalize_inline_value(match.group(1))
    if not value:
        return None
    excerpt = Excerpt(
        text=value,
        representation=INLINE_XBRL_V1,
        char_offset=match.start(1),
        char_length=len(match.group(1)),
        detail={"xbrl_tag": rule["tag"], "rule_id": rule["id"]},
    )
    return ExtractedFact(
        rule_id=rule["id"],
        subject=rule["subject"],
        statement=_statement(rule, value),
        value=value,
        grade=rule["grade"],
        excerpt=excerpt,
        source_id=source_id,
        groups={},
        extraction_confidence=float(rule.get("extraction_confidence", 1.0)),
    )


def _regex(
    rule: dict[str, Any], raw: bytes, source_id: str, template: dict[str, str]
) -> ExtractedFact | None:
    text = normalize_text_v1(raw)
    expression = " ".join(rule["pattern"].split())
    for field in rule.get("template_fields", []):
        if field not in template:
            return None
        expression = expression.replace("{" + field + "}", re.escape(template[field]))
    match = re.search(expression, text, re.IGNORECASE)
    if match is None:
        return None
    excerpt = Excerpt(
        text=match.group(0),
        representation=NORMALIZED_TEXT_V1,
        char_offset=match.start(),
        char_length=len(match.group(0)),
        detail={"rule_id": rule["id"]},
    )
    groups = {key: value for key, value in (match.groupdict() or {}).items() if value}
    return ExtractedFact(
        rule_id=rule["id"],
        subject=rule["subject"],
        statement=_statement(rule, match.group(0)),
        value=match.group(0),
        grade=rule["grade"],
        excerpt=excerpt,
        source_id=source_id,
        groups=groups,
        extraction_confidence=float(rule.get("extraction_confidence", 1.0)),
    )
