"""Research brief — the only human input to a run, hashed into the manifest."""

from __future__ import annotations

import json
from hashlib import sha256
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from firm_scout.evidence.models import Grade


class BriefEntity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    insurance_entity_id: str
    legal_name: str
    # INPUT, not evidence: what the analyst thinks this entity is, and the
    # jurisdictional scope of the research. Neither is ever verified, and
    # neither may influence qualification.
    brief_declared_entity_type: str
    research_scope_jurisdiction: str
    domiciliary_state: str | None = None
    parent_entity_id: str | None = None
    sec_cik: str | None = None
    sec_ticker: str | None = None
    regulator_name: str | None = None
    in_scope: bool = True


class InclusionFloor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_grade: Grade = Grade.A
    require_client_type_match: bool = True


class Brief(BaseModel):
    model_config = ConfigDict(extra="forbid")

    brief_id: str
    description: str = ""
    methodology_release_id: str
    jurisdictions: list[str]
    client_types: list[str]
    audit_types: list[str]
    inclusion_floor: InclusionFloor = Field(default_factory=InclusionFloor)
    recency_max_age_days: int = 400
    entity_granularity: str = "member_firm"
    discovery: dict[str, Any] = Field(default_factory=dict)
    insurance_entities: list[BriefEntity]
    excluded_provider_ids: list[str] = Field(default_factory=list)
    excluded_provider_names: list[str] = Field(default_factory=list)


def load_brief(path: Path) -> tuple[Brief, str]:
    raw = path.read_bytes()
    brief = Brief.model_validate_json(raw)
    if brief.discovery.get("fan_out") is True:
        raise ValueError("fan_out is out of scope for this slice")
    canonical = json.dumps(json.loads(raw), sort_keys=True, separators=(",", ":"))
    return brief, sha256(canonical.encode("utf-8")).hexdigest()
