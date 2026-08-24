"""The directory artifact — the run's answer, assembled from records only."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from firm_scout.brief import Brief
from firm_scout.evidence.models import EvidenceClaim
from firm_scout.records import (
    AuditEngagement,
    AuditProvider,
    InsuranceEntity,
    ListingStatus,
)


def build_directory(
    *,
    brief: Brief,
    brief_hash: str,
    run_id: str,
    as_of: date,
    methodology_release_id: str,
    entities: list[InsuranceEntity],
    providers: list[AuditProvider],
    engagements: list[AuditEngagement],
    networks: list[dict[str, Any]],
    claims: list[EvidenceClaim],
    ledger: Any,
    generated_at: datetime,
    metrics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    claim_by_id = {claim.claim_id: claim for claim in claims}
    engagements_by_provider: dict[str, list[AuditEngagement]] = {}
    for engagement in engagements:
        engagements_by_provider.setdefault(engagement.audit_provider_id, []).append(engagement)

    grade_histogram: dict[str, int] = {"A": 0, "B": 0, "C": 0, "D": 0}
    for claim in claims:
        grade_histogram[claim.grade.value] += 1

    status_counts = {status.value: 0 for status in ListingStatus}
    for provider in providers:
        status_counts[provider.listing_status.value] += 1

    return {
        "schema_version": "1.0",
        "run_id": run_id,
        "brief_id": brief.brief_id,
        "brief_hash": brief_hash,
        "methodology_release_id": methodology_release_id,
        "as_of": as_of.isoformat(),
        "generated_at": generated_at.isoformat(),
        "scope": {
            "jurisdictions": brief.jurisdictions,
            "client_types": brief.client_types,
            "audit_types": brief.audit_types,
            "inclusion_floor": brief.inclusion_floor.model_dump(mode="json"),
            "discovery_mode": brief.discovery.get("mode", "entity_first_document_traversal"),
            "fan_out": False,
        },
        "provider_networks": networks,
        "insurance_entities": [item.model_dump(mode="json") for item in entities],
        "audit_providers": [
            {
                **provider.model_dump(mode="json"),
                "engagements": [
                    _engagement_view(item, claim_by_id)
                    for item in engagements_by_provider.get(provider.audit_provider_id, [])
                ],
            }
            for provider in providers
        ],
        "coverage": {
            "documents_archived": len(ledger.documents),
            "claims_total": len(claims),
            "claims_by_grade": grade_histogram,
            "insurance_entities": len(entities),
            "audit_providers": len(providers),
            "audit_engagements": len(engagements),
            "providers_by_status": status_counts,
            "unretrievable_sources": len(ledger.unretrievable),
        },
        "metrics": metrics or {},
        "unretrievable_sources": ledger.unretrievable,
        "entity_failures": list(getattr(ledger, "entity_failures", [])),
    }


def _engagement_view(
    engagement: AuditEngagement, claim_by_id: dict[str, EvidenceClaim]
) -> dict[str, Any]:
    record = engagement.model_dump(mode="json")
    record.pop("run_id", None)
    record.pop("created_at", None)
    record["evidence"] = [
        _evidence_view(claim_by_id[claim_id])
        for claim_id in engagement.supporting_claim_ids
        if claim_id in claim_by_id
    ]
    return record


def _evidence_view(claim: EvidenceClaim) -> dict[str, Any]:
    return {
        "claim_id": claim.claim_id,
        "subject": claim.subject,
        "grade": claim.grade.value,
        "excerpt": claim.excerpt,
        "locator": claim.locator,
        "source_id": claim.source_id,
        "source_url": str(claim.source_url) if claim.source_url else None,
        "source_publisher": claim.source_publisher,
        "published_at": claim.published_at.isoformat() if claim.published_at else None,
        "source_content_hash": claim.source_content_hash,
    }
