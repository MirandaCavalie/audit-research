from __future__ import annotations

import argparse
import json
from datetime import UTC, date, datetime
from pathlib import Path

from firm_scout.executor import RunPaths, execute

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGE_CONFIG = Path(__file__).resolve().parents[2] / "config"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="firm-scout")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="Build an audit provider directory from a brief")
    run.add_argument("--brief", type=Path, required=True)
    run.add_argument("--output-dir", type=Path, required=True)
    run.add_argument(
        "--fixture-dir",
        type=Path,
        help="Offline mode: read archived documents from this store instead of the network.",
    )
    run.add_argument("--as-of", type=date.fromisoformat, default=None)
    run.add_argument("--user-agent", help="SEC User-Agent; defaults to $SEC_USER_AGENT.")
    run.add_argument("--run-id", help="Pin the run id (tests and reproducibility).")
    run.add_argument("--now", type=datetime.fromisoformat, help="Pin the clock (tests).")
    run.add_argument(
        "--controls", type=Path, default=PACKAGE_CONFIG / "qualification_controls.yaml"
    )
    run.add_argument(
        "--extraction-rules", type=Path, default=PACKAGE_CONFIG / "extraction_rules.yaml"
    )
    run.add_argument("--networks", type=Path, default=PACKAGE_CONFIG / "networks.yaml")
    run.add_argument(
        "--classification-rules",
        type=Path,
        default=PACKAGE_CONFIG / "classification_rules.yaml",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command != "run":
        return 2
    now = args.now
    if now is not None and now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    result = execute(
        brief_path=args.brief,
        output_dir=args.output_dir,
        as_of=args.as_of or date.today(),
        fixture_dir=args.fixture_dir,
        user_agent=args.user_agent,
        run_id=args.run_id,
        now=now,
        paths=RunPaths(
            controls=args.controls,
            extraction_rules=args.extraction_rules,
            networks=args.networks,
            classification_rules=args.classification_rules,
        ),
        repo_root=REPO_ROOT,
    )
    print(
        json.dumps(
            {
                "run_id": result.run_id,
                "output_dir": str(result.output_dir),
                "semantic_digest": result.semantic_digest,
                "providers_by_status": result.directory["coverage"]["providers_by_status"],
                "audit_engagements": result.directory["coverage"]["audit_engagements"],
                "unretrievable_sources": result.directory["coverage"]["unretrievable_sources"],
            },
            indent=2,
            sort_keys=True,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
