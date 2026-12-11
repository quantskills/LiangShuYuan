# Community documentation synchronization design

## Goal

Bring the repository's public documentation and machine-readable metadata into
alignment with `rules/COMMUNITY_RULES.md`, the current implementation, and one
another. Keep the change narrowly focused on truthful project presentation and
do not alter runtime behavior.

## Source of truth

- Community status, naming, disclosure, attribution, privacy, and quantitative
  risk requirements come from `rules/COMMUNITY_RULES.md` in the parent project.
- Technical behavior comes from the current source, tests,
  `market-moving-average-width-scanning/config/defaults.yml`, and the inner
  skill contract.
- Repository identity and upstream URLs use the existing QuantSkills metadata.

## Files and changes

- Update `README.md` and `README.en.md` together so the Chinese-first and English
  documentation describe the same installation, use cases, data source,
  assumptions, parameters, outputs, validation gates, limitations, and risk
  boundaries.
- Correct stale unadjusted-price wording to the configured forward-adjusted
  (`qfq`) behavior and disclose its retroactive-revision limitation.
- Ensure the README files clearly identify the repository as an independent,
  unreviewed Community Project. They must not imply official, certified,
  validated, endorsed, or production-ready status.
- Synchronize `SKILL.md` and `skill.json` where their public project identity,
  upstream metadata, maintainer, license, status, and disclaimers differ from
  the README contract.
- Synchronize `AGENTS.md`, `CLAUDE.md`, `HERMES.md`, and `OPENCLAW.md` with a
  concise common runtime disclosure contract, while preserving their role as
  pointers to the root and inner skill documents.

## Content boundaries

- Do not add credentials, credential names, private contact information, private
  datasets, or confidential operating details.
- Do not claim profitability, safety, forecasting ability, official approval,
  or production readiness.
- Preserve GPL-3.0-only attribution and identify PandaData as the configured data
  gateway without implying endorsement.
- Describe the tool as research and education software, not a trading executor
  or source of personalized investment advice.

## Verification and delivery

Run whitespace checks, repository contract tests, and the full offline test
suite. Review the final diff for bilingual consistency, sensitive information,
stale price-mode claims, and unsupported status language. Commit the resulting
documentation and metadata changes locally; do not push unless separately
requested.
