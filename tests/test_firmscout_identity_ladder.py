"""Network / member firm / office / individual must never collapse into each other."""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from firm_scout.identity import NetworkRegistry, member_firm_provider_id
from firm_scout.qualify.guard import QualificationGuardError, verify_directory
from firm_scout.records import (
    Affiliation,
    AuditEngagement,
    AuditProvider,
    AuditType,
    EngagementScope,
    FiscalPeriod,
    ListingStatus,
    ProviderRole,
    ProviderType,
    Recency,
    VerificationStatus,
)

NETWORKS = Path(__file__).resolve().parents[1] / "config/networks.yaml"


def _provider(provider_id: str, name: str, **kwargs) -> AuditProvider:
    return AuditProvider(
        audit_provider_id=provider_id,
        provider_type=kwargs.pop("provider_type", ProviderType.FIRM),
        legal_name=name,
        display_name=name,
        listing_status=kwargs.pop("listing_status", ListingStatus.NEEDS_EVIDENCE),
        listing_explanation="test",
        **kwargs,
    )


def _engagement(provider_id: str, entity_id: str, **kwargs) -> AuditEngagement:
    return AuditEngagement(
        audit_engagement_id=kwargs.pop("engagement_id", "eng-test"),
        audit_provider_id=provider_id,
        insurance_entity_id=entity_id,
        audit_type=AuditType.EXTERNAL_FINANCIAL_AUDIT,
        provider_role=ProviderRole.AUDITOR_OF_RECORD,
        engagement_scope=kwargs.pop("scope", EngagementScope.CONSOLIDATED_PARENT),
        provider_location=kwargs.pop("location", "St. Louis, Missouri"),
        fiscal_period=FiscalPeriod(label="FY2025", end=date(2025, 12, 31)),
        engagement_verification_status=kwargs.pop("status", VerificationStatus.NEEDS_EVIDENCE),
        engagement_recency=kwargs.pop("recency", Recency.RECENT),
        currently_engaged=kwargs.pop("currently_engaged", "unknown"),
        currently_engaged_basis="test",
        confidence=0.0,
        as_of=date(2026, 8, 21),
        stated_at=datetime(2026, 2, 20, tzinfo=UTC),
        explanation="test",
        run_id="firmscout-run-test",
        **kwargs,
    )


def test_network_is_never_a_party_to_an_engagement() -> None:
    provider = _provider("net-deloitte", "Some network")
    engagement = _engagement("net-deloitte", "ie-x")
    with pytest.raises(QualificationGuardError, match="network is never a party"):
        verify_directory(
            providers=[provider],
            engagements=[engagement],
            claims=[],
            network_ids={"net-deloitte"},
            min_grade="A",
        )


def test_member_firms_of_one_network_are_never_merged() -> None:
    us = member_firm_provider_id("34", "Deloitte & Touche LLP")
    other = member_firm_provider_id("1208", "Deloitte & Touche LLP")
    assert us != other

    registry = NetworkRegistry(NETWORKS)
    # Same name, different firm id -> no network is attributed, never guessed.
    assert registry.network_for("34", "Deloitte & Touche LLP") == "net-deloitte"
    assert registry.network_for("1208", "Deloitte & Touche LLP") is None
    assert registry.network_for("34", "Some Other Firm LLP") is None
    assert registry.network_for(None, "Deloitte & Touche LLP") is None


def test_office_is_an_engagement_attribute_not_a_provider() -> None:
    provider = _provider("ap-pcaob-34", "Deloitte & Touche LLP")
    engagements = [
        _engagement("ap-pcaob-34", "ie-a", engagement_id="eng-a", location="St. Louis, Missouri"),
        _engagement("ap-pcaob-34", "ie-b", engagement_id="eng-b", location="New York, New York"),
    ]
    provider_ids = {item.audit_provider_id for item in engagements}
    assert provider_ids == {provider.audit_provider_id}
    assert {item.provider_location for item in engagements} == {
        "St. Louis, Missouri",
        "New York, New York",
    }


def test_individual_is_a_separate_provider_with_a_dated_affiliation() -> None:
    firm = _provider("ap-pcaob-34", "Deloitte & Touche LLP")
    individual = _provider(
        "ap-pcaob-34-partner",
        "A Named Partner",
        provider_type=ProviderType.INDIVIDUAL,
        affiliations=[
            Affiliation(
                firm_provider_id="ap-pcaob-34",
                role=ProviderRole.ENGAGEMENT_PARTNER,
                effective_from=date(2023, 1, 1),
                effective_until=None,
            )
        ],
    )
    assert individual.audit_provider_id != firm.audit_provider_id
    assert individual.affiliations[0].effective_from == date(2023, 1, 1)
    verify_directory(
        providers=[firm, individual], engagements=[], claims=[], network_ids=set(), min_grade="A"
    )

    orphan = _provider(
        "ap-orphan",
        "Unattached Individual",
        provider_type=ProviderType.INDIVIDUAL,
        affiliations=[
            Affiliation(firm_provider_id="ap-missing", role=ProviderRole.ENGAGEMENT_PARTNER)
        ],
    )
    with pytest.raises(QualificationGuardError, match="non-firm provider"):
        verify_directory(
            providers=[firm, orphan], engagements=[], claims=[], network_ids=set(), min_grade="A"
        )


def test_engagement_scope_is_required() -> None:
    with pytest.raises(Exception) as error:
        AuditEngagement(
            audit_engagement_id="eng-x",
            audit_provider_id="ap-pcaob-34",
            insurance_entity_id="ie-x",
            audit_type=AuditType.EXTERNAL_FINANCIAL_AUDIT,
            provider_role=ProviderRole.AUDITOR_OF_RECORD,
            fiscal_period=FiscalPeriod(label="FY2025"),
            engagement_verification_status=VerificationStatus.VERIFIED,
            engagement_recency=Recency.RECENT,
            currently_engaged="unknown",
            currently_engaged_basis="test",
            confidence=1.0,
            as_of=date(2026, 8, 21),
            explanation="test",
            run_id="firmscout-run-test",
        )
    assert "engagement_scope" in str(error.value)
