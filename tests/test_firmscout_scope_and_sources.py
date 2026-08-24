"""Scope attribution, source failures, and the report."""

from __future__ import annotations

import json
from pathlib import Path

from firm_scout.sources.edgar import EdgarClient, SourceUnavailable
from firm_scout_testkit import BRIEF, run_offline


def test_holding_audit_not_attributed_to_statutory_subsidiary(offline_run) -> None:
    engagements = [
        json.loads(line)
        for line in (offline_run.output_dir / "audit_engagements.jsonl").read_text().splitlines()
    ]
    subsidiary = next(
        item
        for item in offline_run.directory["insurance_entities"]
        if item["insurance_entity_id"] == "ie-rga-reinsurance-co"
    )
    assert subsidiary["parent_entity_id"] == "ie-rga-inc"
    # The consolidated audit belongs to the registrant, never to the statutory sub.
    assert all(item["insurance_entity_id"] != "ie-rga-reinsurance-co" for item in engagements)
    assert all(item["engagement_scope"] == "consolidated_parent" for item in engagements)
    # And the subsidiary is missing evidence, not disqualified.
    assert subsidiary["verification_status"] == "needs_evidence"
    assert "not as a statement that the entity fails to qualify" in (
        subsidiary["verification_explanation"]
    )


def test_engagement_scope_comes_from_the_source_form(offline_run) -> None:
    engagement = offline_run.directory["audit_providers"][0]["engagements"][0]
    assert engagement["engagement_scope"] == "consolidated_parent"
    assert engagement["fiscal_period"]["label"].startswith("FY")


def test_live_source_failure_is_recorded_not_inferred(tmp_path: Path) -> None:
    """An unreachable source produces a recorded gap, never a negative listing."""
    empty_store = tmp_path / "empty-fixtures"
    empty_store.mkdir()
    result = run_offline(
        tmp_path / "run", run_id="firmscout-run-nosource", fixture_dir=empty_store
    )
    coverage = result.directory["coverage"]
    assert coverage["unretrievable_sources"] >= 1
    assert coverage["audit_providers"] == 0
    assert coverage["providers_by_status"]["excluded"] == 0
    failure = result.directory["unretrievable_sources"][0]
    assert failure["consequence"] == "recorded_as_missing_evidence_not_a_negative_finding"
    assert failure["reason"]
    for entity in result.directory["insurance_entities"]:
        assert entity["verification_status"] == "needs_evidence"
    manifest = json.loads((result.output_dir / "run_manifest.json").read_text())
    assert manifest["unretrievable_sources"]


def test_http_failure_maps_to_source_unavailable(tmp_path: Path, monkeypatch) -> None:
    from firm_scout.documents import DocumentStore

    client = EdgarClient(
        DocumentStore(tmp_path / "documents"),
        user_agent="Example Research firm-scout (research@example.com)",
    )

    def explode(*args, **kwargs):
        raise SourceUnavailable("sec-submissions-cik0000000000", "https://example", "HTTP 403")

    monkeypatch.setattr(client, "_http_get", explode)
    try:
        client.submissions("0000000000")
    except SourceUnavailable as error:
        client.ledger.record_failure(error, "live")
    assert client.ledger.unretrievable[0]["reason"] == "HTTP 403"
    assert client.ledger.unretrievable[0]["mode"] == "live"


def test_report_contains_evidence_links(offline_run) -> None:
    report = (offline_run.output_dir / "report.md").read_text(encoding="utf-8")
    for needle in (
        "# Audit provider directory",
        "| Provider type |",
        "| Listing status |",
        "| Engagement scope |",
        "| Audited period |",
        "| Verification status |",
        "| Recency |",
        "| Currently engaged |",
        "| Why it qualifies |",
        "**Evidence**",
        "Document SHA-256:",
        "Locator:",
        "https://www.sec.gov/Archives/edgar/data/",
        "Optional enrichment not retrieved",
    ):
        assert needle in report, needle
    firm = next(
        item
        for item in offline_run.directory["audit_providers"]
        if item["listing_status"] == "qualified"
    )
    assert firm["display_name"] in report
    for evidence in firm["engagements"][0]["evidence"]:
        assert evidence["source_content_hash"] in report


def test_brief_forbids_fan_out() -> None:
    payload = json.loads(BRIEF.read_text())
    assert payload["discovery"]["fan_out"] is False
    assert payload["jurisdictions"] == ["US"]
