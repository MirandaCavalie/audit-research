"""Turning extracted facts into EvidenceClaims.

`EvidenceClaim.subject` is free text, so a dotted fact path fits, and the
grade, dates and hashes already carry the provenance a claim needs.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from hashlib import sha256
from typing import Any

from firm_scout.documents import SourceDocumentRecord
from firm_scout.evidence.models import EvidenceClaim, Grade, content_hash
from firm_scout.extract.rules import ExtractedFact


def claim_id_for(fact: ExtractedFact) -> str:
    """Deterministic id: same documents and rules produce the same claim ids."""
    digest = sha256(
        "\x1f".join(
            [fact.subject, fact.rule_id, fact.source_id, fact.excerpt.text]
        ).encode("utf-8")
    ).hexdigest()
    return f"claim-{digest[:16]}"


def build_claim(
    fact: ExtractedFact,
    document: SourceDocumentRecord,
    *,
    run_id: str,
    methodology_release_id: str,
    effective_from: date | None = None,
    effective_until: date | None = None,
    value: Any | None = None,
) -> EvidenceClaim:
    published_at = _as_date(document.published_at)
    return EvidenceClaim(
        claim_id=claim_id_for(fact),
        claim_type="evidence",
        statement=fact.statement,
        subject=fact.subject,
        run_id=run_id,
        methodology_release_id=methodology_release_id,
        source_id=document.source_id,
        source_url=document.url,
        source_publisher=document.publisher,
        excerpt=fact.excerpt.text,
        locator=fact.excerpt.locator(),
        confidence=fact.extraction_confidence,
        grade=Grade(fact.grade),
        published_at=published_at,
        stated_at=(
            datetime.combine(published_at, datetime.min.time(), tzinfo=UTC)
            if published_at
            else None
        ),
        effective_from=effective_from,
        effective_until=effective_until,
        content_hash=content_hash(fact.statement, fact.excerpt.text, document.source_id),
        source_content_hash=document.content_sha256,
        value=value if value is not None else fact.value,
    )


def semantic_claim_record(claim: EvidenceClaim) -> dict[str, Any]:
    """Claim minus the per-run bookkeeping, for reproducibility comparisons."""
    record = claim.evaluation_record()
    for volatile in ("run_id", "created_at"):
        record.pop(volatile, None)
    return record


def _as_date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None
