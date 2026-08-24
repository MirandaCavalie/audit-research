#!/usr/bin/env python3
"""Validate the published schemas and their fixtures.

Three checks, each catching something the previous one cannot:

  1. Every schema is a legal Draft 2020-12 document.
  2. Every schema REJECTS an empty object and a garbage object, so a schema
     that accidentally constrains nothing fails loudly.
  3. Every fixture under fixtures/valid must pass its schema and every fixture
     under fixtures/invalid must fail it. Coverage is enforced in both
     directions: a schema with no negative fixture is a schema nobody proved
     can say no, and a fixture whose name matches no schema is a fixture that
     silently validates nothing.

Exit code 0 = everything passed.
"""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_DIR = ROOT / "schemas"
FIXTURES = SCHEMA_DIR / "fixtures"
LIBRARY = "common"  # a $defs library, not an instance shape


def build_registry() -> Registry:
    resources = []
    for path in sorted(SCHEMA_DIR.glob("*.schema.json")):
        schema = json.loads(path.read_text())
        resources.append((schema["$id"], Resource.from_contents(schema)))
    return Registry().with_resources(resources)


def main() -> int:
    errors: list[str] = []
    registry = build_registry()
    validators: dict[str, Draft202012Validator] = {}

    for path in sorted(SCHEMA_DIR.glob("*.schema.json")):
        stem = path.name.removesuffix(".schema.json")
        data = json.loads(path.read_text())
        for key in ("$schema", "$id", "title", "description"):
            if key not in data:
                errors.append(f"{path.name}: missing top-level key '{key}'")
        try:
            Draft202012Validator.check_schema(data)
        except Exception as exc:  # noqa: BLE001 - reported, not raised
            errors.append(f"{path.name}: not a valid Draft 2020-12 schema ({exc})")
            continue
        if stem == LIBRARY:
            continue
        validator = Draft202012Validator(data, registry=registry)
        validators[stem] = validator
        garbage = (("{}", {}), ('{"completely_wrong": true}', {"completely_wrong": True}))
        for label, instance in garbage:
            if validator.is_valid(instance):
                errors.append(f"{stem}: wrongly accepts {label}")

    seen: set[Path] = set()
    for stem, validator in validators.items():
        positive = sorted((FIXTURES / "valid").glob(f"{stem}.*.valid.json"))
        negative = sorted((FIXTURES / "invalid").glob(f"{stem}.*.invalid.json"))
        if not positive:
            errors.append(f"{stem}: no positive fixture")
        if not negative:
            errors.append(f"{stem}: no negative fixture")
        for path in positive:
            seen.add(path)
            found = sorted(validator.iter_errors(json.loads(path.read_text())), key=str)
            if found:
                detail = "; ".join(
                    f"{'/'.join(str(p) for p in e.path)}: {e.message}" for e in found[:3]
                )
                errors.append(f"{path.name}: expected VALID but was rejected — {detail}")
        for path in negative:
            seen.add(path)
            if validator.is_valid(json.loads(path.read_text())):
                errors.append(f"{path.name}: expected INVALID but was accepted")

    for kind in ("valid", "invalid"):
        for path in (FIXTURES / kind).glob(f"*.{kind}.json"):
            if path not in seen:
                errors.append(f"{path.name}: matches no schema stem — validates nothing")

    if errors:
        print(f"FAILED — {len(errors)} problem(s):")
        for item in errors:
            print(f"  - {item}")
        return 1
    positives = sum(len(list((FIXTURES / "valid").glob(f"{s}.*.valid.json"))) for s in validators)
    negatives = sum(
        len(list((FIXTURES / "invalid").glob(f"{s}.*.invalid.json"))) for s in validators
    )
    print(
        f"OK — {len(validators)} schema(s), {positives} positive fixture(s), "
        f"{negatives} negative fixture(s), all checks passed."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
