"""Immutable run directories and their hashed inventory.

A run directory is written once and never reused. Every artifact is inventoried
with its SHA-256 so a later reader can prove the directory was not edited after
the fact.
"""

from __future__ import annotations

import json
import os
import subprocess
from hashlib import sha256
from pathlib import Path
from typing import Any


def prepare_immutable_run_dir(path: Path) -> Path:
    root = path.resolve()
    if root.exists() and any(root.iterdir()):
        raise ValueError("run output directory must be new or empty")
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    root.chmod(0o700)
    return root


def write_json_private(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


def artifact_inventory(root: Path, *, exclude: set[str] | None = None) -> list[dict[str, Any]]:
    excluded = exclude or set()
    inventory: list[dict[str, Any]] = []
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        relative = str(path.relative_to(root))
        if relative in excluded:
            continue
        inventory.append(
            {"path": relative, "bytes": path.stat().st_size, "sha256": _sha256_file(path)}
        )
    return inventory


def verify_run_artifacts(run_dir: Path) -> list[dict[str, Any]]:
    """Verify every artifact against the inventory the run recorded."""
    run_dir = run_dir.resolve()
    payload = json.loads((run_dir / "run_index.json").read_text(encoding="utf-8"))
    expected = payload.get("artifacts")
    if not isinstance(expected, list):
        raise ValueError("run index has no artifact inventory")
    actual = artifact_inventory(run_dir, exclude={"run_index.json"})
    if expected != actual:
        raise ValueError("run artifact inventory mismatch")
    return actual


def code_state(repo_root: Path) -> dict[str, Any]:
    """The state of the code, captured once per run, before it writes anything."""
    commit = _git(repo_root, "rev-parse", "HEAD")
    status = _git(repo_root, "status", "--porcelain")
    return {
        "git_commit": commit or None,
        "worktree_dirty": bool(status),
        "worktree_content_hash": _worktree_content_hash(repo_root),
    }


def _sha256_file(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git(repo_root: Path, *args: str) -> str:
    result = subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607 - git resolved from PATH by design
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.stdout.strip() if result.returncode == 0 else ""


def _worktree_content_hash(repo_root: Path) -> str:
    result = subprocess.run(  # noqa: S603
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],  # noqa: S607
        cwd=repo_root,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        return ""
    digest = sha256()
    for relative_raw in sorted(item for item in result.stdout.split(b"\0") if item):
        path = (repo_root / relative_raw.decode("utf-8")).resolve()
        if not path.is_file() or repo_root not in path.parents:
            continue
        digest.update(relative_raw)
        digest.update(b"\0")
        digest.update(_sha256_file(path).encode("ascii"))
        digest.update(b"\0")
    return digest.hexdigest()
