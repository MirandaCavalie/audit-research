"""Emitted records validate against the published schemas."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from firm_scout.evidence.contract import SchemaValidator

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMA_ROOT = REPO_ROOT / "schemas"


def test_emitted_records_validate_against_proposed_schemas(offline_run) -> None:
    validator = SchemaValidator(SCHEMA_ROOT)
    pairs = {
        "insurance_entity": "insurance_entities.jsonl",
        "audit_provider": "audit_providers.jsonl",
        "audit_engagement": "audit_engagements.jsonl",
    }
    for kind, filename in pairs.items():
        lines = (offline_run.output_dir / filename).read_text().splitlines()
        assert lines, filename
        for line in lines:
            validator.validate(kind, json.loads(line))


def test_emitted_claims_validate_as_evidence_claims(offline_run) -> None:
    validator = SchemaValidator(SCHEMA_ROOT)
    lines = (offline_run.output_dir / "evidence_claims.jsonl").read_text().splitlines()
    assert lines
    for line in lines:
        record = json.loads(line)
        for runtime_only in ("value", "conflicts_with"):
            record.pop(runtime_only, None)
        validator.validate("evidence_claim", record)


def test_schema_suite_passes() -> None:
    result = subprocess.run(  # noqa: S603
        [sys.executable, str(REPO_ROOT / "scripts/validate_schemas.py")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "all checks passed" in result.stdout
