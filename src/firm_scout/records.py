"""The three records the directory is built from.

These are directory-listing states, not compliance-finding states: a provider
is qualified / needs_evidence / conflicting_evidence / historical / excluded,
which is a different question from whether a control passed.
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from firm_scout.evidence.models import Grade, utc_now


class ProviderType(StrEnum):
    FIRM = "firm"
    INDIVIDUAL = "individual"


class ListingStatus(StrEnum):
    QUALIFIED = "qualified"
    NEEDS_EVIDENCE = "needs_evidence"
    CONFLICTING_EVIDENCE = "conflicting_evidence"
    HISTORICAL = "historical"
    EXCLUDED = "excluded"


class VerificationStatus(StrEnum):
    VERIFIED = "verified"
    NEEDS_EVIDENCE = "needs_evidence"
    CONFLICTING_EVIDENCE = "conflicting_evidence"


class Recency(StrEnum):
    RECENT = "recent"
    STALE = "stale"
    SUPERSEDED = "superseded"
    UNKNOWN = "unknown"


class CurrentlyEngaged(StrEnum):
    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"


class EngagementScope(StrEnum):
    CONSOLIDATED_PARENT = "consolidated_parent"
    STATUTORY_INSURANCE_ENTITY = "statutory_insurance_entity"
    SPECIFIC_SUBSIDIARY = "specific_subsidiary"
    REGULATORY_EXAMINATION = "regulatory_examination"
    ACTUARIAL_OPINION = "actuarial_opinion"
    UNKNOWN = "unknown"


class AuditType(StrEnum):
    EXTERNAL_FINANCIAL_AUDIT = "external_financial_audit"
    ACTUARIAL_AUDIT = "actuarial_audit"
    INTERNAL_AUDIT_RISK_ADVISORY = "internal_audit_risk_advisory"
    REGULATORY_COMPLIANCE_AUDIT = "regulatory_compliance_audit"
    CLAIMS_AUDIT = "claims_audit"
    IT_CYBER_AUDIT = "it_cyber_audit"


class ProviderRole(StrEnum):
    AUDITOR_OF_RECORD = "auditor_of_record"
    ENGAGEMENT_PARTNER = "engagement_partner"
    APPOINTED_ACTUARY = "appointed_actuary"
    EXAMINATION_CONSULTING_ACTUARY = "examination_consulting_actuary"
    PARTICIPATING_FIRM = "participating_firm"


class BusinessClassification(StrEnum):
    PURE_REINSURER = "pure_reinsurer"
    INSURANCE_AND_REINSURANCE_GROUP = "insurance_and_reinsurance_group"
    INSURANCE_HOLDING_WITH_REINSURANCE_OPERATIONS = (
        "insurance_holding_with_reinsurance_operations"
    )
    CEDENT_ONLY = "cedent_only"
    UNKNOWN = "unknown"


class ReinsuranceRole(StrEnum):
    ASSUMES_REINSURANCE_RISK = "assumes_reinsurance_risk"
    PURCHASES_OR_CEDES_REINSURANCE_ONLY = "purchases_or_cedes_reinsurance_only"
    MIXED = "mixed"
    UNKNOWN = "unknown"


class InsuranceEntityType(StrEnum):
    CARRIER = "carrier"
    REINSURER = "reinsurer"
    MGA = "mga"
    MGU = "mgu"
    COVERHOLDER = "coverholder"
    CAPTIVE = "captive"
    MUTUAL = "mutual"
    BROKER = "broker"
    TPA = "tpa"
    OTHER = "other"


class PublicIdentifier(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scheme: str
    value: str
    claim_id: str


class Registration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    registry: str
    identifier: str
    status: str
    as_of: date | None = None
    claim_id: str | None = None


class Credential(BaseModel):
    model_config = ConfigDict(extra="forbid")

    body: str
    designation: str
    status: str
    claim_id: str | None = None


class Affiliation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    firm_provider_id: str
    role: ProviderRole
    effective_from: date | None = None
    effective_until: date | None = None
    claim_ids: list[str] = Field(default_factory=list)


class InsuranceEntity(BaseModel):
    model_config = ConfigDict(extra="forbid")

    insurance_entity_id: str
    legal_name: str
    # -- unverified input ---------------------------------------------------
    brief_declared_entity_type: InsuranceEntityType
    research_scope_jurisdiction: str
    # -- observed / concluded from the filing --------------------------------
    filing_regime: str | None = None
    entity_domicile_country: str | None = None
    entity_incorporation_jurisdiction: str | None = None
    business_classification: BusinessClassification = BusinessClassification.UNKNOWN
    reinsurance_role: ReinsuranceRole = ReinsuranceRole.UNKNOWN
    classification_basis: dict[str, Any] = Field(default_factory=dict)
    observed_reinsurance_activities: list[str] = Field(default_factory=list)
    needs_human_review: bool = False
    human_review_reasons: list[str] = Field(default_factory=list)
    domiciliary_state: str | None = None
    regulator: dict[str, Any] | None = None
    public_identifiers: list[PublicIdentifier] = Field(default_factory=list)
    parent_entity_id: str | None = None
    verification_status: VerificationStatus
    verification_explanation: str
    supporting_claim_ids: list[str] = Field(default_factory=list)


class ProviderNetwork(BaseModel):
    model_config = ConfigDict(extra="forbid")

    network_id: str
    display_name: str
    note: str = (
        "Branding label only. A network is never a party to an engagement and never "
        "inherits or confers a member firm's registrations."
    )


class AuditProvider(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audit_provider_id: str
    provider_type: ProviderType
    legal_name: str
    display_name: str
    aliases: list[str] = Field(default_factory=list)
    network_ref: str | None = None
    network_mapping_basis: str | None = None
    network_mapping_approved: bool = False
    needs_human_review: bool = False
    human_review_reasons: list[str] = Field(default_factory=list)
    affiliations: list[Affiliation] = Field(default_factory=list)
    audit_provider_jurisdiction: str = "unknown"
    jurisdiction_basis: str = "no_independent_source_consulted"
    office_locations: list[str] = Field(default_factory=list)
    registrations: list[Registration] = Field(default_factory=list)
    credentials: list[Credential] = Field(default_factory=list)
    audit_types: list[AuditType] = Field(default_factory=list)
    public_contact: dict[str, Any] = Field(default_factory=dict)
    listing_status: ListingStatus
    listing_explanation: str
    evidence_grade: Grade | None = None
    supporting_claim_ids: list[str] = Field(default_factory=list)
    rival_claim_ids: list[str] = Field(default_factory=list)
    enrichment_gaps: list[dict[str, str]] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)

    def semantic_record(self) -> dict[str, Any]:
        record = self.model_dump(mode="json")
        record.pop("created_at")
        return record


class FiscalPeriod(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str
    start: date | None = None
    end: date | None = None


class AuditEngagement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    audit_engagement_id: str
    audit_provider_id: str
    insurance_entity_id: str
    audit_type: AuditType
    provider_role: ProviderRole
    engagement_scope: EngagementScope
    provider_location: str | None = None
    fiscal_period: FiscalPeriod
    tenure_start_year: int | None = None
    effective_from: date | None = None
    effective_until: date | None = None
    engagement_verification_status: VerificationStatus
    engagement_recency: Recency
    currently_engaged: CurrentlyEngaged
    currently_engaged_basis: str
    evidence_grade: Grade | None = None
    confidence: float = Field(ge=0, le=1)
    as_of: date
    stated_at: datetime | None = None
    explanation: str
    supporting_claim_ids: list[str] = Field(default_factory=list)
    rival_claim_ids: list[str] = Field(default_factory=list)
    superseded_by_engagement_id: str | None = None
    run_id: str = Field(exclude=False)
    created_at: datetime = Field(default_factory=utc_now)

    def semantic_record(self) -> dict[str, Any]:
        record = self.model_dump(mode="json")
        record.pop("created_at")
        record.pop("run_id")
        return record
