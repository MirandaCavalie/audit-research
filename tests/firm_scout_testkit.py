"""Importable test helpers for firm-scout.

Deliberately NOT in conftest.py: `from conftest import ...` resolves through
sys.path, which picks up whichever conftest was imported first when several
test suites run in one process. The module name is unique on purpose.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

from firm_scout.executor import RunPaths, RunResult, execute

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DOCUMENTS = PACKAGE_ROOT / "tests/fixtures/documents"
BRIEF = PACKAGE_ROOT / "config/brief.rga.json"
BRIEF_N10 = PACKAGE_ROOT / "config/brief.reinsurance-n10.json"
FIXTURE_DOCUMENTS_N10 = PACKAGE_ROOT / "tests/fixtures/documents-n10"
AS_OF = date(2026, 8, 21)
PINNED_NOW = datetime(2026, 8, 21, 12, 0, 0, tzinfo=UTC)

ARTIFACTS = (
    "run_manifest.json",
    "source_documents.jsonl",
    "evidence_claims.jsonl",
    "insurance_entities.jsonl",
    "audit_providers.jsonl",
    "audit_engagements.jsonl",
    "audit_directory.json",
    "report.md",
    "run_index.json",
)


def run_offline(output_dir: Path, *, run_id: str = "firmscout-run-test", **kwargs) -> RunResult:
    return execute(
        brief_path=kwargs.pop("brief_path", BRIEF),
        output_dir=output_dir,
        as_of=kwargs.pop("as_of", AS_OF),
        fixture_dir=kwargs.pop("fixture_dir", FIXTURE_DOCUMENTS),
        run_id=run_id,
        now=kwargs.pop("now", PINNED_NOW),
        paths=RunPaths.default(),
        repo_root=REPO_ROOT,
        **kwargs,
    )
