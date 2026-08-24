# firm-scout

Builds a **verifiable directory of audit providers** — the accounting firms that
audit insurance and reinsurance companies — from public SEC filings.

Every row is backed by a verbatim excerpt from an archived primary document,
with a locator that replays that excerpt from the stored bytes, the source URL
and the document's SHA-256. Nothing is inferred, and there is no LLM anywhere in
the extraction or the judgement.

```
$ firm-scout run --brief config/brief.reinsurance-n10.json \
    --output-dir runs/n10 --as-of 2026-08-21

| Audit firm                 | PCAOB | Entities audited | Grade | Currently engaged |
|----------------------------|-------|-----------------:|-------|-------------------|
| KPMG LLP                   |   185 |                2 |   A   | unknown ×2        |
| PricewaterhouseCoopers LLP |   238 |                2 |   A   | unknown ×2        |
| Deloitte & Touche LLP      |    34 |                1 |   A   | unknown ×1        |
| ...                        |       |                  |       |                   |
```

## How it works

**Entity-first traversal, not search.** You give it insurance entities (name +
SEC CIK). It fetches their filings and the audit providers appear *because a
primary document names them*. There is no crawling and no "find me audit firms"
query — that is what produces directories full of marketing pages.

```
brief (name + CIK)
  └─ EDGAR company submissions ─────────▶ CIK, incorporation, filing index
      └─ latest 10-K ──────────────────▶ dei:AuditorName / AuditorFirmId / AuditorLocation
          ├─ audit report signature ───▶ "/s/ FIRM … We have served as the Company's
          │                              auditor since YYYY."
          └─ Item 1 Business ──────────▶ does this entity ASSUME reinsurance risk?
```

## Three ideas worth stealing

**1. Semantic classification, not keyword matching.** Finding the string
`reinsur` proves nothing: every insurer buys reinsurance, holds reinsurance
recoverables and names its reinsurers. Only an affirmative statement that the
entity *assumes* reinsurance risk puts it in the directory. Ceded-reinsurance
language is recorded as an **observed activity** and never classifies an entity
in either direction — with no positive statement the classification stays
`unknown`, because "only cedes" is a conclusion that absence cannot establish.

The four excerpts that fooled an earlier version are now regression tests:

| Real excerpt | Verdict |
|---|---|
| *"reinsurance recoverables are ceded to highly rated … reinsurers"* | not a reinsurer |
| *"retrocessional protections purchased by us are exhausted"* | not a reinsurer |
| *"unable to renew or replace its existing reinsurance coverage"* | not a reinsurer |
| *"Reinsurance is an arrangement under which an insurance company, the reinsurer, agrees to indemnify…"* | a textbook definition, not a self-description |

Classification searches **Item 1 Business** first, then segment descriptions.
Risk Factors and recoverables notes are not classification sources: they discuss
reinsurance the registrant buys.

**2. Three orthogonal axes per engagement.** Conflating them is how directories
end up claiming a firm is "the current auditor" because a filing is recent:

| Field | Question |
|---|---|
| `engagement_verification_status` | Is the relationship evidenced at all? |
| `engagement_recency` | How old is the **filing** — not the relationship? |
| `currently_engaged` | Does the relationship hold at `as_of`? |

`currently_engaged` is **never** `true` because a filing is recent. A 10-K proves
an audit of a completed fiscal year, not a continuing appointment, so it stays
`unknown` until a source says otherwise.

**3. Declared inputs never masquerade as findings.** Fields are named for what
they are:

| Field | Meaning | Verified |
|---|---|:--:|
| `brief_declared_entity_type` | The analyst's hypothesis when writing the brief | ❌ |
| `research_scope_jurisdiction` | Where we *looked* | ❌ |
| `filing_regime` | The system the filing came from (`US_SEC`) | observed |
| `entity_incorporation_jurisdiction` | Incorporation code exactly as filed | observed |
| `entity_domicile_country` | Real domicile — needs its own source, so `null` here | ⛔ |
| `business_classification` | What the filing says the entity **is** | ✅ |
| `reinsurance_role` | Whether it assumes reinsurance risk | ✅ |

Qualification reads only the verified fields. A seed the brief calls a
"reinsurer" whose filing never confirms it qualifies nobody.

## The identity ladder

Only two rungs are providers:

| Level | A provider? | Anchored on |
|---|:--:|---|
| Global network | **no** — a label, never a party to an engagement | nothing |
| **Member firm / legal entity** | **yes** | its **PCAOB Firm ID** |
| Local office | no — an attribute of the engagement | the filing |
| **Named professional** | **yes** | Form AP / actuarial opinion *(not implemented)* |

Two member firms of one network stay two providers: `Deloitte & Touche LLP`
(PCAOB 34) and `Deloitte Ltd.` (PCAOB 5230) are never merged. Deduplication is
by firm id, not by name, so one firm auditing three entities is one provider
with three engagements, accumulating offices, registrations and claims.

## Absence is never a negative

Anything missing is `needs_evidence`. `excluded` requires a positive basis — an
explicit instruction in the brief, or a grade A/B claim. A source that failed to
load is recorded in `unretrievable_sources`, never turned into a verdict.

## Install and run

```bash
python3 -m venv .venv && ./.venv/bin/pip install -e ".[dev]"
```

Offline and reproducible — no network, runs against archived documents:

```bash
firm-scout run \
  --brief config/brief.reinsurance-n10.json \
  --fixture-dir tests/fixtures/documents-n10 \
  --output-dir runs/n10-offline \
  --as-of 2026-08-21
```

Live — fetches and archives before extracting anything:

```bash
export SEC_USER_AGENT="Your Org research (you@example.com)"
firm-scout run \
  --brief config/brief.reinsurance-n10.json \
  --output-dir runs/n10-live \
  --as-of 2026-08-21
```

SEC requires a descriptive User-Agent; the run refuses to start without one.
Requests are throttled well under SEC's limit. **A live run's `documents/`
directory is itself a valid `--fixture-dir`** — that symmetry is what makes the
offline mode reproduce the live one, byte for byte.

## What a run produces

An immutable directory (a non-empty target is refused): `run_manifest.json`,
`source_documents.jsonl`, `evidence_claims.jsonl`, `insurance_entities.jsonl`,
`audit_providers.jsonl`, `audit_engagements.jsonl`, `audit_directory.json`,
`report.md` (generated, never hand-written), `run_index.json`, and `documents/`
holding the archived sources content-addressed by SHA-256.

`semantic_digest` covers everything except `run_id`, timestamps and code state,
so two runs over the same documents and brief share it. Live and offline must
match; if they diverge, the fixture is stale.

Provenance is captured **once** per run, before anything is written — runs land
inside the repository, so recomputing it per artifact would hash the run's own
output and make the manifest and the index disagree.

## Human review is part of the flow

The output marks what needs a person and why: classification found outside
Item 1 / segment information, extraction confidence below threshold, a
classification resting on a premium line item rather than a business
description, an excerpt mixing positive and ceded language, an unknown provider
jurisdiction, or a curated-but-unapproved network label. Network labels are
human curation, are shipped `network_mapping_approved: false`, and never affect
whether a firm qualifies.

## Known limits

- Only `external_financial_audit`. Actuarial, internal audit, compliance, claims
  and IT/cyber audit are out of scope: no equivalent primary source.
- No individuals. Engagement partner (PCAOB Form AP) and appointed actuary
  (statement of actuarial opinion) are recorded as `enrichment_gaps`, not fetched.
- Only the most recent 10-K per entity, so a change of auditor via 8-K Item 4.01
  is not detected and `historical` is unit-tested rather than observed.
- `audit_provider_jurisdiction` is always `unknown`: filing with the SEC says
  nothing about where a firm is established, and a signing office is not a legal
  jurisdiction.
- Section scoping assumes the business description precedes Risk Factors. That
  is a 10-K convention, not a guarantee.
- Extraction patterns follow US PCAOB report wording; other regimes will need
  their own.

## Tests

```bash
./scripts/check_all.sh     # pytest + schema suite + ruff
```

79 tests, including the adversarial classification set, the identity-ladder
rules, deduplication against ten real filings, and a check that every claim's
excerpt replays byte-for-byte from the archived document it points at.

## Data

The fixtures under `tests/fixtures/` are public SEC filings archived verbatim
with their SHA-256, so the offline mode is reproducible without network access.
