---
name: skill-sector-group-pocket-pivot
description: Use when scanning, replaying, or validating the sector-group pocket-pivot research workflow in this repository.
license: GPL-3.0-only
metadata:
  organization: QuantSkills
  organization_url: https://github.com/quantskills
  upstream_organization: QuantSkills
  upstream_organization_url: https://github.com/quantskills
  repository: skill-sector-group-pocket-pivot
  repository_url: https://github.com/quantskills/skill-sector-group-pocket-pivot
  current_repository: skill-sector-group-pocket-pivot
  current_repository_url: https://github.com/quantskills/skill-sector-group-pocket-pivot
  recommended_repository: skill-sector-group-pocket-pivot
  recommended_repository_url: https://github.com/quantskills/skill-sector-group-pocket-pivot
  maintainer: Community-maintained by this repository
  project_type: skill
  community_status: community research tooling; not officially endorsed
  language: [zh-CN, en]
  data_boundary: PandaData gateway or declared offline fixtures only
---

# Sector Group Pocket Pivot

This is community research tooling for detecting stock-level pocket pivots and
aggregating them into Shenwan Level-2 sector-group states. It supports
deterministic offline scans and replays from declared fixtures, plus an explicit
online validation path through the PandaData gateway when credentials and
permission are available.

## Methodology background and adaptation

The stock-level Pocket Pivot rule is informed by the publicly described
methodology associated with Gil Morales and Chris Kacher. This repository is an
independent adaptation for A-share research, including Shenwan Level-2
sector-group aggregation, point-in-time data handling, and deterministic
offline validation. The attribution identifies methodology background only;
it does not imply review, sponsorship, endorsement, certification, or any
official relationship with either author.

## Runtime entry

- Codex: read `AGENTS.md`, then this file and the inner
  `sector-group-pocket-pivot/SKILL.md` contract.
- Claude Code: read `CLAUDE.md`, then the same Skill contract.
- Hermes: read `HERMES.md`, then the same Skill contract.
- OpenClaw: read `OPENCLAW.md`, then the same Skill contract.

## Use cases and commands

From the repository root:

```bash
uv run python sector-group-pocket-pivot/scripts/validate.py --offline
uv run python sector-group-pocket-pivot/scripts/scan.py --date YYYYMMDD --offline-fixture PATH
uv run python sector-group-pocket-pivot/scripts/event_study.py --offline --offline-fixture PATH
```

Use `--online` only when PandaData credentials are configured and an online
check is explicitly intended. Do not treat an unavailable or skipped online
check as evidence that live data is valid.

Validated scan artifacts are published under
`sector-group-pocket-pivot-production/` with a manifest and checksums. Read
production output only after manifest validation. Preserve the analysis date,
rule version, data version, and configuration digest when citing an artifact.
The directory name describes the publication layout and is not a claim of
production readiness. Generated production artifacts are excluded from Git;
regenerate them with the active rules and validate their manifests before
publishing.

## Evidence and limitations

Reports should cite count/rate evidence, quality evidence, and statistical
evidence separately. Missing data, insufficient coverage, absent credentials,
and unavailable manual or community review must remain explicit warnings; they
must not be converted into success claims. The repository contains research
fixtures and code, not a guarantee of live-data freshness, execution quality,
or predictive performance.

This project is research and education material. It is not investment advice,
does not promise returns, and is not an official endorsement by QuantSkills,
PandaData, Codex, Claude Code, Hermes, OpenClaw, or any data provider. Community
listing or repository presence is not an endorsement. See the inner Skill and
`references/` for the detailed data, rule, and manual-validation boundaries.
