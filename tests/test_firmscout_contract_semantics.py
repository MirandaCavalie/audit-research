"""Declared inputs must never masquerade as verified findings."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from firm_scout.brief import load_brief
from firm_scout.qualify.engine import assess_listing, load_controls
from firm_scout.records import (
    AuditEngagement,
    AuditProvider,
    InsuranceEntity,
    ListingStatus,
    ProviderType,
)
from firm_scout_testkit import BRIEF_N10, FIXTURE_DOCUMENTS_N10, PACKAGE_ROOT, run_offline

CONTROLS = load_controls(PACKAGE_ROOT / "config/qualification_controls.yaml")
BRIEF, _ = load_brief(BRIEF_N10)


def _entity(directory, entity_id):
    return next(
        item
        for item in directory["insurance_entities"]
        if item["insurance_entity_id"] == entity_id
    )


def test_declared_entity_type_is_not_a_verified_classification(n10_directory) -> None:
    for entity in n10_directory["insurance_entities"]:
        # The declaration is present, named as input, and never equal by construction
        # to the verified conclusion.
        assert entity["brief_declared_entity_type"] == "reinsurer"
        assert "entity_type" not in entity, "the ambiguous field name is gone"
        assert "jurisdiction" not in entity
        assert entity["business_classification"] in {
            "pure_reinsurer",
            "insurance_and_reinsurance_group",
            "insurance_holding_with_reinsurance_operations",
            "unknown",
        }
    verified = {
        entity["business_classification"]
        for entity in n10_directory["insurance_entities"]
        if entity["verification_status"] == "verified"
    }
    assert verified != {"reinsurer"}, "the verified vocabulary is not the declared one"
    assert len(verified) >= 3, "the filings differentiate what the brief flattened"


def test_markel_has_declared_reinsurer_seed_but_unknown_verified_classification(
    n10_directory,
) -> None:
    markel = _entity(n10_directory, "ie-markel-group")
    assert markel["brief_declared_entity_type"] == "reinsurer"   # input hypothesis
    assert markel["business_classification"] == "unknown"        # verified conclusion
    assert markel["reinsurance_role"] == "unknown"
    assert markel["verification_status"] == "needs_evidence"
    assert "declared as 'reinsurer' in the brief" in markel["verification_explanation"]
    assert "verified classification: unknown" in markel["verification_explanation"]


def test_research_scope_jurisdiction_is_not_entity_domicile(n10_directory) -> None:
    for entity in n10_directory["insurance_entities"]:
        assert entity["research_scope_jurisdiction"] == "US"   # where we looked
        assert entity["filing_regime"] == "US_SEC"             # where the filing lives
        assert entity["entity_domicile_country"] is None       # never inferred
    assert BRIEF.jurisdictions == ["US"]


def test_bermuda_sec_filer_is_not_labeled_us_domiciled(n10_directory) -> None:
    """Everest, RenaissanceRe, SiriusPoint and Hamilton file 10-Ks; none is US-domiciled."""
    offshore = [
        "ie-everest-group",
        "ie-renaissancere",
        "ie-siriuspoint",
        "ie-hamilton-insurance-group",
        "ie-greenlight-re",
        "ie-oxbridge-re",
    ]
    for entity_id in offshore:
        entity = _entity(n10_directory, entity_id)
        assert entity["entity_domicile_country"] is None
        assert entity["research_scope_jurisdiction"] == "US"
        assert entity["filing_regime"] == "US_SEC"
        # The EDGAR incorporation code is kept raw, not resolved into "US".
        assert entity["entity_incorporation_jurisdiction"] != "US"
    # And their auditors' own jurisdiction stays unknown regardless of office.
    for provider in n10_directory["audit_providers"]:
        assert provider["audit_provider_jurisdiction"] == "unknown"


def test_qualification_uses_verified_reinsurance_role_not_declared_type(n10_run) -> None:
    """Same engagements, same brief. Only the client's VERIFIED role differs."""
    engagements = _load_engagements(n10_run.output_dir)
    provider_id = engagements[0].audit_provider_id
    own = [item for item in engagements if item.audit_provider_id == provider_id]
    assert own

    provider = AuditProvider(
        audit_provider_id=provider_id,
        provider_type=ProviderType.FIRM,
        legal_name="Test Firm LLP",
        display_name="Test Firm LLP",
        listing_status=ListingStatus.NEEDS_EVIDENCE,
        listing_explanation="test",
    )

    # The brief declares every seed a reinsurer; that alone must qualify nobody.
    entities = _load_entities(n10_run.output_dir)
    assert all(item.brief_declared_entity_type == "reinsurer" for item in entities)
    declared_only = {
        item.insurance_entity_id: {
            "verification_status": "needs_evidence",
            "reinsurance_role": "unknown",
            "business_classification": "unknown",
        }
        for item in own
    }
    status, explanation, grade = assess_listing(
        controls=CONTROLS, brief=BRIEF, engagements=own, clients=declared_only, provider=provider
    )
    assert status is ListingStatus.NEEDS_EVIDENCE
    assert grade is None
    assert "declared as a reinsurer in the brief does not count" in explanation

    verified_clients = {
        item.insurance_entity_id: {
            "verification_status": "verified",
            "reinsurance_role": "assumes_reinsurance_risk",
            "business_classification": "pure_reinsurer",
        }
        for item in own
    }
    status, _, grade = assess_listing(
        controls=CONTROLS,
        brief=BRIEF,
        engagements=own,
        clients=verified_clients,
        provider=provider,
    )
    assert status is ListingStatus.QUALIFIED
    assert grade == "A"

    # A verified client whose classification is rejected still does not qualify.
    rejected = {
        item.insurance_entity_id: {
            "verification_status": "verified",
            "reinsurance_role": "assumes_reinsurance_risk",
            "business_classification": "unknown",
        }
        for item in own
    }
    status, _, _ = assess_listing(
        controls=CONTROLS, brief=BRIEF, engagements=own, clients=rejected, provider=provider
    )
    assert status is ListingStatus.NEEDS_EVIDENCE


def test_brief_records_the_declaration_as_input(tmp_path: Path) -> None:
    payload = json.loads(BRIEF_N10.read_text())
    for entity in payload["insurance_entities"]:
        assert "brief_declared_entity_type" in entity
        assert "research_scope_jurisdiction" in entity
        assert "entity_type" not in entity
        assert "jurisdiction" not in entity
    with pytest.raises(ValidationError):
        load_brief(_write(tmp_path, payload, legacy=True))


def _write(tmp_path: Path, payload: dict, *, legacy: bool) -> Path:
    if legacy:
        for entity in payload["insurance_entities"]:
            entity["entity_type"] = entity.pop("brief_declared_entity_type")
    path = tmp_path / "brief.json"
    path.write_text(json.dumps(payload))
    return path


def test_offline_run_still_qualifies_seven_firms(tmp_path: Path) -> None:
    result = run_offline(
        tmp_path / "run",
        run_id="firmscout-run-contract-semantics",
        brief_path=BRIEF_N10,
        fixture_dir=FIXTURE_DOCUMENTS_N10,
    )
    assert result.directory["coverage"]["providers_by_status"]["qualified"] == 7


def _load_engagements(output_dir: Path) -> list[AuditEngagement]:
    return [
        AuditEngagement.model_validate_json(line)
        for line in (output_dir / "audit_engagements.jsonl").read_text().splitlines()
    ]


def _load_entities(output_dir: Path) -> list[InsuranceEntity]:
    return [
        InsuranceEntity.model_validate_json(line)
        for line in (output_dir / "insurance_entities.jsonl").read_text().splitlines()
    ]
