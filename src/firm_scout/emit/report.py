"""report.md — generated from the directory, never hand-written."""

from __future__ import annotations

from typing import Any

MAX_EXCERPT = 240


def render_report(directory: dict[str, Any]) -> str:
    lines: list[str] = []
    coverage = directory["coverage"]
    lines.append("# Audit provider directory")
    lines.append("")
    lines.append(f"- **Brief**: `{directory['brief_id']}` (`{directory['brief_hash'][:16]}…`)")
    lines.append(f"- **As of**: {directory['as_of']}")
    lines.append(f"- **Methodology release**: `{directory['methodology_release_id']}`")
    lines.append(
        "- **Scope**: "
        + ", ".join(directory["scope"]["jurisdictions"])
        + " · clients: "
        + ", ".join(directory["scope"]["client_types"])
        + " · services: "
        + ", ".join(directory["scope"]["audit_types"])
    )
    lines.append(
        f"- **Evidence floor**: grade {directory['scope']['inclusion_floor']['min_grade']}"
    )
    lines.append("")

    lines.append("## Summary")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|---|---:|")
    lines.append(f"| Documents archived | {coverage['documents_archived']} |")
    lines.append(f"| Evidence claims | {coverage['claims_total']} |")
    lines.append(f"| Grade A claims | {coverage['claims_by_grade']['A']} |")
    lines.append(f"| Audit providers | {coverage['audit_providers']} |")
    lines.append(f"| Audit engagements | {coverage['audit_engagements']} |")
    for status, count in sorted(coverage["providers_by_status"].items()):
        lines.append(f"| Providers — {status} | {count} |")
    lines.append(f"| Unretrievable sources | {coverage['unretrievable_sources']} |")
    lines.append("")

    entity_names = {
        item["insurance_entity_id"]: item["legal_name"]
        for item in directory["insurance_entities"]
    }

    metrics = directory.get("metrics") or {}
    if metrics:
        lines.append("## Metrics")
        lines.append("")
        lines.append("| Metric | Value |")
        lines.append("|---|---:|")
        for key in (
            "entities_requested",
            "entities_verified",
            "entities_needs_evidence",
            "unique_audit_providers",
            "verified_engagements",
            "duplicate_provider_hits",
            "source_failures",
            "entity_failures",
        ):
            lines.append(f"| {key} | {metrics.get(key, 0)} |")
        concentration = metrics.get("provider_concentration", {})
        lines.append(
            f"| provider_concentration — top provider | "
            f"`{concentration.get('top_provider_id') or '—'}` |"
        )
        lines.append(
            f"| provider_concentration — top share | "
            f"{concentration.get('top_provider_share', 0)} |"
        )
        lines.append(
            f"| provider_concentration — HHI | {concentration.get('herfindahl_index', 0)} |"
        )
        lines.append("")

    lines.extend(_summary_table(directory, entity_names))

    lines.append("## Directory")
    lines.append("")
    if not directory["audit_providers"]:
        lines.append("_No audit provider reached a listable state in this run._")
        lines.append("")
    for provider in directory["audit_providers"]:
        lines.append(f"### {provider['display_name']}")
        lines.append("")
        lines.append("| Field | Value |")
        lines.append("|---|---|")
        lines.append(f"| Provider type | `{provider['provider_type']}` |")
        lines.append(
            f"| Provider jurisdiction | `{provider['audit_provider_jurisdiction']}` "
            f"({provider['jurisdiction_basis']}) |"
        )
        lines.append(f"| Listing status | **`{provider['listing_status']}`** |")
        lines.append(f"| Evidence grade | {provider['evidence_grade'] or '—'} |")
        lines.append(f"| Legal name | {provider['legal_name']} |")
        lines.append(
            f"| Network label | {provider['network_ref'] or '—'} — basis "
            f"`{provider['network_mapping_basis'] or 'none'}`, approved "
            f"`{provider['network_mapping_approved']}`. Curation, not evidence; a network is "
            "never a party to an engagement and never affects qualification. |"
        )
        lines.append(f"| Offices in evidence | {', '.join(provider['office_locations']) or '—'} |")
        for registration in provider["registrations"]:
            lines.append(
                f"| Registration | {registration['registry']} "
                f"`{registration['identifier']}` — {registration['status']} |"
            )
        lines.append(f"| Why it qualifies | {provider['listing_explanation']} |")
        lines.append("")

        for engagement in provider["engagements"]:
            entity = entity_names.get(
                engagement["insurance_entity_id"], engagement["insurance_entity_id"]
            )
            lines.append(f"#### Engagement — {entity}")
            lines.append("")
            lines.append("| Field | Value |")
            lines.append("|---|---|")
            lines.append(f"| Insurance entity | {entity} |")
            lines.append(f"| Audit type | `{engagement['audit_type']}` |")
            lines.append(f"| Provider role | `{engagement['provider_role']}` |")
            lines.append(f"| Engagement scope | `{engagement['engagement_scope']}` |")
            lines.append(f"| Audited period | {engagement['fiscal_period']['label']} "
                         f"(ends {engagement['fiscal_period']['end']}) |")
            lines.append(f"| Auditor since | {engagement['tenure_start_year'] or 'unknown'} |")
            lines.append(
                f"| Verification status | **`{engagement['engagement_verification_status']}`** |"
            )
            lines.append(f"| Evidence grade | {engagement['evidence_grade'] or '—'} |")
            lines.append(f"| Recency | `{engagement['engagement_recency']}` "
                         f"(filing stated {(engagement['stated_at'] or '')[:10]}) |")
            lines.append(f"| Currently engaged | **`{engagement['currently_engaged']}`** |")
            lines.append(f"| Basis | {engagement['currently_engaged_basis']} |")
            lines.append(f"| Explanation | {engagement['explanation']} |")
            lines.append("")
            lines.append("**Evidence**")
            lines.append("")
            for evidence in engagement["evidence"]:
                excerpt = evidence["excerpt"] or ""
                if len(excerpt) > MAX_EXCERPT:
                    excerpt = excerpt[:MAX_EXCERPT] + "…"
                locator = ", ".join(
                    f"{key}={value}" for key, value in sorted(evidence["locator"].items())
                )
                lines.append(
                    f"- `{evidence['claim_id']}` · grade **{evidence['grade']}** · "
                    f"`{evidence['subject']}`"
                )
                lines.append(f"  - Excerpt: “{excerpt}”")
                published = evidence["published_at"] or "date not stated by source"
                lines.append(f"  - Source: [{evidence['source_id']}]({evidence['source_url']}) — "
                             f"{evidence['source_publisher']}, published {published}")
                lines.append(f"  - Locator: {locator}")
                lines.append(f"  - Document SHA-256: `{evidence['source_content_hash']}`")
            lines.append("")

        if provider.get("human_review_reasons"):
            lines.append("**Human review required**")
            lines.append("")
            for reason in provider["human_review_reasons"]:
                lines.append(f"- `{reason}`")
            lines.append("")

        if provider["enrichment_gaps"]:
            lines.append("**Optional enrichment not retrieved (recorded, not inferred)**")
            lines.append("")
            for gap in provider["enrichment_gaps"]:
                lines.append(f"- `{gap['field']}` — `{gap['status']}`: {gap['reason']}")
            lines.append("")

    lines.append("## Insurance entities — business classification")
    lines.append("")
    lines.append(
        "Finding the word \"reinsurance\" is not evidence of a reinsurance business: every "
        "insurer buys reinsurance and holds recoverables. Only a filing statement that the "
        "entity **assumes** reinsurance risk puts it in this directory. Ceded-reinsurance "
        "language is recorded as an *observed activity* and never classifies an entity in "
        "either direction: with no positive statement the classification stays `unknown`, "
        "because \"only cedes\" is a conclusion that absence cannot establish."
    )
    lines.append("")
    lines.append(
        "| Entity | Business classification | Reinsurance role | Observed activities | "
        "Verification | Signal | Section | Extraction confidence | Human review |"
    )
    lines.append("|---|---|---|---|---|---|---|--:|---|")
    for entity in directory["insurance_entities"]:
        basis = entity.get("classification_basis") or {}
        review = (
            ", ".join(f"`{reason}`" for reason in entity.get("human_review_reasons", []))
            if entity.get("needs_human_review")
            else "—"
        )
        observed = (
            ", ".join(f"`{item}`" for item in entity.get("observed_reinsurance_activities", []))
            or "—"
        )
        lines.append(
            f"| {entity['legal_name']} | **`{entity['business_classification']}`** | "
            f"`{entity['reinsurance_role']}` | {observed} | "
            f"`{entity['verification_status']}` | "
            f"`{basis.get('signal_id') or '—'}` | `{basis.get('section_id') or '—'}` | "
            f"{basis.get('extraction_confidence', 0)} | {review} |"
        )
    lines.append("")
    lines.append(
        "Declared inputs versus verified semantics. The first two columns are what the "
        "brief asserted and where we looked; they are never checked and never qualify "
        "anybody. The rest is what the filing establishes."
    )
    lines.append("")
    lines.append(
        "| Entity | Declared type (input) | Research scope (input) | Filing regime | "
        "Incorporation (as filed) | Domicile country |"
    )
    lines.append("|---|---|---|---|---|---|")
    for entity in directory["insurance_entities"]:
        lines.append(
            f"| {entity['legal_name']} | `{entity['brief_declared_entity_type']}` | "
            f"`{entity['research_scope_jurisdiction']}` | "
            f"`{entity['filing_regime'] or 'unknown'}` | "
            f"`{entity['entity_incorporation_jurisdiction'] or 'unknown'}` | "
            f"`{entity['entity_domicile_country'] or 'unknown'}` |"
        )
    lines.append("")
    for entity in directory["insurance_entities"]:
        if entity["verification_status"] != "verified":
            lines.append(
                f"- **{entity['legal_name']}** — {entity['verification_explanation']}"
            )
    lines.append("")

    if directory["unretrievable_sources"]:
        lines.append("## Sources that could not be retrieved")
        lines.append("")
        lines.append("| Source | Reason | Consequence |")
        lines.append("|---|---|---|")
        for item in directory["unretrievable_sources"]:
            lines.append(
                f"| `{item['source_id']}` | {item['reason']} | {item['consequence']} |"
            )
        lines.append("")

    lines.append("---")
    lines.append("")
    lines.append(
        "_Generated by firm-scout. Every listed provider is backed by a verbatim excerpt from "
        "an archived primary filing. `currently_engaged` is reported separately from recency: a "
        "recent filing evidences a completed audit, not a continuing appointment._"
    )
    lines.append("")
    return "\n".join(lines)


def _summary_table(directory: dict[str, Any], entity_names: dict[str, str]) -> list[str]:  # noqa: C901
    """One row per audit firm — the listing a reader actually wants."""
    rows = [
        provider
        for provider in directory["audit_providers"]
        if provider["provider_type"] == "firm" and provider["engagements"]
    ]
    if not rows:
        return []
    entity_classes = {
        item["insurance_entity_id"]: item["business_classification"]
        for item in directory["insurance_entities"]
    }
    lines = ["## Audit firms — summary", ""]
    lines.append(
        "| Audit firm | PCAOB Firm ID | Network (curated, unapproved) | Provider jurisdiction | "
        "Reinsurance entities audited | Entities | Client classification | Periods | "
        "Offices observed | Evidence grade | Extraction confidence | Currently engaged |"
    )
    lines.append("|---|---|---|---|---:|---|---|---|---|:--:|--:|---|")
    for provider in sorted(
        rows, key=lambda item: (-len(item["engagements"]), item["display_name"])
    ):
        engagements = provider["engagements"]
        firm_ids = sorted(
            {
                registration["identifier"]
                for registration in provider["registrations"]
                if registration["registry"] == "PCAOB"
            }
        )
        entities = sorted(
            {
                entity_names.get(item["insurance_entity_id"], item["insurance_entity_id"])
                for item in engagements
            }
        )
        classes = sorted(
            {
                entity_classes.get(item["insurance_entity_id"], "unknown")
                for item in engagements
            }
        )
        periods = sorted({item["fiscal_period"]["label"] for item in engagements})
        offices = provider["office_locations"] or ["—"]
        engaged: dict[str, int] = {}
        for item in engagements:
            engaged[item["currently_engaged"]] = engaged.get(item["currently_engaged"], 0) + 1
        engaged_text = ", ".join(f"`{state}` x{count}" for state, count in sorted(engaged.items()))
        confidences = [
            item["confidence"] for item in engagements if item["confidence"] is not None
        ]
        lines.append(
            f"| {provider['display_name']} | {', '.join(firm_ids) or '—'} | "
            f"{provider['network_ref'] or '—'} | `{provider['audit_provider_jurisdiction']}` | "
            f"{len(engagements)} | {'; '.join(entities)} | "
            f"{'; '.join(f'`{item}`' for item in classes)} | {', '.join(periods)} | "
            f"{'; '.join(offices)} | {provider['evidence_grade'] or '—'} | "
            f"{min(confidences) if confidences else '—'} | {engaged_text} |"
        )
    lines.append("")
    lines.append(
        "_`currently_engaged` is never inferred from a recent filing. Every row above is "
        "backed by the per-engagement evidence listed below._"
    )
    lines.append("")
    return lines
