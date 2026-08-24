"""Every claim must replay from the archived bytes it points at."""

from __future__ import annotations

import json

from firm_scout.documents import DocumentStore
from firm_scout.text import Excerpt, verify_excerpt


def test_claim_excerpts_replay_from_archived_documents(offline_run) -> None:
    store = DocumentStore(offline_run.output_dir / "documents", read_only=True)
    documents = {
        json.loads(line)["source_id"]: json.loads(line)
        for line in (offline_run.output_dir / "source_documents.jsonl").read_text().splitlines()
    }
    claims = [
        json.loads(line)
        for line in (offline_run.output_dir / "evidence_claims.jsonl").read_text().splitlines()
    ]
    assert claims
    for claim in claims:
        document = documents[claim["source_id"]]
        assert claim["source_content_hash"] == document["content_sha256"]
        raw = store.read(document["content_sha256"])
        locator = claim["locator"]
        excerpt = Excerpt(
            text=claim["excerpt"],
            representation=locator["representation"],
            char_offset=locator["char_offset"],
            char_length=locator["char_length"],
            detail={},
        )
        assert verify_excerpt(raw, excerpt), f"{claim['claim_id']} does not replay"


def test_every_claim_is_grade_a_primary_evidence(offline_run) -> None:
    claims = [
        json.loads(line)
        for line in (offline_run.output_dir / "evidence_claims.jsonl").read_text().splitlines()
    ]
    for claim in claims:
        assert claim["grade"] == "A"
        assert claim["excerpt"]
        assert claim["source_url"].startswith("https://")
        assert claim["claim_type"] == "evidence"
