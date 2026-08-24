"""Deduplication exercised against ten real reinsurance filings."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from firm_scout_testkit import BRIEF_N10, FIXTURE_DOCUMENTS_N10, run_offline

# Pinned from the live run; the offline fixture must reproduce it exactly.
EXPECTED_DIGEST = "6b65bb7e05306de9b0bf1e88e65c2dbd513f64ebf4b1f9a615e78cd53ccbb701"


def _providers(run):
    return {item["audit_provider_id"]: item for item in run.directory["audit_providers"]}


def test_offline_fixture_reproduces_the_live_semantic_digest(n10_run) -> None:
    assert n10_run.semantic_digest == EXPECTED_DIGEST


def test_same_firm_across_entities_is_one_provider_with_many_engagements(n10_run) -> None:
    providers = _providers(n10_run)
    repeated = {
        key: item for key, item in providers.items() if len(item["engagements"]) > 1
    }
    assert repeated, "the fixture must exercise real deduplication"

    for provider in repeated.values():
        entities = [item["insurance_entity_id"] for item in provider["engagements"]]
        assert len(entities) == len(set(entities)), "one engagement per entity"
        firm_ids = {
            registration["identifier"]
            for registration in provider["registrations"]
            if registration["registry"] == "PCAOB"
        }
        assert len(firm_ids) == 1, "a provider is exactly one PCAOB firm id"

    # KPMG LLP audits three of the ten seeds and stays a single provider.
    kpmg = providers["ap-pcaob-185"]
    assert len(kpmg["engagements"]) == 2
    assert kpmg["listing_status"] == "qualified"


def test_reused_provider_accumulates_offices_and_claims(n10_run) -> None:
    providers = _providers(n10_run)
    reused = [item for item in providers.values() if len(item["engagements"]) > 1]
    assert reused
    for provider in reused:
        # Offices are the union of what each filing named, never a single filing's.
        engagement_offices = {
            engagement["provider_location"] for engagement in provider["engagements"]
        }
        assert provider["office_locations"] == sorted(engagement_offices)
        claim_ids = {
            evidence["claim_id"]
            for engagement in provider["engagements"]
            for evidence in engagement["evidence"]
        }
        assert claim_ids.issubset(set(provider["supporting_claim_ids"]))
        # Four required claims per filing, so a reused provider carries more than one set.
        assert len(provider["supporting_claim_ids"]) > 4, "claims accumulate across filings"


def test_same_network_but_different_firm_id_stays_two_providers(n10_run) -> None:
    providers = _providers(n10_run)
    by_network: dict[str, set[str]] = {}
    for key, provider in providers.items():
        if provider["network_ref"]:
            by_network.setdefault(provider["network_ref"], set()).add(key)

    # Real pairs in this fixture: Deloitte 34 / Deloitte Ltd 5230, PwC 238 / PwC Ltd 1403.
    shared = {name: keys for name, keys in by_network.items() if len(keys) > 1}
    assert shared, "the fixture must contain two member firms of one network"
    for keys in shared.values():
        assert len({providers[key]["legal_name"] for key in keys}) == len(keys)
    assert {"ap-pcaob-34", "ap-pcaob-5230"} <= by_network["net-deloitte"]
    assert {"ap-pcaob-238", "ap-pcaob-1403"} <= by_network["net-pwc"]

    # And a network never becomes a provider or an engagement party.
    engagement_parties = {
        engagement["audit_provider_id"]
        for provider in providers.values()
        for engagement in provider["engagements"]
    }
    assert engagement_parties.isdisjoint(set(by_network))


def test_every_qualified_provider_has_a_grade_a_engagement(n10_run) -> None:
    for provider in n10_run.directory["audit_providers"]:
        if provider["listing_status"] != "qualified":
            continue
        grades = [
            engagement["evidence_grade"]
            for engagement in provider["engagements"]
            if engagement["engagement_verification_status"] == "verified"
        ]
        assert "A" in grades
        assert provider["evidence_grade"] == "A"
        for engagement in provider["engagements"]:
            for evidence in engagement["evidence"]:
                assert evidence["grade"] == "A"
                assert evidence["excerpt"] and evidence["source_url"]
                assert evidence["source_content_hash"]


def test_scope_stays_consolidated_parent_for_every_engagement(n10_run) -> None:
    engagements = [
        engagement
        for provider in n10_run.directory["audit_providers"]
        for engagement in provider["engagements"]
    ]
    assert len(engagements) == 9
    assert {item["engagement_scope"] for item in engagements} == {"consolidated_parent"}
    assert {item["audit_type"] for item in engagements} == {"external_financial_audit"}


def test_metrics_report_the_full_picture(n10_run) -> None:
    metrics = n10_run.directory["metrics"]
    for key in (
        "entities_requested",
        "entities_verified",
        "entities_needs_evidence",
        "unique_audit_providers",
        "verified_engagements",
        "duplicate_provider_hits",
        "source_failures",
        "provider_concentration",
    ):
        assert key in metrics, key
    assert metrics["entities_requested"] == 10
    assert metrics["entities_verified"] >= 8
    assert metrics["unique_audit_providers"] == 7
    assert metrics["verified_engagements"] == 9
    assert metrics["duplicate_provider_hits"] == 2
    concentration = metrics["provider_concentration"]
    assert concentration["top_provider_id"] in {"ap-pcaob-185", "ap-pcaob-238"}
    assert concentration["top_provider_share"] == pytest.approx(2 / 9, abs=1e-3)
    assert concentration["top_provider_engagements"] == 2
    assert sum(concentration["engagements_per_provider"].values()) == 9


def test_one_unreachable_entity_does_not_remove_the_others(tmp_path: Path) -> None:
    payload = json.loads(BRIEF_N10.read_text())
    payload["brief_id"] = "us-reinsurance-audit-providers-n10-with-broken-seed"
    payload["insurance_entities"].append(
        {
            "insurance_entity_id": "ie-nonexistent",
            "legal_name": "Nonexistent Reinsurance Holdings",
            "brief_declared_entity_type": "reinsurer",
            "research_scope_jurisdiction": "US",
            "sec_cik": "0000000001",
            "in_scope": True,
        }
    )
    brief_path = tmp_path / "brief.broken.json"
    brief_path.write_text(json.dumps(payload))

    result = run_offline(
        tmp_path / "run",
        run_id="firmscout-run-broken-seed",
        brief_path=brief_path,
        fixture_dir=FIXTURE_DOCUMENTS_N10,
    )
    metrics = result.directory["metrics"]
    assert metrics["entities_requested"] == 11
    assert metrics["source_failures"] == 1
    assert metrics["verified_engagements"] == 9, "the good seeds still produced results"
    assert metrics["unique_audit_providers"] == 7

    broken = next(
        item
        for item in result.directory["insurance_entities"]
        if item["insurance_entity_id"] == "ie-nonexistent"
    )
    assert broken["verification_status"] == "needs_evidence"
    assert result.directory["coverage"]["providers_by_status"]["excluded"] == 0


def test_a_raising_entity_is_isolated_and_recorded(tmp_path: Path, monkeypatch) -> None:
    """A seed that raises is contained: recorded, needs_evidence, others unaffected."""
    from firm_scout import executor

    original = executor._build_entity

    def explode(*, brief_entity, **kwargs):
        if brief_entity.insurance_entity_id == "ie-oxbridge-re":
            raise RuntimeError("synthetic failure")
        return original(brief_entity=brief_entity, **kwargs)

    monkeypatch.setattr(executor, "_build_entity", explode)
    result = run_offline(
        tmp_path / "run",
        run_id="firmscout-run-raising-seed",
        brief_path=BRIEF_N10,
        fixture_dir=FIXTURE_DOCUMENTS_N10,
    )
    metrics = result.directory["metrics"]
    assert metrics["entity_failures"] == 1
    assert metrics["verified_engagements"] == 8
    failure = result.directory["entity_failures"][0]
    assert failure["insurance_entity_id"] == "ie-oxbridge-re"
    assert failure["error_type"] == "RuntimeError"
    assert (
        failure["consequence"]
        == "entity_recorded_as_needs_evidence_other_entities_unaffected"
    )
    failed = next(
        item
        for item in result.directory["insurance_entities"]
        if item["insurance_entity_id"] == "ie-oxbridge-re"
    )
    assert failed["verification_status"] == "needs_evidence"
    assert result.directory["coverage"]["providers_by_status"]["excluded"] == 0


def test_summary_table_lists_every_firm_with_its_entity_count(n10_run) -> None:
    report = (n10_run.output_dir / "report.md").read_text(encoding="utf-8")
    assert "## Audit firms — summary" in report
    for header in (
        "| Audit firm |",
        "PCAOB Firm ID",
        "Reinsurance entities audited",
        "Offices observed",
        "Evidence grade",
        "Currently engaged",
    ):
        assert header in report, header
    for provider in n10_run.directory["audit_providers"]:
        assert provider["display_name"] in report
    # One row per firm, carrying its PCAOB id, its network label and its entity count.
    rows = [line for line in report.splitlines() if line.startswith("| KPMG LLP |")]
    assert len(rows) == 1
    assert "| 185 |" in rows[0] and "net-kpmg" in rows[0] and "| 2 |" in rows[0]
    pwc = [
        line
        for line in report.splitlines()
        if line.startswith("| PricewaterhouseCoopers LLP |")
    ]
    assert len(pwc) == 1 and "| 238 |" in pwc[0] and "| 2 |" in pwc[0]
    assert "Client classification" in report
    assert "## Metrics" in report
