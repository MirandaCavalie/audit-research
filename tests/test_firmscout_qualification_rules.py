"""Deterministic qualification: what may and may not become a conclusion."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from firm_scout.brief import load_brief
from firm_scout.evidence.models import EvidenceClaim, Grade, content_hash
from firm_scout.qualify.engine import (
    ClaimIndex,
    assess_currently_engaged,
    assess_engagement_evidence,
    assess_listing,
    assess_recency,
    load_controls,
)
from firm_scout.qualify.guard import QualificationGuardError, verify_directory
from firm_scout.records import (
    AuditEngagement,
    AuditProvider,
    AuditType,
    CurrentlyEngaged,
    EngagementScope,
    ListingStatus,
    ProviderRole,
    ProviderType,
    Recency,
    VerificationStatus,
)
from firm_scout.records import (
    FiscalPeriod as Period,
)

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
CONTROLS = load_controls(PACKAGE_ROOT / "config/qualification_controls.yaml")
BRIEF, _ = load_brief(PACKAGE_ROOT / "config/brief.rga.json")
AS_OF = date(2026, 8, 21)
VERIFIED_REINSURER = {
    "verification_status": "verified",
    "reinsurance_role": "assumes_reinsurance_risk",
    "business_classification": "pure_reinsurer",
}
UNVERIFIED_CLIENT = {
    "verification_status": "needs_evidence",
    "reinsurance_role": "unknown",
    "business_classification": "unknown",
}
REQUIRED = [
    "audit_provider.legal_name",
    "audit_engagement.auditor_of_record",
    "insurance_entity.public_identifier.sec_cik",
    "insurance_entity.business_classification",
]


def _claim(claim_id: str, subject: str, value: object, grade: Grade = Grade.A) -> EvidenceClaim:
    return EvidenceClaim(
        claim_id=claim_id,
        statement=f"{subject} = {value}",
        subject=subject,
        run_id="firmscout-run-test",
        source_id=f"src-{claim_id}",
        source_url="https://www.sec.gov/example",
        source_publisher="EDGAR",
        excerpt=f"verbatim {value}",
        locator={"representation": "normalized_text_v1", "char_offset": 0, "char_length": 1},
        confidence=1.0,
        grade=grade,
        published_at=date(2026, 2, 20),
        stated_at=datetime(2026, 2, 20, tzinfo=UTC),
        content_hash=content_hash(claim_id),
        source_content_hash="a" * 64,
        value=value,
    )


def _full_claim_set(grade: Grade = Grade.A) -> list[EvidenceClaim]:
    return [_claim(f"c-{index}", subject, subject, grade) for index, subject in enumerate(REQUIRED)]


def _engagement(**kwargs) -> AuditEngagement:
    return AuditEngagement(
        audit_engagement_id=kwargs.pop("engagement_id", "eng-test"),
        audit_provider_id="ap-pcaob-34",
        insurance_entity_id=kwargs.pop("entity_id", "ie-rga-inc"),
        audit_type=AuditType.EXTERNAL_FINANCIAL_AUDIT,
        provider_role=ProviderRole.AUDITOR_OF_RECORD,
        engagement_scope=EngagementScope.CONSOLIDATED_PARENT,
        fiscal_period=Period(label="FY2025", end=date(2025, 12, 31)),
        engagement_verification_status=kwargs.pop("status", VerificationStatus.VERIFIED),
        engagement_recency=kwargs.pop("recency", Recency.RECENT),
        currently_engaged=CurrentlyEngaged.UNKNOWN,
        currently_engaged_basis="test",
        evidence_grade=kwargs.pop("grade", Grade.A),
        confidence=1.0,
        as_of=AS_OF,
        explanation="test",
        supporting_claim_ids=kwargs.pop("claims", ["c-0"]),
        rival_claim_ids=kwargs.pop("rivals", []),
        superseded_by_engagement_id=kwargs.pop("superseded_by", None),
        run_id="firmscout-run-test",
        **kwargs,
    )


def _provider(status: ListingStatus = ListingStatus.NEEDS_EVIDENCE, **kwargs) -> AuditProvider:
    return AuditProvider(
        audit_provider_id="ap-pcaob-34",
        provider_type=ProviderType.FIRM,
        legal_name="Test Firm LLP",
        display_name="Test Firm LLP",
        listing_status=status,
        listing_explanation="test",
        **kwargs,
    )


def test_marketing_claim_yields_needs_evidence_never_qualified() -> None:
    marketing = _claim(
        "c-marketing",
        "audit_provider.self_declared_insurance_practice",
        "we serve the insurance industry",
        Grade.C,
    )
    index = ClaimIndex([marketing])
    assessment = assess_engagement_evidence(
        controls=CONTROLS, index=index, audit_type="external_financial_audit"
    )
    assert assessment.verification_status is VerificationStatus.NEEDS_EVIDENCE
    assert set(assessment.missing_subjects) == set(REQUIRED)

    status, explanation, grade = assess_listing(
        controls=CONTROLS,
        brief=BRIEF,
        engagements=[],
        clients={},
        provider=_provider(),
    )
    assert status is ListingStatus.NEEDS_EVIDENCE
    assert grade is None
    assert "not as a negative finding" in explanation


def test_grade_c_evidence_never_reaches_the_grade_a_floor() -> None:
    index = ClaimIndex(_full_claim_set(Grade.C))
    assessment = assess_engagement_evidence(
        controls=CONTROLS, index=index, audit_type="external_financial_audit"
    )
    assert assessment.verification_status is VerificationStatus.NEEDS_EVIDENCE


def test_engagement_grade_is_the_weakest_required_claim() -> None:
    claims = _full_claim_set(Grade.A)
    claims[-1] = _claim("c-weak", REQUIRED[-1], "weak", Grade.B)
    controls = {
        **CONTROLS,
        "engagement_controls": [
            {**CONTROLS["engagement_controls"][0], "min_grade": "B"},
        ],
    }
    assessment = assess_engagement_evidence(
        controls=controls, index=ClaimIndex(claims), audit_type="external_financial_audit"
    )
    assert assessment.verification_status is VerificationStatus.VERIFIED
    assert assessment.evidence_grade == "B"  # weakest, not strongest


def test_absence_of_evidence_never_produces_excluded() -> None:
    status, _, _ = assess_listing(
        controls=CONTROLS, brief=BRIEF, engagements=[], clients={}, provider=_provider()
    )
    assert status is ListingStatus.NEEDS_EVIDENCE

    brief_with_exclusion = BRIEF.model_copy(update={"excluded_provider_ids": ["ap-pcaob-34"]})
    status, explanation, _ = assess_listing(
        controls=CONTROLS,
        brief=brief_with_exclusion,
        engagements=[],
        clients={},
        provider=_provider(),
    )
    assert status is ListingStatus.EXCLUDED
    assert "explicit instruction" in explanation


def test_recent_filing_does_not_imply_currently_engaged() -> None:
    index = ClaimIndex(_full_claim_set())
    recency = assess_recency(
        controls=CONTROLS, brief=BRIEF, stated_at=date(2026, 2, 20), as_of=AS_OF, superseded=False
    )
    assert recency is Recency.RECENT

    state, basis = assess_currently_engaged(
        controls=CONTROLS, index=index, min_grade="A", as_of=AS_OF, superseded=False
    )
    assert state is CurrentlyEngaged.UNKNOWN
    assert "not a continuing appointment" in basis

    # ...and the provider is still qualified on the strength of the engagement.
    status, _, grade = assess_listing(
        controls=CONTROLS,
        brief=BRIEF,
        engagements=[_engagement()],
        clients={"ie-rga-inc": VERIFIED_REINSURER},
        provider=_provider(),
    )
    assert status is ListingStatus.QUALIFIED
    assert grade == "A"


def test_currently_engaged_is_false_only_with_a_positive_basis() -> None:
    state, basis = assess_currently_engaged(
        controls=CONTROLS, index=ClaimIndex([]), min_grade="A", as_of=AS_OF, superseded=True
    )
    assert state is CurrentlyEngaged.FALSE
    assert "different auditor" in basis

    confirmed = _claim(
        "c-confirm", "audit_engagement.current_relationship_confirmed", True, Grade.A
    )
    state, _ = assess_currently_engaged(
        controls=CONTROLS,
        index=ClaimIndex([confirmed]),
        min_grade="A",
        as_of=AS_OF,
        superseded=False,
    )
    assert state is CurrentlyEngaged.TRUE


def test_stale_filing_stays_verified_but_not_recent() -> None:
    recency = assess_recency(
        controls=CONTROLS, brief=BRIEF, stated_at=date(2020, 2, 20), as_of=AS_OF, superseded=False
    )
    assert recency is Recency.STALE
    assert (
        assess_recency(
            controls=CONTROLS, brief=BRIEF, stated_at=None, as_of=AS_OF, superseded=False
        )
        is Recency.UNKNOWN
    )


def test_superseded_engagements_make_the_provider_historical() -> None:
    status, explanation, grade = assess_listing(
        controls=CONTROLS,
        brief=BRIEF,
        engagements=[_engagement(recency=Recency.SUPERSEDED, superseded_by="eng-later")],
        clients={"ie-rga-inc": VERIFIED_REINSURER},
        provider=_provider(),
    )
    assert status is ListingStatus.HISTORICAL
    assert grade == "A"
    assert "superseded" in explanation


def test_rival_primary_sources_produce_conflicting_evidence() -> None:
    claims = _full_claim_set()
    claims.append(_claim("c-rival", "audit_provider.legal_name", "A Different Firm LLP", Grade.A))
    assessment = assess_engagement_evidence(
        controls=CONTROLS, index=ClaimIndex(claims), audit_type="external_financial_audit"
    )
    assert assessment.verification_status is VerificationStatus.CONFLICTING_EVIDENCE
    assert len(assessment.rival_claim_ids) == 2

    status, _, _ = assess_listing(
        controls=CONTROLS,
        brief=BRIEF,
        engagements=[_engagement(rivals=assessment.rival_claim_ids)],
        clients={"ie-rga-inc": VERIFIED_REINSURER},
        provider=_provider(),
    )
    assert status is ListingStatus.CONFLICTING_EVIDENCE


def test_client_without_a_verified_reinsurance_role_does_not_qualify() -> None:
    status, _, _ = assess_listing(
        controls=CONTROLS,
        brief=BRIEF,
        engagements=[_engagement(entity_id="ie-broker")],
        clients={"ie-broker": UNVERIFIED_CLIENT},
        provider=_provider(),
    )
    assert status is ListingStatus.NEEDS_EVIDENCE


def test_guard_blocks_a_qualified_provider_without_grade_a_evidence() -> None:
    weak = _claim("c-weak", "audit_provider.legal_name", "Test Firm LLP", Grade.C)
    provider = _provider(ListingStatus.QUALIFIED, supporting_claim_ids=["c-weak"])
    with pytest.raises(QualificationGuardError, match="below grade A"):
        verify_directory(
            providers=[provider],
            engagements=[],
            claims=[weak],
            network_ids=set(),
            min_grade="A",
        )


def test_guard_blocks_a_qualified_provider_without_any_claim() -> None:
    provider = _provider(ListingStatus.QUALIFIED)
    with pytest.raises(QualificationGuardError, match="without claims"):
        verify_directory(
            providers=[provider], engagements=[], claims=[], network_ids=set(), min_grade="A"
        )
