---
name: skill-litigation-arbitration-tracker
description: >-
  Analyze litigation, arbitration, criminal proceedings, regulatory investigations and enforcement
  involving global listed companies, then produce source-traceable case data, materiality scores and
  investment-research memos. Use when a user asks about corporate lawsuits, legal or regulatory risk,
  case status, financial or operational exposure, event-driven investment implications, stock-relevant
  legal catalysts, or monitoring items. Supports U.S., mainland China and Hong Kong source routing plus
  best-effort research in other jurisdictions. Do not use for personal legal advice, litigation strategy,
  pure stock-price lookup, or legal questions unrelated to a listed-company investment research task.
---

# Global Litigation and Arbitration Investment Research

## Set the research scope

1. Convert relative dates to absolute dates and state them. If the user gives no period, use the trailing 12 calendar months ending on the run date, inclusive.
2. Match the response language to the user. Use `zh` or `en` in the structured bundle.
3. Resolve the issuer's legal name, ticker, exchange, jurisdiction, aliases and in-scope subsidiaries from official issuer or exchange records. Ask for clarification only when the entity cannot be resolved uniquely.
4. Keep the research question investment-focused. Do not provide legal advice, litigation strategy, a trade instruction or a target price.

## Discover legal events

Read [the source framework](references/legal_sources.md) before searching.

1. Route U.S., mainland China and Hong Kong research through the listed official sources. Treat other jurisdictions as best-effort and state coverage gaps.
2. For A-share issuers, read [the Panda API contract](references/api-contract.md). Run `scripts/query_litigation_arbitration.py --check-only` before any login. Treat Panda as candidate discovery, not as a verified source or a complete global search.
3. Submit Panda credentials only after the user explicitly authorizes login. For a real query, require `--authorize-login`; use the default `--auth-persistence ephemeral` unless the user explicitly requests `keep`. Use a hidden interactive password prompt or process-scoped secret environment; never put a password in a command argument, Skill file, fixture or report. Without authorization, record the Panda route as `login-not-authorized`.
4. Save the complete Panda query envelope with `--output`; do not convert a truncated terminal preview. Run `scripts/prepare_panda_candidates.py` on the saved envelope. Treat every output item as `candidate-only` until an exchange, issuer, court, arbitration body or regulator source is opened and verified.
5. Do not access paid court documents or incur fees without explicit user authorization. Record inaccessible, logged-in, paid and publication-limited sources separately.
6. Open the underlying document; do not cite a search-result snippet or Panda candidate as the source.
7. Create source records before extracting facts. Record ID, tier, type, publisher, URL, publication date, access date, independence and verification status.
8. Record every attempted or intentionally skipped official route in `coverage.search_log`. Use distinct statuses for `searched-match`, `searched-no-match`, `login-not-authorized`, `authentication-failed`, `api-unavailable`, `api-empty`, paywall and availability limits.

## Structure and verify cases

Read [the output contract](references/output_schema.md) and [the analysis guide](references/analysis-guide.md).

1. Normalize the result as a `schema_version: "1.0.0"` research bundle using `references/output_schema.json`.
2. Use Panda candidates only to build official-source searches. Never copy a Panda row directly into `cases[]`, create a Tier 1/2 source from the API endpoint, or score it without opening an official per-record source.
3. Use `scripts/extract_case_info.py` for conservative candidate extraction from long text when helpful. Treat every result as a candidate until checked against the source.
4. Put an event in `cases[]` only when at least one Tier 1/2 source confirms its existence. Put Tier 3/4-only reports in `unverified_claims` and do not score them.
5. Treat a company disclosure as proof that the company made the disclosure, not independent proof of the merits or outcome.
6. Merge records only when the jurisdiction/forum and explicit docket number agree. Keep weaker matches separate and state that they may be related.
7. Mark direct source content as fact, reasoned interpretation as analysis, and absent or conflicting data as uncertainty. Never replace missing values with zero.

## Assess investment materiality

Read [the scoring framework](references/risk_framework.md).

1. Score each confirmed case on financial exposure, regulatory impact, operational dependency, reputation impact and investor attention.
2. Give every scored factor a reason and source IDs. Use `null` for an unknown factor.
3. Run `scripts/calculate_risk_score.py`; do not calculate or adjust the total manually.
4. Do not issue a total score below 70% weight coverage. Do not aggregate different case scores into one company score.
5. Separate potential loss from the amount claimed, and prefer exposure relative to revenue, equity, cash or market capitalization when a comparable dated metric is available.

## Validate and render

1. Run `scripts/validate_output.py --input <bundle.json>` and resolve every error before reporting.
2. Run `scripts/generate_report.py --input <bundle.json> --output <memo.md> --language auto`.
3. Return both the validated JSON bundle and Markdown memo by default. In chat, deliver the memo plus the JSON as an attached artifact or code block; in file workflows, generate both files.
4. Include the case list, status, timeline, financial risk, business impact, investment relevance, monitoring items, sources, coverage limitations and disclaimer.
5. If no event is verified, return `cases: []` and say that no Tier 1/2-verified event was found in the stated period and searched sources. Never say that no case exists.

## Handle failures safely

- Report missing credentials, invalid credentials, VPN/proxy/network failure, unavailable endpoints, paywalls, login requirements and schema drift distinctly.
- Do not silently install packages, expose secrets, use simulated live data or fall back to a semantically different Panda endpoint.
- Treat a missing `jsonschema` dependency as a validation blocker and report it.
- Do not convert currencies unless the user asks and an exchange-rate source/date is recorded.
- State that the result is research support, not legal or investment advice.

## Bundled resources

- [Source framework](references/legal_sources.md)
- [Output schema guide](references/output_schema.md)
- [Risk framework](references/risk_framework.md)
- [Analysis guide](references/analysis-guide.md)
- [Panda A-share API contract](references/api-contract.md)
- [Panda candidate schema](references/panda_candidate_schema.json)
- [Candidate extractor](scripts/extract_case_info.py)
- [Panda candidate converter](scripts/prepare_panda_candidates.py)
- [Risk calculator](scripts/calculate_risk_score.py)
- [Bundle validator](scripts/validate_output.py)
- [Memo renderer](scripts/generate_report.py)
- [Panda adapter](scripts/query_litigation_arbitration.py)
