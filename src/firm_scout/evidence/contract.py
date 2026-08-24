"""JSON Schema validation of emitted records."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator
from referencing import Registry, Resource


class SchemaValidator:
    """Loads every schema in a directory and validates records by stem name."""

    def __init__(self, schema_root: Path):
        self.schema_root = schema_root.resolve()
        resources: list[tuple[str, Resource[Any]]] = []
        self.schemas: dict[str, dict[str, Any]] = {}
        for path in sorted(self.schema_root.glob("*.schema.json")):
            schema = json.loads(path.read_text(encoding="utf-8"))
            resources.append((schema["$id"], Resource.from_contents(schema)))
            self.schemas[path.name.removesuffix(".schema.json")] = schema
        self.registry = Registry().with_resources(resources)

    def validate(self, kind: str, record: dict[str, Any]) -> None:
        Draft202012Validator(self.schemas[kind], registry=self.registry).validate(record)
