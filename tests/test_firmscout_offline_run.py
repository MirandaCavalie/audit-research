"""The slice's functional acceptance: a real firm, a real engagement, grade A."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from firm_scout_testkit import ARTIFACTS, run_offline


def test_every_mandatory_artifact_is_written(offline_run) -> None:
    for name in ARTIFACTS:
        assert (offline_run.output_dir / name).exists(), name


def test_successful_slice_contains_qualified_firm(offline_run) -> None:
    providers = offline_run.directory["audit_providers"]
    qualified = [item for item in providers if item["listing_status"] == "qualified"]
    assert len(qualified) == 1
    firm = qualified[0]
    assert firm["provider_type"] == "firm"
    assert firm["evidence_grade"] == "A"
    assert firm["legal_name"]
    assert firm["audit_provider_id"].startswith("ap-pcaob-")
    assert firm["engagements"], "a qualified firm must carry its engagement"

    engagement = firm["engagements"][0]
    assert engagement["engagement_verification_status"] == "verified"
    assert engagement["evidence_grade"] == "A"
    assert engagement["audit_type"] == "external_financial_audit"
    entities = {
        item["insurance_entity_id"]: item for item in offline_run.directory["insurance_entities"]
    }
    client = entities[engagement["insurance_entity_id"]]
    # Qualification rests on the VERIFIED role, not on the brief's declaration.
    assert client["reinsurance_role"] == "assumes_reinsurance_risk"
    assert client["business_classification"] == "pure_reinsurer"
    assert client["brief_declared_entity_type"] == "reinsurer"


def test_qualified_evidence_carries_excerpt_locator_url_and_hash(offline_run) -> None:
    firm = next(
        item
        for item in offline_run.directory["audit_providers"]
        if item["listing_status"] == "qualified"
    )
    evidence = firm["engagements"][0]["evidence"]
    assert evidence
    for item in evidence:
        assert item["excerpt"]
        assert item["locator"]
        assert item["source_url"]
        assert item["source_content_hash"]
        assert item["grade"] == "A"


def test_no_unresolved_placeholders_in_artifacts(offline_run) -> None:
    for name in ARTIFACTS:
        text = (offline_run.output_dir / name).read_text(encoding="utf-8")
        for marker in ("__RESOLVE__", "__DERIVED__"):
            assert marker not in text, f"{name} still carries {marker}"


def test_manifest_pins_brief_rules_and_sources(offline_run) -> None:
    manifest = json.loads((offline_run.output_dir / "run_manifest.json").read_text())
    for key in (
        "brief_hash",
        "controls_hash",
        "extraction_rules_hash",
        "semantic_digest",
        "as_of",
        "code",
    ):
        assert manifest[key], key
    assert manifest["mode"] == "offline_fixture"
    assert manifest["scope_guards"] == {
        "fan_out": False,
        "provider_first_discovery": False,
        "llm_extraction": False,
        "jurisdictions": ["US"],
    }
    documents = [
        json.loads(line)
        for line in (offline_run.output_dir / "source_documents.jsonl").read_text().splitlines()
    ]
    assert len(documents) == 2
    assert all(len(item["content_sha256"]) == 64 for item in documents)


def test_offline_run_is_reproducible(tmp_path: Path) -> None:
    first = run_offline(tmp_path / "a", run_id="firmscout-run-aaa")
    second = run_offline(
        tmp_path / "b",
        run_id="firmscout-run-bbb",
        now=datetime(2027, 1, 2, 3, 4, 5, tzinfo=UTC),
    )
    assert first.run_id != second.run_id
    assert first.semantic_digest == second.semantic_digest


def test_run_output_directory_is_immutable(tmp_path: Path) -> None:
    target = tmp_path / "run"
    run_offline(target, run_id="firmscout-run-first")
    with pytest.raises(ValueError, match="new or empty"):
        run_offline(target, run_id="firmscout-run-second")


def test_manifest_and_index_share_identical_code_state(offline_run) -> None:
    """Provenance is one observation, not two.

    Runs write into the repository, so recomputing code_state per artifact
    hashes the run's own output and the two records disagree about the code
    that produced them.
    """
    manifest = json.loads((offline_run.output_dir / "run_manifest.json").read_text())
    index = json.loads((offline_run.output_dir / "run_index.json").read_text())
    assert manifest["code"] == index["code"]
    assert manifest["code"]["worktree_content_hash"]
    assert manifest["run_id"] == index["run_id"]
    assert manifest["semantic_digest"] == index["semantic_digest"]
