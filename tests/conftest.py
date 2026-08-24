from __future__ import annotations

import pytest

from firm_scout_testkit import BRIEF_N10, FIXTURE_DOCUMENTS_N10, run_offline


@pytest.fixture(scope="session")
def offline_run(tmp_path_factory):
    return run_offline(tmp_path_factory.mktemp("offline") / "run")


@pytest.fixture(scope="session")
def n10_run(tmp_path_factory):
    return run_offline(
        tmp_path_factory.mktemp("n10") / "run",
        run_id="firmscout-run-n10-test",
        brief_path=BRIEF_N10,
        fixture_dir=FIXTURE_DOCUMENTS_N10,
    )


@pytest.fixture(scope="session")
def n10_directory(n10_run):
    return n10_run.directory
