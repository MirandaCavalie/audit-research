"""Filing regime, entity domicile and provider jurisdiction are four things.

Filing a 10-K with the SEC is not a US domicile, and the office that signed an
audit report is not the member firm's legal jurisdiction.
"""

from __future__ import annotations

BERMUDA = "ap-pcaob-1277"   # Ernst & Young Ltd., Hamilton, Bermuda
CAYMAN = "ap-pcaob-5230"    # Deloitte Ltd., Grand Cayman
US = "ap-pcaob-185"         # KPMG LLP, New York


def _providers(directory):
    return {item["audit_provider_id"]: item for item in directory["audit_providers"]}


def test_no_provider_inherits_a_jurisdiction_from_the_brief(n10_directory) -> None:
    for provider in n10_directory["audit_providers"]:
        assert provider["audit_provider_jurisdiction"] == "unknown"
        assert provider["jurisdiction_basis"] == "no_independent_source_consulted"
        assert "jurisdictions" not in provider, "the brief's US scope is not the firm's home"
        assert provider["needs_human_review"] is True
        assert (
            "audit_provider_jurisdiction_unknown_no_independent_source"
            in provider["human_review_reasons"]
        )


def test_bermuda_cayman_and_us_offices_are_recorded_but_not_promoted(n10_directory) -> None:
    providers = _providers(n10_directory)
    expectations = {
        BERMUDA: "Hamilton, Bermuda",
        CAYMAN: "Grand Cayman, Cayman Islands",
        US: "New York, New York",
    }
    for provider_id, office in expectations.items():
        provider = providers[provider_id]
        assert office in provider["office_locations"]
        # The office is observed evidence; it does not become a jurisdiction.
        assert provider["audit_provider_jurisdiction"] == "unknown"
        for engagement in provider["engagements"]:
            assert engagement["provider_location"] in provider["office_locations"]


def test_member_firms_of_one_network_across_jurisdictions_stay_separate(n10_directory) -> None:
    providers = _providers(n10_directory)
    assert providers[CAYMAN]["network_ref"] == providers["ap-pcaob-34"]["network_ref"]
    assert providers[CAYMAN]["audit_provider_id"] != providers["ap-pcaob-34"]["audit_provider_id"]
    assert providers[CAYMAN]["legal_name"] != providers["ap-pcaob-34"]["legal_name"]

    assert providers["ap-pcaob-1403"]["network_ref"] == providers["ap-pcaob-238"]["network_ref"]
    assert providers["ap-pcaob-1403"]["audit_provider_id"] != "ap-pcaob-238"


def test_network_mapping_is_curated_unapproved_and_never_qualifying(n10_directory) -> None:
    for provider in n10_directory["audit_providers"]:
        if provider["network_ref"]:
            assert provider["network_mapping_basis"] == "curated"
            assert provider["network_mapping_approved"] is False
            assert "network_mapping_is_curated_and_not_approved" in provider[
                "human_review_reasons"
            ]
        else:
            assert provider["network_mapping_basis"] is None
    # A firm with no network label qualifies exactly like one with a label.
    unlabelled = [
        item
        for item in n10_directory["audit_providers"]
        if item["network_ref"] is None and item["listing_status"] == "qualified"
    ]
    assert unlabelled, "network membership must not be a qualification input"


def test_filing_regime_is_not_a_domicile(n10_directory) -> None:
    for entity in n10_directory["insurance_entities"]:
        assert entity["filing_regime"] == "US_SEC"
        # Bermuda, Cayman and Missouri registrants all file 10-Ks; none of that
        # establishes a domicile country, so it stays unresolved.
        assert entity["entity_domicile_country"] is None
    codes = {
        entity["entity_incorporation_jurisdiction"]
        for entity in n10_directory["insurance_entities"]
    }
    assert codes - {None}, "the raw EDGAR incorporation code is kept as filed"
