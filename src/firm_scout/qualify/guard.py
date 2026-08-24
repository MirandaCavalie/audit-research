"""Blocking checks. A conclusion without citable evidence fails the run."""

from __future__ import annotations

import json
from typing import Any

from firm_scout.evidence.models import EvidenceClaim
from firm_scout.grades import meets
from firm_scout.records import (
    AuditEngagement,
    AuditProvider,
    ListingStatus,
    ProviderType,
    VerificationStatus,
)

PLACEHOLDER_MARKERS = ("__RESOLVE__", "__DERIVED__", "TBD", "<placeholder>")
CONCLUSIVE = {ListingStatus.QUALIFIED, ListingStatus.HISTORICAL}


class QualificationGuardError(ValueError):
    pass


def verify_directory(
    *,
    providers: list[AuditProvider],
    engagements: list[AuditEngagement],
    claims: list[EvidenceClaim],
    network_ids: set[str],
    min_grade: str,
) -> None:
    claim_by_id = {claim.claim_id: claim for claim in claims}
    failures: list[str] = []

    for provider in providers:
        if provider.listing_status not in CONCLUSIVE:
            continue
        if not provider.supporting_claim_ids:
            failures.append(f"{provider.audit_provider_id}: conclusive listing without claims")
            continue
        for claim_id in provider.supporting_claim_ids:
            claim = claim_by_id.get(claim_id)
            if claim is None:
                failures.append(f"{provider.audit_provider_id}: unknown claim {claim_id}")
                continue
            failures.extend(_claim_defects(provider.audit_provider_id, claim, min_grade))

    for engagement in engagements:
        if engagement.audit_provider_id in network_ids:
            failures.append(
                f"{engagement.audit_engagement_id}: a network is never a party to an engagement"
            )
        if engagement.engagement_verification_status == VerificationStatus.VERIFIED and (
            not engagement.supporting_claim_ids
        ):
            failures.append(f"{engagement.audit_engagement_id}: verified without claims")

    firm_ids = {
        provider.audit_provider_id
        for provider in providers
        if provider.provider_type == ProviderType.FIRM
    }
    for provider in providers:
        for affiliation in provider.affiliations:
            if affiliation.firm_provider_id not in firm_ids:
                failures.append(
                    f"{provider.audit_provider_id}: affiliation points at a non-firm provider"
                )

    if failures:
        raise QualificationGuardError("; ".join(sorted(failures)))


def _claim_defects(owner: str, claim: EvidenceClaim, min_grade: str) -> list[str]:
    defects: list[str] = []
    if not meets(claim.grade, min_grade):
        defects.append(f"{owner}: claim {claim.claim_id} is below grade {min_grade}")
    for field in ("excerpt", "source_url", "source_content_hash"):
        if not getattr(claim, field, None):
            defects.append(f"{owner}: claim {claim.claim_id} has no {field}")
    if not claim.locator:
        defects.append(f"{owner}: claim {claim.claim_id} has no locator")
    return defects


def verify_no_placeholders(payload: Any) -> None:
    text = json.dumps(payload, default=str)
    found = [marker for marker in PLACEHOLDER_MARKERS if marker in text]
    if found:
        raise QualificationGuardError(f"unresolved placeholders in output: {', '.join(found)}")
