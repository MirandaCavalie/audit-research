"""SEC EDGAR retrieval.

Live mode fetches and ARCHIVES before anything is extracted; offline mode reads
the same documents from a fixture store. A source that cannot be retrieved is
recorded as unretrievable — it never becomes a negative conclusion.
"""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from firm_scout.documents import DocumentStore, SourceDocumentRecord

SEC_PUBLISHER = "U.S. Securities and Exchange Commission (EDGAR)"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik_int}/{accession_plain}/{document}"
DEFAULT_USER_AGENT_ENV = "SEC_USER_AGENT"
MIN_REQUEST_INTERVAL_SECONDS = 0.25  # SEC allows 10 req/s; we stay well under


class SourceUnavailable(RuntimeError):
    def __init__(self, source_id: str, url: str | None, reason: str):
        super().__init__(f"{source_id}: {reason}")
        self.source_id = source_id
        self.url = url
        self.reason = reason


@dataclass
class Retrieval:
    """One archived document plus the bytes, ready for extraction."""

    record: SourceDocumentRecord
    content: bytes


@dataclass
class SourceLedger:
    """What we retrieved and what we could not — both are run evidence."""

    documents: list[SourceDocumentRecord] = field(default_factory=list)
    unretrievable: list[dict[str, Any]] = field(default_factory=list)
    entity_failures: list[dict[str, Any]] = field(default_factory=list)

    def record_entity_failure(self, entity_id: str, error_type: str, detail: str) -> None:
        """One seed failing is a recorded gap for that seed, nothing more."""
        self.entity_failures.append(
            {
                "insurance_entity_id": entity_id,
                "error_type": error_type,
                "detail": detail[:400],
                "consequence": "entity_recorded_as_needs_evidence_other_entities_unaffected",
            }
        )

    def record_failure(self, error: SourceUnavailable, mode: str) -> None:
        self.unretrievable.append(
            {
                "source_id": error.source_id,
                "url": error.url,
                "reason": error.reason,
                "mode": mode,
                "consequence": "recorded_as_missing_evidence_not_a_negative_finding",
            }
        )


def resolve_user_agent(configured: str | None = None) -> str:
    agent = configured or os.getenv(DEFAULT_USER_AGENT_ENV)
    if not agent:
        raise ValueError(
            "SEC requires a descriptive User-Agent. Set SEC_USER_AGENT "
            "(for example: 'Example Research firm-scout (name@example.com)') "
            "or pass --user-agent."
        )
    return agent


class EdgarClient:
    """Retrieves from EDGAR (live) or from a fixture store (offline)."""

    def __init__(
        self,
        store: DocumentStore,
        *,
        fixtures: DocumentStore | None = None,
        user_agent: str | None = None,
        now: datetime | None = None,
        request_interval: float = MIN_REQUEST_INTERVAL_SECONDS,
    ):
        self.store = store
        self.fixtures = fixtures
        self.offline = fixtures is not None
        self.user_agent = None if self.offline else resolve_user_agent(user_agent)
        self._now = now
        self._request_interval = request_interval
        self._last_request = 0.0
        self.ledger = SourceLedger()

    # -- retrieval ---------------------------------------------------------

    def submissions(self, cik: str) -> Retrieval:
        padded = cik.zfill(10)
        return self._retrieve(
            source_id=f"sec-submissions-cik{padded}",
            url=SUBMISSIONS_URL.format(cik=padded),
            media_type="application/json",
            detail={"cik": padded, "endpoint": "submissions"},
        )

    def filing_document(
        self, *, cik: str, accession: str, document: str, form: str, filed_at: str
    ) -> Retrieval:
        accession_plain = accession.replace("-", "")
        return self._retrieve(
            source_id=f"sec-{form.lower().replace('-', '')}-{accession}",
            url=ARCHIVE_URL.format(
                cik_int=str(int(cik)), accession_plain=accession_plain, document=document
            ),
            media_type="text/html",
            published_at=filed_at,
            detail={
                "cik": cik.zfill(10),
                "accession": accession,
                "form": form,
                "primary_document": document,
            },
        )

    def _retrieve(
        self,
        *,
        source_id: str,
        url: str,
        media_type: str,
        published_at: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> Retrieval:
        if self.offline:
            assert self.fixtures is not None
            if not self.fixtures.has(source_id):
                raise SourceUnavailable(source_id, url, "not present in fixture store")
            content = self.fixtures.get(source_id)
            mode = "fixture"
        else:
            content = self._http_get(source_id, url)
            mode = "live"
        digest = self.store.put(source_id, content)
        record = SourceDocumentRecord(
            source_id=source_id,
            url=url,
            publisher=SEC_PUBLISHER,
            media_type=media_type,
            content_sha256=digest,
            bytes=len(content),
            retrieved_at=self._now or datetime.now(UTC),
            retrieval_mode=mode,
            published_at=published_at,
            detail=detail or {},
        )
        self.ledger.documents.append(record)
        return Retrieval(record=record, content=content)

    def _http_get(self, source_id: str, url: str) -> bytes:
        elapsed = time.monotonic() - self._last_request
        if elapsed < self._request_interval:
            time.sleep(self._request_interval - elapsed)
        request = Request(  # noqa: S310 - fixed https://sec.gov endpoints
            url,
            headers={
                "User-Agent": self.user_agent or "",
                # No Accept-Encoding: we archive exactly the bytes SEC serves, so
                # the stored SHA-256 is the hash of the document itself.
                "Accept": "*/*",
            },
        )
        try:
            with urlopen(request, timeout=180) as response:  # noqa: S310
                payload = response.read()
        except HTTPError as exc:
            raise SourceUnavailable(source_id, url, f"HTTP {exc.code}") from exc
        except (URLError, TimeoutError) as exc:
            raise SourceUnavailable(source_id, url, f"network error: {type(exc).__name__}") from exc
        finally:
            self._last_request = time.monotonic()
        return payload


# -- submissions parsing ---------------------------------------------------


@dataclass(frozen=True)
class FilingRef:
    form: str
    filed_at: str
    period_of_report: str
    accession: str
    primary_document: str


def parse_submissions(content: bytes) -> dict[str, Any]:
    return json.loads(content.decode("utf-8"))


def latest_filing(submissions: dict[str, Any], form: str) -> FilingRef | None:
    """Most recent filing of a form. Deterministic: EDGAR lists newest first."""
    recent = submissions.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    candidates = [
        FilingRef(
            form=forms[index],
            filed_at=recent["filingDate"][index],
            period_of_report=recent["reportDate"][index],
            accession=recent["accessionNumber"][index],
            primary_document=recent["primaryDocument"][index],
        )
        for index in range(len(forms))
        if forms[index] == form
    ]
    if not candidates:
        return None
    return sorted(candidates, key=lambda item: (item.filed_at, item.accession), reverse=True)[0]
