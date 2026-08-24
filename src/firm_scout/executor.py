"""Run orchestration: brief -> archived documents -> claims -> records -> artifacts."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import uuid4

from firm_scout.brief import Brief, BriefEntity, load_brief
from firm_scout.claims import build_claim, semantic_claim_record
from firm_scout.documents import DocumentStore, SourceDocumentRecord
from firm_scout.emit.directory import build_directory
from firm_scout.emit.report import render_report
from firm_scout.evidence.models import EvidenceClaim, Grade
from firm_scout.evidence.run_artifacts import (
    artifact_inventory,
    code_state,
    prepare_immutable_run_dir,
)
from firm_scout.extract.classify import Classification, ClassificationRules, classify
from firm_scout.extract.rules import ExtractedFact, ExtractionRules, apply_rule
from firm_scout.identity import NetworkRegistry, member_firm_provider_id
from firm_scout.qualify import guard
from firm_scout.qualify.engine import (
    ClaimIndex,
    assess_currently_engaged,
    assess_engagement_evidence,
    assess_listing,
    assess_recency,
    controls_hash,
    load_controls,
)
from firm_scout.records import (
    Affiliation,  # noqa: F401 - part of the record vocabulary, used by tests
    AuditEngagement,
    AuditProvider,
    AuditType,
    BusinessClassification,
    EngagementScope,
    FiscalPeriod,
    InsuranceEntity,
    InsuranceEntityType,
    ListingStatus,
    ProviderRole,
    ProviderType,
    PublicIdentifier,
    Registration,
    ReinsuranceRole,
    VerificationStatus,
)
from firm_scout.sources.edgar import (
    EdgarClient,
    SourceUnavailable,
    latest_filing,
    parse_submissions,
)

CONFIG_DIR = Path(__file__).resolve().parents[2] / "config"


@dataclass
class RunPaths:
    controls: Path
    extraction_rules: Path
    networks: Path
    classification_rules: Path

    @staticmethod
    def default() -> RunPaths:
        return RunPaths(
            controls=CONFIG_DIR / "qualification_controls.yaml",
            extraction_rules=CONFIG_DIR / "extraction_rules.yaml",
            networks=CONFIG_DIR / "networks.yaml",
            classification_rules=CONFIG_DIR / "classification_rules.yaml",
        )


@dataclass
class RunResult:
    output_dir: Path
    run_id: str
    directory: dict[str, Any]
    semantic_digest: str


def execute(
    *,
    brief_path: Path,
    output_dir: Path,
    as_of: date,
    fixture_dir: Path | None = None,
    user_agent: str | None = None,
    run_id: str | None = None,
    now: datetime | None = None,
    paths: RunPaths | None = None,
    repo_root: Path | None = None,
) -> RunResult:
    paths = paths or RunPaths.default()
    repo_root = repo_root or Path(__file__).resolve().parents[2]
    brief, brief_hash = load_brief(brief_path)
    controls = load_controls(paths.controls)
    rules = ExtractionRules(paths.extraction_rules)
    networks = NetworkRegistry(paths.networks)
    classification_rules = ClassificationRules(paths.classification_rules)

    run_id = run_id or f"firmscout-run-{uuid4().hex}"
    started_at = now or datetime.now(UTC)
    # Captured ONCE, before this run writes anything. Runs land inside the repo,
    # so recomputing it per artifact would hash the run's own output and make the
    # manifest and the index disagree about the code that produced them.
    captured_code_state = code_state(repo_root)
    output_dir = prepare_immutable_run_dir(output_dir.resolve())
    store = DocumentStore(output_dir / "documents")
    fixtures = DocumentStore(fixture_dir.resolve(), read_only=True) if fixture_dir else None
    client = EdgarClient(store, fixtures=fixtures, user_agent=user_agent, now=started_at)

    claims: list[EvidenceClaim] = []
    entities: list[InsuranceEntity] = []
    providers: dict[str, AuditProvider] = {}
    engagements: list[AuditEngagement] = []
    provider_claim_ids: dict[str, set[str]] = {}
    network_ids: set[str] = set()
    networks_used: dict[str, Any] = {}

    duplicate_provider_hits = 0
    for brief_entity in brief.insurance_entities:
        # Entity isolation: one bad seed must never cost the other nine.
        try:
            entity_claims, facts_by_rule, documents, classification = _gather_entity(
                client=client,
                brief_entity=brief_entity,
                rules=rules,
                classification_rules=classification_rules,
                run_id=run_id,
                release=controls["methodology_release_id"],
            )
            entity = _build_entity(
                brief_entity=brief_entity,
                claims=entity_claims,
                facts_by_rule=facts_by_rule,
                classification=classification,
            )
        except Exception as error:  # noqa: BLE001 - one seed must not abort the run
            client.ledger.record_entity_failure(
                brief_entity.insurance_entity_id, type(error).__name__, str(error)
            )
            entities.append(_failed_entity(brief_entity, type(error).__name__, str(error)))
            continue

        claims.extend(entity_claims)
        entities.append(entity)

        auditor_fact = facts_by_rule.get("auditor_name")
        if auditor_fact is None or entity.verification_status != VerificationStatus.VERIFIED:
            continue

        firm_id_fact = facts_by_rule.get("auditor_firm_id")
        firm_id = str(firm_id_fact.value) if firm_id_fact else None
        provider_id = member_firm_provider_id(firm_id, str(auditor_fact.value))
        network_ref = networks.network_for(firm_id, str(auditor_fact.value))
        if network_ref:
            network = networks.network(network_ref)
            if network:
                networks_used[network_ref] = network.model_dump(mode="json")
                network_ids.add(network_ref)

        location_fact = facts_by_rule.get("auditor_location")
        registration = (
            Registration(
                registry="PCAOB",
                identifier=firm_id,
                status="firm_id_disclosed_in_filing",
                claim_id=_claim_id_of(entity_claims, firm_id_fact),
            )
            if firm_id and firm_id_fact
            else None
        )
        existing = providers.get(provider_id)
        if existing is None:
            provider = AuditProvider(
                audit_provider_id=provider_id,
                provider_type=ProviderType.FIRM,
                legal_name=str(auditor_fact.value),
                display_name=str(auditor_fact.value),
                network_ref=network_ref,
                network_mapping_basis="curated" if network_ref else None,
                network_mapping_approved=False,
                needs_human_review=True,
                human_review_reasons=_provider_review_reasons(network_ref),
                # Filing a 10-K with the SEC says nothing about where the audit
                # firm is established, and a signing office is not a legal
                # jurisdiction. No independent source was consulted here.
                audit_provider_jurisdiction="unknown",
                jurisdiction_basis="no_independent_source_consulted",
                office_locations=[str(location_fact.value)] if location_fact else [],
                registrations=[registration] if registration else [],
                audit_types=[AuditType.EXTERNAL_FINANCIAL_AUDIT],
                listing_status=ListingStatus.NEEDS_EVIDENCE,
                listing_explanation="Not assessed yet.",
                enrichment_gaps=_enrichment_gaps(),
                created_at=started_at,
            )
        else:
            # Same PCAOB firm id seen again: one provider, more engagements.
            duplicate_provider_hits += 1
            provider = _merge_provider(
                existing,
                legal_name=str(auditor_fact.value),
                office=str(location_fact.value) if location_fact else None,
                registration=registration,
                network_ref=network_ref,
            )
        providers[provider_id] = provider
        provider_claim_ids.setdefault(provider_id, set())

        engagement = _build_engagement(
            controls=controls,
            brief=brief,
            entity=entity,
            provider=provider,
            claims=entity_claims,
            facts_by_rule=facts_by_rule,
            documents=documents,
            as_of=as_of,
            run_id=run_id,
            started_at=started_at,
        )
        if engagement is not None:
            engagements.append(engagement)
            provider_claim_ids[provider_id].update(engagement.supporting_claim_ids)

    # Qualification reads the VERIFIED classification only. The brief's declared
    # type is an input hypothesis and must never move a provider to qualified.
    verified_clients = {
        entity.insurance_entity_id: {
            "verification_status": entity.verification_status.value,
            "reinsurance_role": entity.reinsurance_role.value,
            "business_classification": entity.business_classification.value,
        }
        for entity in entities
    }
    for provider_id, provider in providers.items():
        own = [item for item in engagements if item.audit_provider_id == provider_id]
        status, explanation, grade = assess_listing(
            controls=controls,
            brief=brief,
            engagements=own,
            clients=verified_clients,
            provider=provider,
        )
        providers[provider_id] = provider.model_copy(
            update={
                "listing_status": status,
                "listing_explanation": explanation,
                "evidence_grade": Grade(grade) if grade else None,
                "supporting_claim_ids": sorted(provider_claim_ids[provider_id]),
                "rival_claim_ids": sorted(
                    {item for engagement in own for item in engagement.rival_claim_ids}
                ),
            }
        )

    provider_list = [providers[key] for key in sorted(providers)]
    guard.verify_directory(
        providers=provider_list,
        engagements=engagements,
        claims=claims,
        network_ids=network_ids,
        min_grade=brief.inclusion_floor.min_grade.value,
    )

    metrics = _metrics(
        brief=brief,
        entities=entities,
        providers=list(providers.values()),
        engagements=engagements,
        ledger=client.ledger,
        duplicate_provider_hits=duplicate_provider_hits,
    )
    directory = build_directory(
        brief=brief,
        brief_hash=brief_hash,
        run_id=run_id,
        as_of=as_of,
        methodology_release_id=controls["methodology_release_id"],
        entities=entities,
        providers=provider_list,
        engagements=engagements,
        networks=list(networks_used.values()),
        claims=claims,
        ledger=client.ledger,
        generated_at=started_at,
        metrics=metrics,
    )
    guard.verify_no_placeholders(directory)

    semantic = _semantic_payload(
        directory=directory,
        documents=client.ledger.documents,
        claims=claims,
        entities=entities,
        providers=provider_list,
        engagements=engagements,
    )
    semantic_digest = sha256(
        json.dumps(semantic, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()

    manifest = {
        "schema_version": "1.0",
        "run_id": run_id,
        "run_kind": "audit_provider_directory",
        "brief_id": brief.brief_id,
        "brief_hash": brief_hash,
        "methodology_release_id": controls["methodology_release_id"],
        "as_of": as_of.isoformat(),
        "mode": "offline_fixture" if fixture_dir else "live",
        "started_at": started_at.isoformat(),
        "completed_at": (now or datetime.now(UTC)).isoformat(),
        "controls_hash": controls_hash(paths.controls),
        "extraction_rules_hash": rules.rules_hash,
        "extraction_rules_version": rules.version,
        "classification_rules_hash": classification_rules.rules_hash,
        "classification_rules_version": classification_rules.version,
        "network_registry_version": networks.version,
        "semantic_digest": semantic_digest,
        "counters": directory["coverage"],
        "metrics": metrics,
        "unretrievable_sources": client.ledger.unretrievable,
        "entity_failures": client.ledger.entity_failures,
        "scope_guards": {
            "fan_out": False,
            "provider_first_discovery": False,
            "llm_extraction": False,
            "jurisdictions": brief.jurisdictions,
        },
        "code": captured_code_state,
    }

    _write_json(output_dir / "run_manifest.json", manifest)
    _write_jsonl(
        output_dir / "source_documents.jsonl",
        [item.model_dump(mode="json") for item in client.ledger.documents],
    )
    _write_jsonl(
        output_dir / "evidence_claims.jsonl", [item.evaluation_record() for item in claims]
    )
    _write_jsonl(
        output_dir / "insurance_entities.jsonl", [item.model_dump(mode="json") for item in entities]
    )
    _write_jsonl(
        output_dir / "audit_providers.jsonl",
        [item.model_dump(mode="json") for item in provider_list],
    )
    _write_jsonl(
        output_dir / "audit_engagements.jsonl",
        [item.model_dump(mode="json") for item in engagements],
    )
    _write_json(output_dir / "audit_directory.json", directory)
    _write_text(output_dir / "report.md", render_report(directory))
    _write_json(
        output_dir / "run_index.json",
        {
            "run_id": run_id,
            "brief_id": brief.brief_id,
            "semantic_digest": semantic_digest,
            "artifacts": artifact_inventory(output_dir, exclude={"run_index.json"}),
            "code": captured_code_state,
        },
    )
    return RunResult(
        output_dir=output_dir, run_id=run_id, directory=directory, semantic_digest=semantic_digest
    )


# -- gathering -------------------------------------------------------------


def _gather_entity(
    *,
    client: EdgarClient,
    brief_entity: BriefEntity,
    rules: ExtractionRules,
    classification_rules: ClassificationRules,
    run_id: str,
    release: str,
) -> tuple[
    list[EvidenceClaim],
    dict[str, ExtractedFact],
    dict[str, SourceDocumentRecord],
    Classification | None,
]:
    claims: list[EvidenceClaim] = []
    facts: dict[str, ExtractedFact] = {}
    documents: dict[str, SourceDocumentRecord] = {}
    if not brief_entity.sec_cik:
        return claims, facts, documents, None

    try:
        submissions_doc = client.submissions(brief_entity.sec_cik)
    except SourceUnavailable as error:
        client.ledger.record_failure(error, "offline" if client.offline else "live")
        return claims, facts, documents, None

    documents["submissions"] = submissions_doc.record
    for rule in rules.for_source("submissions"):
        fact = apply_rule(rule, submissions_doc.content, submissions_doc.record.source_id)
        if fact is not None:
            facts[rule["id"]] = fact
            claims.append(
                build_claim(
                    fact,
                    submissions_doc.record,
                    run_id=run_id,
                    methodology_release_id=release,
                )
            )

    submissions = parse_submissions(submissions_doc.content)
    filing = latest_filing(submissions, "10-K")
    if filing is None:
        client.ledger.record_failure(
            SourceUnavailable(
                f"sec-10k-{brief_entity.insurance_entity_id}", None, "no 10-K in recent filings"
            ),
            "offline" if client.offline else "live",
        )
        return claims, facts, documents, None

    try:
        report = client.filing_document(
            cik=brief_entity.sec_cik,
            accession=filing.accession,
            document=filing.primary_document,
            form=filing.form,
            filed_at=filing.filed_at,
        )
    except SourceUnavailable as error:
        client.ledger.record_failure(error, "offline" if client.offline else "live")
        return claims, facts, documents, None

    documents["annual_report"] = report.record
    documents["annual_report_ref"] = report.record
    facts["__filing__"] = ExtractedFact(
        rule_id="__filing__",
        subject="__filing__",
        statement="",
        value=filing,
        grade="A",
        excerpt=None,  # type: ignore[arg-type]
        source_id=report.record.source_id,
        groups={},
    )

    template: dict[str, str] = {}
    ordered = _ordered_report_rules(rules)
    resolved: set[str] = set()
    for rule in ordered:
        if rule.get("fallback_for") and rule["fallback_for"] in resolved:
            continue
        fact = apply_rule(rule, report.content, report.record.source_id, template)
        if fact is None:
            continue
        if rule["id"] == "auditor_name":
            template["auditor_name"] = str(fact.value)
        resolved.add(rule["id"])
        facts[rule["id"]] = fact
        effective_from = None
        if "since_year" in fact.groups:
            effective_from = None  # year-only tenure is carried as tenure_start_year
        claims.append(
            build_claim(
                fact,
                report.record,
                run_id=run_id,
                methodology_release_id=release,
                effective_from=effective_from,
            )
        )

    classification = classify(
        report.content, classification_rules, legal_name=brief_entity.legal_name
    )
    if classification.excerpt is not None:
        fact = ExtractedFact(
            rule_id=f"classification:{classification.signal_id}",
            subject="insurance_entity.business_classification",
            statement=(
                "The registrant's own annual report states that it "
                f"{classification.reinsurance_role.replace('_', ' ')} "
                f"({classification.business_classification})."
            ),
            value=classification.business_classification,
            grade="A",
            excerpt=classification.excerpt,
            source_id=report.record.source_id,
            groups={},
            extraction_confidence=classification.extraction_confidence,
        )
        facts["business_classification"] = fact
        claims.append(
            build_claim(fact, report.record, run_id=run_id, methodology_release_id=release)
        )
    return claims, facts, documents, classification


def _ordered_report_rules(rules: ExtractionRules) -> list[dict[str, Any]]:
    """auditor_name first: the signature-block rule templates on its value."""
    report_rules = rules.for_source("annual_report")
    return sorted(report_rules, key=lambda rule: 0 if rule["id"] == "auditor_name" else 1)


# -- record construction ---------------------------------------------------


def _build_entity(
    *,
    brief_entity: BriefEntity,
    claims: list[EvidenceClaim],
    facts_by_rule: dict[str, ExtractedFact],
    classification: Classification | None,
) -> InsuranceEntity:
    """Verification needs a positive statement that the entity ASSUMES risk.

    A grade A filing does not make a semantically wrong reading valid: ceded
    reinsurance, recoverables and "our reinsurers" describe reinsurance the
    entity BUYS, and never put it in this directory.
    """
    cik_claim = _claim_for_subject(claims, "insurance_entity.public_identifier.sec_cik")
    incorporation = facts_by_rule.get("registrant_state_of_incorporation")
    supporting = [
        claim.claim_id for claim in claims if claim.subject.startswith("insurance_entity")
    ]

    business = (
        BusinessClassification(classification.business_classification)
        if classification
        else BusinessClassification.UNKNOWN
    )
    role = (
        ReinsuranceRole(classification.reinsurance_role)
        if classification
        else ReinsuranceRole.UNKNOWN
    )
    review_reasons = list(classification.human_review_reasons) if classification else []

    missing: list[str] = []
    if not cik_claim:
        missing.append("SEC public identifier")
    if role is not ReinsuranceRole.ASSUMES_REINSURANCE_RISK:
        missing.append(
            "a primary-source statement that the entity assumes reinsurance risk "
            f"(declared as '{brief_entity.brief_declared_entity_type}' in the brief; "
            f"verified classification: {business.value})"
        )

    if not missing:
        status = VerificationStatus.VERIFIED
        explanation = (
            "The registrant is identified by its SEC Central Index Key and its own annual "
            f"report states that it assumes reinsurance risk ({business.value}, signal "
            f"'{classification.signal_id}' in section '{classification.section_id}')."
        )
    else:
        status = VerificationStatus.NEEDS_EVIDENCE
        explanation = (
            "Missing: " + "; ".join(missing) + ". Recorded as missing evidence, not as a "
            "statement that the entity fails to qualify."
        )

    return InsuranceEntity(
        insurance_entity_id=brief_entity.insurance_entity_id,
        legal_name=brief_entity.legal_name,
        brief_declared_entity_type=InsuranceEntityType(
            brief_entity.brief_declared_entity_type
        ),
        research_scope_jurisdiction=brief_entity.research_scope_jurisdiction,
        # Filing a 10-K proves a filing regime, not a domicile.
        filing_regime="US_SEC",
        entity_domicile_country=None,
        entity_incorporation_jurisdiction=(
            str(incorporation.value) if incorporation else None
        ),
        business_classification=business,
        reinsurance_role=role,
        classification_basis=classification.basis() if classification else {},
        # What the filing lets us OBSERVE, kept apart from what it lets us
        # CONCLUDE. Observed ceding activity is not a business classification.
        observed_reinsurance_activities=(
            sorted(classification.observed_activities) if classification else []
        ),
        needs_human_review=bool(review_reasons),
        human_review_reasons=sorted(review_reasons),
        domiciliary_state=brief_entity.domiciliary_state,
        regulator=(
            {"name": brief_entity.regulator_name, "basis": "brief_declared", "claim_id": None}
            if brief_entity.regulator_name
            else None
        ),
        public_identifiers=(
            [
                PublicIdentifier(
                    scheme="SEC_CIK", value=str(cik_claim.value), claim_id=cik_claim.claim_id
                )
            ]
            if cik_claim
            else []
        ),
        parent_entity_id=brief_entity.parent_entity_id,
        verification_status=status,
        verification_explanation=explanation,
        supporting_claim_ids=sorted(supporting),
    )


def _build_engagement(
    *,
    controls: dict[str, Any],
    brief: Brief,
    entity: InsuranceEntity,
    provider: AuditProvider,
    claims: list[EvidenceClaim],
    facts_by_rule: dict[str, ExtractedFact],
    documents: dict[str, SourceDocumentRecord],
    as_of: date,
    run_id: str,
    started_at: datetime,
) -> AuditEngagement | None:
    filing = facts_by_rule.get("__filing__")
    if filing is None:
        return None
    report_document = documents.get("annual_report")
    if report_document is None:
        return None

    index = ClaimIndex(claims)
    assessment = assess_engagement_evidence(
        controls=controls, index=index, audit_type=AuditType.EXTERNAL_FINANCIAL_AUDIT.value
    )
    scope_map = controls["engagement_scope_by_source_form"]
    scope = EngagementScope(scope_map.get(filing.value.form, EngagementScope.UNKNOWN.value))
    period_end = date.fromisoformat(filing.value.period_of_report)
    stated_at = date.fromisoformat(filing.value.filed_at)
    superseded = False
    recency = assess_recency(
        controls=controls, brief=brief, stated_at=stated_at, as_of=as_of, superseded=superseded
    )
    currently_engaged, basis = assess_currently_engaged(
        controls=controls,
        index=index,
        min_grade=brief.inclusion_floor.min_grade.value,
        as_of=as_of,
        superseded=superseded,
    )
    tenure = facts_by_rule.get("auditor_signature_block") or facts_by_rule.get(
        "auditor_tenure_fallback"
    )
    tenure_year = (
        int(tenure.groups["since_year"])
        if tenure and "since_year" in tenure.groups
        else None
    )

    engagement_id = "eng-" + sha256(
        "\x1f".join(
            [
                provider.audit_provider_id,
                entity.insurance_entity_id,
                AuditType.EXTERNAL_FINANCIAL_AUDIT.value,
                filing.value.accession,
            ]
        ).encode("utf-8")
    ).hexdigest()[:16]

    return AuditEngagement(
        audit_engagement_id=engagement_id,
        audit_provider_id=provider.audit_provider_id,
        insurance_entity_id=entity.insurance_entity_id,
        audit_type=AuditType.EXTERNAL_FINANCIAL_AUDIT,
        provider_role=ProviderRole.AUDITOR_OF_RECORD,
        engagement_scope=scope,
        # The office belongs to THIS filing, not to the merged provider: reusing
        # provider.office_locations[0] would stamp one firm's New York office on
        # an engagement its Richmond office actually signed.
        provider_location=(
            str(facts_by_rule["auditor_location"].value)
            if "auditor_location" in facts_by_rule
            else None
        ),
        fiscal_period=FiscalPeriod(label=f"FY{period_end.year}", start=None, end=period_end),
        tenure_start_year=tenure_year,
        effective_from=None,
        effective_until=None,
        engagement_verification_status=assessment.verification_status,
        engagement_recency=recency,
        currently_engaged=currently_engaged,
        currently_engaged_basis=basis,
        evidence_grade=(
            Grade(assessment.evidence_grade) if assessment.evidence_grade else None
        ),
        # Source grade and extraction confidence are different numbers. A grade A
        # filing read by a weak pattern is still a weak reading.
        confidence=(
            min(
                (
                    claim.confidence
                    for claim in claims
                    if claim.claim_id in assessment.supporting_claim_ids
                ),
                default=0.0,
            )
            if assessment.verification_status == VerificationStatus.VERIFIED
            else 0.0
        ),
        as_of=as_of,
        stated_at=datetime.combine(stated_at, datetime.min.time(), tzinfo=UTC),
        explanation=assessment.explanation,
        supporting_claim_ids=assessment.supporting_claim_ids,
        rival_claim_ids=assessment.rival_claim_ids,
        superseded_by_engagement_id=None,
        run_id=run_id,
        created_at=started_at,
    )


def _provider_review_reasons(network_ref: str | None) -> list[str]:
    reasons = ["audit_provider_jurisdiction_unknown_no_independent_source"]
    if network_ref:
        reasons.append("network_mapping_is_curated_and_not_approved")
    return sorted(reasons)


def _merge_provider(
    existing: AuditProvider,
    *,
    legal_name: str,
    office: str | None,
    registration: Registration | None,
    network_ref: str | None,
) -> AuditProvider:
    """Fold another filing's view of the SAME member firm into one provider.

    Identity is the PCAOB firm id, so a second filing adds offices, registrations
    and name renderings; it never forks the provider and never merges two firm
    ids that happen to share a network.
    """
    offices = sorted({*existing.office_locations, *( [office] if office else [] )})
    seen = {(item.registry, item.identifier) for item in existing.registrations}
    registrations = list(existing.registrations)
    if registration and (registration.registry, registration.identifier) not in seen:
        registrations.append(registration)
    aliases = set(existing.aliases)
    if legal_name != existing.legal_name:
        aliases.add(legal_name)
    return existing.model_copy(
        update={
            "office_locations": offices,
            "registrations": registrations,
            "aliases": sorted(aliases),
            "network_ref": existing.network_ref or network_ref,
        }
    )


def _failed_entity(brief_entity: BriefEntity, error_type: str, detail: str) -> InsuranceEntity:
    """A seed that blew up is missing evidence, never an excluded entity."""
    return InsuranceEntity(
        insurance_entity_id=brief_entity.insurance_entity_id,
        legal_name=brief_entity.legal_name,
        brief_declared_entity_type=InsuranceEntityType(
            brief_entity.brief_declared_entity_type
        ),
        research_scope_jurisdiction=brief_entity.research_scope_jurisdiction,
        domiciliary_state=brief_entity.domiciliary_state,
        parent_entity_id=brief_entity.parent_entity_id,
        verification_status=VerificationStatus.NEEDS_EVIDENCE,
        verification_explanation=(
            f"Processing this entity failed ({error_type}: {detail[:160]}). Recorded as "
            "missing evidence, not as a statement that the entity fails to qualify."
        ),
    )


def _metrics(
    *,
    brief: Brief,
    entities: list[InsuranceEntity],
    providers: list[AuditProvider],
    engagements: list[AuditEngagement],
    ledger: Any,
    duplicate_provider_hits: int,
) -> dict[str, Any]:
    verified_engagements = [
        item
        for item in engagements
        if item.engagement_verification_status == VerificationStatus.VERIFIED
    ]
    per_provider: dict[str, int] = {}
    for item in verified_engagements:
        per_provider[item.audit_provider_id] = per_provider.get(item.audit_provider_id, 0) + 1
    total = len(verified_engagements)
    top = max(per_provider.items(), key=lambda pair: (pair[1], pair[0])) if per_provider else None
    return {
        "entities_requested": len(brief.insurance_entities),
        "entities_verified": sum(
            item.verification_status == VerificationStatus.VERIFIED for item in entities
        ),
        "entities_needs_evidence": sum(
            item.verification_status == VerificationStatus.NEEDS_EVIDENCE for item in entities
        ),
        "unique_audit_providers": len(providers),
        "verified_engagements": total,
        "duplicate_provider_hits": duplicate_provider_hits,
        "source_failures": len(ledger.unretrievable),
        "entity_failures": len(ledger.entity_failures),
        "provider_concentration": {
            "engagements_per_provider": dict(sorted(per_provider.items())),
            "top_provider_id": top[0] if top else None,
            "top_provider_engagements": top[1] if top else 0,
            "top_provider_share": round(top[1] / total, 4) if top and total else 0.0,
            "herfindahl_index": (
                round(sum((count / total) ** 2 for count in per_provider.values()), 4)
                if total
                else 0.0
            ),
        },
    }


def _enrichment_gaps() -> list[dict[str, str]]:
    return [
        {
            "field": "pcaob_registration_status",
            "status": "needs_evidence",
            "reason": "PCAOB registration was not queried in this slice; the filing discloses "
            "the firm id but not the registration status at the as_of date.",
        },
        {
            "field": "engagement_partner",
            "status": "needs_evidence",
            "reason": "PCAOB Form AP was not retrieved in this slice.",
        },
        {
            "field": "appointed_actuary",
            "status": "needs_evidence",
            "reason": "The Statement of Actuarial Opinion is not part of the SEC filing set.",
        },
    ]


def _claim_for_subject(claims: list[EvidenceClaim], subject: str) -> EvidenceClaim | None:
    return next((claim for claim in claims if claim.subject == subject), None)


def _claim_id_of(claims: list[EvidenceClaim], fact: ExtractedFact | None) -> str | None:
    if fact is None:
        return None
    from firm_scout.claims import claim_id_for

    target = claim_id_for(fact)
    return target if any(claim.claim_id == target for claim in claims) else None


def _semantic_payload(
    *,
    directory: dict[str, Any],
    documents: list[SourceDocumentRecord],
    claims: list[EvidenceClaim],
    entities: list[InsuranceEntity],
    providers: list[AuditProvider],
    engagements: list[AuditEngagement],
) -> dict[str, Any]:
    """Everything that must be identical between two runs of the same inputs."""
    semantic_directory = _scrub(
        json.loads(json.dumps(directory, default=str)), {"run_id", "generated_at", "created_at"}
    )
    return {
        "directory": semantic_directory,
        "documents": [item.semantic_record() for item in documents],
        "claims": [semantic_claim_record(item) for item in claims],
        "entities": [item.model_dump(mode="json") for item in entities],
        "providers": [item.semantic_record() for item in providers],
        "engagements": [item.semantic_record() for item in engagements],
    }


def _scrub(node: Any, keys: set[str]) -> Any:
    """Drop per-run bookkeeping wherever it appears, at any depth."""
    if isinstance(node, dict):
        return {key: _scrub(value, keys) for key, value in node.items() if key not in keys}
    if isinstance(node, list):
        return [_scrub(item, keys) for item in node]
    return node


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


def _write_jsonl(path: Path, payloads: list[dict[str, Any]]) -> None:
    path.write_text(
        "".join(json.dumps(item, sort_keys=True, default=str) + "\n" for item in payloads),
        encoding="utf-8",
    )
    os.chmod(path, 0o600)


def _write_text(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    os.chmod(path, 0o600)


__all__ = ["execute", "RunResult", "RunPaths", "load_brief"]
