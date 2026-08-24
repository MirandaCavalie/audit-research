"""Adversarial classification tests built from the excerpts that fooled v1.

Every string below is verbatim from a real 10-K in the fixture set. The first
four were accepted as evidence of a reinsurance business and should not have
been: they describe reinsurance the registrant BUYS.
"""

from __future__ import annotations

import pytest

from firm_scout.extract.classify import ClassificationRules, classify, entity_short_name
from firm_scout_testkit import PACKAGE_ROOT

RULES = ClassificationRules(PACKAGE_ROOT / "config/classification_rules.yaml")

# --- verbatim from the fixture filings ------------------------------------

MARKEL_RECOVERABLES = (
    "the aggregate amount of $7.1 billion, collateralizing $14.6 billion in reinsurance "
    "recoverables. The remaining unsecured reinsurance recoverables are ceded to highly "
    "rated, well capitalized reinsurers. Our reinsurance recoverables are based on "
    "estimates, and our actual liabilities may exceed the amount we are able to recover "
    "from our reinsurers or any collateral securing the reinsurance recoverables."
)
ARCH_PURCHASED = (
    "or retrocessional protections purchased by us are exhausted or are otherwise "
    "unavailable for any reason. In certain instances, we also require collateral to "
    "mitigate our credit risk to our reinsurers or retrocessionaires. We are at risk that "
    "losses could exceed the collateral we have obtained."
)
WRB_COVERAGE = (
    "Under risk attaching treaties, all claims from policies incepting during the period "
    "of the reinsurance contract are covered even if they occur after the expiration date "
    "of the reinsurance contract. If the Company is unable to renew or replace its "
    "existing reinsurance coverage, profitability may be adversely affected."
)
OUR_REINSURERS = (
    "We monitor the financial condition of our reinsurers and do not believe that we are "
    "exposed to any material credit risk through our ceded reinsurance arrangements."
)
RGA_DEFINITION = (
    "Reinsurance is an arrangement under which an insurance company, the reinsurer, "
    "agrees to indemnify another insurance company, the ceding company, for all or a "
    "portion of the insurance risks underwritten by the ceding company."
)

GREENLIGHT_POSITIVE = (
    "Company Overview Established in 2004, we are a global specialty property and casualty "
    "reinsurer headquartered in the Cayman Islands and listed on NASDAQ."
)
RGA_POSITIVE = (
    "The Company is a leading global provider of traditional life and health, and "
    "asset-intensive reinsurance, with operations in the United States and internationally."
)
RENRE_POSITIVE = (
    "OVERVIEW RenaissanceRe is a global provider of reinsurance and insurance. We provide "
    "property, casualty and specialty reinsurance to customers."
)
EVEREST_POSITIVE = (
    "The Company. Everest is a Bermuda-based reinsurance and insurance organization."
)
ARCH_UNITS_POSITIVE = (
    "The reinsurance segment consists of our reinsurance underwriting units which offer "
    "specialty product lines on a worldwide basis."
)
ASSUMED_PREMIUMS_POSITIVE = (
    "Premiums earned on assumed reinsurance business were $412 million for the year."
)

FILLER = (
    "The information set forth in this report should be read together with the audited "
    "financial statements and the accompanying notes included elsewhere herein. Amounts "
    "are stated in millions of dollars unless otherwise indicated. "
)


def filing(body: str, *, name: str = "Example Holdings Ltd.") -> bytes:
    """A minimal filing whose Item 1 section is long enough to be a real span."""
    padding = FILLER * 30
    document = (
        f"<html><body><p>TABLE OF CONTENTS Item 1. Business 1 Item 1A. Risk Factors 20</p>"
        f"<p>ITEM 1. BUSINESS</p><p>{body}</p><p>{padding}</p>"
        f"<p>ITEM 1A. RISK FACTORS</p><p>{padding}</p></body></html>"
    )
    return document.encode("utf-8")


def classify_body(body: str, name: str = "Example Holdings Ltd."):
    return classify(filing(body), RULES, legal_name=name)


# --- negatives -------------------------------------------------------------


@pytest.mark.parametrize(
    ("label", "body"),
    [
        ("markel_recoverables", MARKEL_RECOVERABLES),
        ("arch_purchased_protection", ARCH_PURCHASED),
        ("wrb_coverage_renewal", WRB_COVERAGE),
        ("our_reinsurers", OUR_REINSURERS),
    ],
)
def test_ceded_language_never_proves_assumed_reinsurance_risk(label: str, body: str) -> None:
    result = classify_body(body)
    assert result.reinsurance_role != "assumes_reinsurance_risk", label
    assert result.business_classification == "unknown", label
    assert not result.accepted
    assert result.negative_signals, "the counter-signal must be recorded, not silently dropped"


def test_reinsurance_recoverables_do_not_classify_as_reinsurer() -> None:
    result = classify_body(MARKEL_RECOVERABLES)
    assert result.business_classification == "unknown"
    assert result.reinsurance_role == "unknown"
    assert "reinsurance_recoverables" in result.negative_signals
    assert result.signal_id is None


def test_negative_signals_do_not_prove_cedent_only() -> None:
    """Buying reinsurance is observable. "Only buys" is a conclusion, not an observation."""
    for body in (MARKEL_RECOVERABLES, ARCH_PURCHASED, WRB_COVERAGE, OUR_REINSURERS):
        result = classify_body(body)
        assert result.business_classification != "cedent_only"
        assert result.reinsurance_role != "purchases_or_cedes_reinsurance_only"
        # The scanned sections simply never said whether the entity assumes risk.
        assert result.business_classification == "unknown"
        assert result.reinsurance_role == "unknown"


def test_no_positive_signal_keeps_business_classification_unknown() -> None:
    neutral = "The Company operates through its subsidiaries in several jurisdictions."
    result = classify_body(neutral)
    assert result.business_classification == "unknown"
    assert result.reinsurance_role == "unknown"
    assert result.negative_signals == ()
    assert result.observed_activities == ()


def test_observed_ceding_activity_is_recorded_without_exclusive_role() -> None:
    result = classify_body(MARKEL_RECOVERABLES)
    assert result.observed_activities == ("purchases_or_cedes_reinsurance",)
    assert "purchases_or_cedes_reinsurance" in result.basis()[
        "observed_reinsurance_activities"
    ]
    assert result.basis()["negative_signals"]
    # Observation recorded, conclusion withheld.
    assert result.business_classification == "unknown"

    positive = classify_body(GREENLIGHT_POSITIVE)
    assert positive.observed_activities == ("assumes_reinsurance_risk",)


def test_ceded_reinsurance_does_not_classify_as_reinsurer() -> None:
    result = classify_body(ARCH_PURCHASED)
    assert result.business_classification == "unknown"
    assert result.observed_activities == ("purchases_or_cedes_reinsurance",)
    assert result.excerpt is None, "no positive excerpt may be minted from ceded language"


def test_a_textbook_definition_is_not_a_self_description() -> None:
    """'Reinsurance Group of America' must not make 'Reinsurance is an ...' a claim."""
    assert (
        entity_short_name(
            "Reinsurance Group of America, Incorporated", RULES.short_name_blocklist
        )
        is None
    )
    result = classify_body(RGA_DEFINITION, name="Reinsurance Group of America, Incorporated")
    assert result.reinsurance_role != "assumes_reinsurance_risk"


def test_grade_a_source_does_not_make_semantically_wrong_claim_valid(n10_directory) -> None:
    """The SEC filing is grade A; the reading of it still has to be right."""
    markel = next(
        item
        for item in n10_directory["insurance_entities"]
        if item["insurance_entity_id"] == "ie-markel-group"
    )
    assert markel["business_classification"] == "unknown"
    assert markel["reinsurance_role"] == "unknown"
    assert markel["verification_status"] == "needs_evidence"
    assert "assumes reinsurance risk" in markel["verification_explanation"]
    # Missing evidence, never an exclusion.
    assert n10_directory["coverage"]["providers_by_status"]["excluded"] == 0
    # And no engagement was minted from that filing.
    engagements = [
        engagement
        for provider in n10_directory["audit_providers"]
        for engagement in provider["engagements"]
    ]
    assert all(item["insurance_entity_id"] != "ie-markel-group" for item in engagements)


# --- positives -------------------------------------------------------------


def test_self_described_reinsurer_is_a_pure_reinsurer() -> None:
    result = classify_body(GREENLIGHT_POSITIVE)
    assert result.business_classification == "pure_reinsurer"
    assert result.reinsurance_role == "assumes_reinsurance_risk"
    assert result.section_id == "item_1_business"
    assert result.extraction_confidence >= 0.9


def test_provider_of_reinsurance_only_is_a_pure_reinsurer() -> None:
    result = classify_body(RGA_POSITIVE)
    assert result.business_classification == "pure_reinsurer"
    assert "reinsurance" in (result.excerpt.text if result.excerpt else "")


def test_mixed_insurance_reinsurance_group_is_not_pure_reinsurer() -> None:
    for body in (RENRE_POSITIVE, EVEREST_POSITIVE):
        result = classify_body(body, name="RenaissanceRe Holdings Ltd.")
        assert result.reinsurance_role == "assumes_reinsurance_risk"
        assert result.business_classification == "insurance_and_reinsurance_group"
        assert result.business_classification != "pure_reinsurer"


def test_reinsurance_underwriting_units_are_reinsurance_operations() -> None:
    result = classify_body(ARCH_UNITS_POSITIVE)
    assert result.reinsurance_role == "assumes_reinsurance_risk"
    assert result.business_classification == "insurance_holding_with_reinsurance_operations"


def test_assumed_reinsurance_supports_reinsurance_operations() -> None:
    result = classify_body(ASSUMED_PREMIUMS_POSITIVE)
    assert result.reinsurance_role == "assumes_reinsurance_risk"
    assert result.business_classification == "insurance_holding_with_reinsurance_operations"
    # A premium line item is not a business description; a human has to look.
    assert (
        "classification_rests_on_an_assumed_reinsurance_line_item"
        in result.human_review_reasons
    )


def test_extraction_confidence_is_separate_from_source_grade() -> None:
    strong = classify_body(GREENLIGHT_POSITIVE)
    weak = classify_body(ASSUMED_PREMIUMS_POSITIVE)
    assert strong.extraction_confidence > weak.extraction_confidence
    assert weak.human_review_reasons


def test_risk_factor_language_outside_a_section_cannot_use_weak_patterns() -> None:
    """Outside Item 1 / segment information only self-descriptions may match."""
    document = (
        f"<html><body><p>{FILLER * 5}</p>"
        "<p>Our reinsurance business is significant.</p></body></html>"
    )
    result = classify(document.encode("utf-8"), RULES, legal_name="Example Holdings Ltd.")
    assert result.reinsurance_role != "assumes_reinsurance_risk"

    unambiguous = (
        f"<html><body><p>{FILLER * 5}</p>"
        "<p>We are a global specialty property and casualty reinsurer.</p></body></html>"
    )
    outside = classify(unambiguous.encode("utf-8"), RULES, legal_name="Example Holdings Ltd.")
    assert outside.reinsurance_role == "assumes_reinsurance_risk"
    assert outside.section_id == "whole_document"
    assert "classified_outside_item_1_and_segment_sections" in outside.human_review_reasons
    assert outside.extraction_confidence < 0.95


def test_markel_remains_needs_evidence_without_negative_conclusion(n10_directory) -> None:
    """The one unverified seed must read as "not established", not as "not a reinsurer"."""
    markel = next(
        item
        for item in n10_directory["insurance_entities"]
        if item["insurance_entity_id"] == "ie-markel-group"
    )
    assert markel["verification_status"] == "needs_evidence"
    assert markel["business_classification"] == "unknown"
    assert markel["reinsurance_role"] == "unknown"
    assert markel["observed_reinsurance_activities"] == ["purchases_or_cedes_reinsurance"]
    assert markel["classification_basis"]["negative_signals"]
    assert markel["classification_basis"]["signal_id"] is None
    assert "not as a statement that the entity fails to qualify" in (
        markel["verification_explanation"]
    )
    # No engagement, no exclusion, and the other nine seeds are untouched.
    engagements = [
        engagement
        for provider in n10_directory["audit_providers"]
        for engagement in provider["engagements"]
    ]
    assert all(item["insurance_entity_id"] != "ie-markel-group" for item in engagements)
    assert n10_directory["coverage"]["providers_by_status"]["excluded"] == 0
    assert n10_directory["metrics"]["entities_verified"] == 9
    assert n10_directory["metrics"]["unique_audit_providers"] == 7
