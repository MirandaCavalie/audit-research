"""Content-addressed document store.

Documents are keyed by the SHA-256 of their raw bytes, so the store is the
same whether a document arrived from the network or from a fixture, and a
claim's source_content_hash always names something retrievable.

A live run's `documents/` directory IS a valid fixture directory: that symmetry
is what makes the offline mode reproduce the live one.
"""

from __future__ import annotations

import gzip
import json
import os
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

INDEX_NAME = "index.json"


class SourceDocumentRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str
    url: str | None
    publisher: str
    media_type: str
    content_sha256: str
    bytes: int
    retrieved_at: datetime
    retrieval_mode: str  # live | fixture
    published_at: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)

    def semantic_record(self) -> dict[str, Any]:
        """Everything except the volatile bookkeeping of WHEN we fetched it."""
        record = self.model_dump(mode="json")
        record.pop("retrieved_at")
        record.pop("retrieval_mode")
        return record


class DocumentStore:
    def __init__(self, root: Path, *, read_only: bool = False):
        self.root = root.resolve()
        self.read_only = read_only
        if not read_only:
            self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._index: dict[str, str] = {}
        index_path = self.root / INDEX_NAME
        if index_path.exists():
            self._index = json.loads(index_path.read_text(encoding="utf-8"))

    def has(self, source_id: str) -> bool:
        return source_id in self._index and self._blob(self._index[source_id]).exists()

    def put(self, source_id: str, content: bytes) -> str:
        if self.read_only:
            raise ValueError("document store is read-only")
        digest = sha256(content).hexdigest()
        path = self._blob(digest)
        if not path.exists():
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            temporary = path.with_suffix(".tmp")
            temporary.write_bytes(gzip.compress(content, mtime=0))
            os.chmod(temporary, 0o600)
            temporary.replace(path)
        self._index[source_id] = digest
        self._write_index()
        return digest

    def get(self, source_id: str) -> bytes:
        digest = self._index.get(source_id)
        if digest is None:
            raise KeyError(source_id)
        return self.read(digest)

    def read(self, digest: str) -> bytes:
        content = gzip.decompress(self._blob(digest).read_bytes())
        if sha256(content).hexdigest() != digest:
            raise ValueError(f"archived document does not match its hash: {digest}")
        return content

    def digest_of(self, source_id: str) -> str | None:
        return self._index.get(source_id)

    def _blob(self, digest: str) -> Path:
        if len(digest) != 64 or any(character not in "0123456789abcdef" for character in digest):
            raise ValueError("invalid document digest")
        return self.root / f"{digest}.bin.gz"

    def _write_index(self) -> None:
        path = self.root / INDEX_NAME
        path.write_text(json.dumps(self._index, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.chmod(path, 0o600)
