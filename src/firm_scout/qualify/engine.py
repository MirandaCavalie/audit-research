"""Deterministic qualification. No LLM, no inference from absence."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from typing import Any

import yaml

from firm_scout.brief import Brief
from firm_scout.evidence.models import EvidenceClaim
from firm_scout.grades import meets, weakest_grade
from firm_scout.records import (
    AuditEngagement,
    AuditProvider,
    CurrentlyEngaged,
    ListingStatus,
    Recency,
    VerificationStatus,
)


def load_controls(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def controls_hash(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


class ClaimIndex:
    def __init__(self, claims: list[EvidenceClaim]):
        self.by_subject: dict[str, list[EvidenceClaim]] = defaultdict(list)
        for claim in claims:
            self.by_subject[claim.subject].append(claim)

    def get(self, subject: str, min_grade: str) -> list[EvidenceClaim]:
        return [
            claim for claim in self.by_subject.get(subject, []) if meets(claim.grade, min_grade)
        ]

    def rivals(self, subject: str, min_grade: str) -> list[EvidenceClaim]:
        """Claims of the same subject that disagree on value. Never resolved here."""
        claims = self.get(subject, min_grade)
        values = {_canonical(claim) for claim in claims}
        return claims if len(values) > 1 else []


def _client_is_verified_in_scope(
    client: dict[str, str] | None, rules: dict[str, Any]
) -> bool:
    """Only a client whose own filing established the role counts."""
    if client is None:
        return False
    if client["verification_status"] != rules["client_verification_status"]:
        return False
    if client["reinsurance_role"] != rules["client_reinsurance_role"]:
        return False
    rejected = set(rules.get("client_business_classification_rejected", []))
    return client["business_classification"] not in rejected


def _canonical(claim: EvidenceClaim) -> str:
    return json.dumps(claim.value, sort_keys=True, separators=(",", ":"), default=str)


class EngagementAssessment:
    def __init__(
        self,
        *,
        verification_status: VerificationStatus,
        evidence_grade: str | None,
        supporting_claim_ids: list[str],
        rival_claim_ids: list[str],
        missing_subjects: list[str],
        explanation: str,
    ):
        self.verification_status = verification_status
        self.evidence_grade = evidence_grade
        self.supporting_claim_ids = supporting_claim_ids
        self.rival_claim_ids = rival_claim_ids
        self.missing_subjects = missing_subjects
        self.explanation = explanation


def assess_engagement_evidence(
    *, controls: dict[str, Any], index: ClaimIndex, audit_type: str
) -> EngagementAssessment:
    control = next(
        (item for item in controls["engagement_controls"] if item["audit_type"] == audit_type),
        None,
    )
    if control is None:
        return EngagementAssessment(
            verification_status=VerificationStatus.NEEDS_EVIDENCE,
            evidence_grade=None,
            supporting_claim_ids=[],
            rival_claim_ids=[],
            missing_subjects=[],
            explanation=f"No qualification control is configured for audit type {audit_type}.",
        )

    minimum = control["min_grade"]
    supporting: list[EvidenceClaim] = []
    missing: list[str] = []
    rivals: list[EvidenceClaim] = []
    for subject in control["required_subjects"]:
        claims = index.get(subject, minimum)
        conflicting = index.rivals(subject, minimum)
        if conflicting:
            rivals.extend(conflicting)
            continue
        if not claims:
            missing.append(subject)
            continue
        supporting.extend(claims)

    if rivals:
        return EngagementAssessment(
            verification_status=VerificationStatus.CONFLICTING_EVIDENCE,
            evidence_grade=None,
            supporting_claim_ids=sorted({claim.claim_id for claim in supporting}),
            rival_claim_ids=sorted({claim.claim_id for claim in rivals}),
            missing_subjects=sorted(missing),
            explanation=(
                "Primary sources disagree on a required field; no value was selected."
            ),
        )
    if missing:
        return EngagementAssessment(
            verification_status=VerificationStatus.NEEDS_EVIDENCE,
            evidence_grade=None,
            supporting_claim_ids=sorted({claim.claim_id for claim in supporting}),
            rival_claim_ids=[],
            missing_subjects=sorted(missing),
            explanation=(
                "Required evidence is missing at grade "
                f"{minimum} or better: {', '.join(sorted(missing))}."
            ),
        )
    # The engagement is only as strong as its WEAKEST required claim.
    grade = weakest_grade([claim.grade for claim in supporting])
    return EngagementAssessment(
        verification_status=VerificationStatus.VERIFIED,
        evidence_grade=grade.value,
        supporting_claim_ids=sorted({claim.claim_id for claim in supporting}),
        rival_claim_ids=[],
        missing_subjects=[],
        explanation=(
            "Every required field is supported by a dated primary filing; the engagement "
            f"grade is the weakest required claim ({grade.value})."
        ),
    )


def assess_recency(
    *, controls: dict[str, Any], brief: Brief, stated_at: date | None, as_of: date, superseded: bool
) -> Recency:
    if superseded:
        return Recency.SUPERSEDED
    if stated_at is None:
        return Recency.UNKNOWN
    max_age = int(brief.recency_max_age_days or controls["recency"]["max_age_days"])
    return Recency.RECENT if stated_at >= as_of - timedelta(days=max_age) else Recency.STALE


def assess_currently_engaged(
    *, controls: dict[str, Any], index: ClaimIndex, min_grade: str, as_of: date, superseded: bool
) -> tuple[CurrentlyEngaged, str]:
    """Recency alone can never yield true — that is the whole point of this rule."""
    rules = controls["currently_engaged"]
    if superseded:
        return (
            CurrentlyEngaged.FALSE,
            "A later primary filing names a different auditor for the same registrant.",
        )
    for subject in rules.get("false_requires_any_subject", []):
        if index.get(subject, min_grade):
            return (
                CurrentlyEngaged.FALSE,
                f"A grade {min_grade} claim on '{subject}' states the relationship ended.",
            )
    confirming_subject = rules.get("true_requires_subject")
    if confirming_subject:
        for claim in index.get(confirming_subject, min_grade):
            covers = (claim.effective_from is None or claim.effective_from <= as_of) and (
                claim.effective_until is None or claim.effective_until >= as_of
            )
            if covers:
                return (
                    CurrentlyEngaged.TRUE,
                    f"Claim {claim.claim_id} states the relationship holds at the as_of date.",
                )
    return (
        CurrentlyEngaged.UNKNOWN,
        (
            "No source states the relationship at the as_of date. A recent filing evidences "
            "the audit of a completed fiscal period, not a continuing appointment."
        ),
    )


def assess_listing(
    *,
    controls: dict[str, Any],
    brief: Brief,
    engagements: list[AuditEngagement],
    clients: dict[str, dict[str, str]],
    provider: AuditProvider,
) -> tuple[ListingStatus, str, str | None]:
    """`clients` carries each entity's VERIFIED classification, never the brief's label."""
    rules = controls["listing"]["qualified_requires"]
    minimum = str(rules["min_evidence_grade"])

    if (
        provider.audit_provider_id in brief.excluded_provider_ids
        or provider.legal_name in brief.excluded_provider_names
    ):
        return (
            ListingStatus.EXCLUDED,
            "The brief excludes this provider by explicit instruction.",
            None,
        )

    if any(item.rival_claim_ids for item in engagements):
        return (
            ListingStatus.CONFLICTING_EVIDENCE,
            "Rival primary sources remain unresolved on a required field.",
            None,
        )

    verified = [
        item
        for item in engagements
        if item.engagement_verification_status == VerificationStatus.VERIFIED
        and item.evidence_grade is not None
        and meets(item.evidence_grade, minimum)
        and _client_is_verified_in_scope(clients.get(item.insurance_entity_id), rules)
    ]
    if not verified:
        return (
            ListingStatus.NEEDS_EVIDENCE,
            (
                "No engagement with a VERIFIED in-scope insurance entity reaches grade "
                f"{minimum} yet. A seed declared as a reinsurer in the brief does not "
                "count until its own filing establishes that it assumes reinsurance "
                "risk. Absence of evidence is recorded as missing evidence, not as a "
                "negative finding."
            ),
            None,
        )

    grade = weakest_grade([item.evidence_grade for item in verified if item.evidence_grade])
    live = [item for item in verified if item.engagement_recency != Recency.SUPERSEDED]
    if not live:
        return (
            ListingStatus.HISTORICAL,
            "Every verified engagement has been superseded by a later primary filing.",
            grade.value,
        )
    entity_names = ", ".join(sorted({item.insurance_entity_id for item in live}))
    return (
        ListingStatus.QUALIFIED,
        (
            f"Verified grade {grade.value} engagement with verified in-scope entity "
            f"{entity_names}, evidenced by a dated primary filing. Whether the appointment "
            "continues today is reported separately as currently_engaged."
        ),
        grade.value,
    )
