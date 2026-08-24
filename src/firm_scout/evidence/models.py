"""Graded evidence claims.

A claim is a fact extracted from an archived source document, carrying the
verbatim excerpt that supports it, a locator that can replay that excerpt from
the stored bytes, the grade of the source, and the confidence of the
extraction. Source grade and extraction confidence are deliberately separate
numbers: a primary filing read by a weak pattern is still a weak reading.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from enum import StrEnum
from hashlib import sha256
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator


def utc_now() -> datetime:
    return datetime.now(UTC)


def content_hash(*parts: object) -> str:
    canonical = "\x1f".join("" if part is None else str(part) for part in parts)
    return sha256(canonical.encode("utf-8")).hexdigest()


class Grade(StrEnum):
    """Source grade, strongest first.

    A = primary registry, regulator or official market standard.
    B = verifiable third party or strong peer review.
    C = self-declared or industry grey literature.
    D = inferred by the agent; never supports a conclusion on its own.
    """

    A = "A"
    B = "B"
    C = "C"
    D = "D"


class SourceDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str
    url: HttpUrl | None
    publisher: str
    published_at: date | None
    stated_at: datetime | None = None
    retrieved_at: datetime = Field(default_factory=utc_now)
    content_hash: str | None = None
    locator: dict[str, Any] = Field(default_factory=dict)


class ClaimLink(BaseModel):
    claim_id: str
    role: Literal["accepted", "candidate", "issue"]
    candidate_group: str | None = None


class EvidenceClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_id: str
    claim_type: Literal["evidence", "derived"] = "evidence"
    statement: str
    subject: str
    run_id: str
    methodology_release_id: str | None = None
    source_id: str | None = None
    source_url: HttpUrl | None = None
    source_publisher: str | None = None
    excerpt: str | None = None
    locator: dict[str, Any] = Field(default_factory=dict)
    confidence: float = Field(ge=0, le=1)
    grade: Grade
    published_at: date | None = None
    stated_at: datetime | None = None
    effective_from: date | None = None
    effective_until: date | None = None
    content_hash: str
    source_content_hash: str | None = None
    source_claim_ids: list[str] = Field(default_factory=list)
    conflicts_with: list[str] = Field(default_factory=list, exclude=True)
    value: Any = Field(default=None, exclude=True)
    created_at: datetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def validate_provenance(self) -> EvidenceClaim:
        if self.claim_type == "evidence" and (not self.source_id or not self.excerpt):
            raise ValueError("evidence claims require source_id and a verbatim excerpt")
        if self.claim_type == "derived" and not self.source_claim_ids:
            raise ValueError("derived claims require source_claim_ids")
        return self

    def wire_record(self) -> dict[str, Any]:
        """The claim as published: no runtime-only evaluation fields."""
        record = self.model_dump(mode="json", exclude={"conflicts_with", "value"})
        if record["methodology_release_id"] is None:
            del record["methodology_release_id"]
        return record

    def evaluation_record(self) -> dict[str, Any]:
        """Everything the deterministic engine saw, including the parsed value."""
        record = self.model_dump(mode="json", exclude_none=False)
        record.update({"conflicts_with": list(self.conflicts_with), "value": self.value})
        return record
