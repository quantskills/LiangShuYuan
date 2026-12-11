---
name: sector-group-pocket-pivot
description: Use when developing, scanning, replaying, or validating the sector-group Pocket Pivot workflow with the repository's declared rules and data boundary.
license: GPL-3.0-only
metadata:
  organization: QuantSkills
  organization_url: https://github.com/quantskills
  repository: skill-sector-group-pocket-pivot
  repository_url: https://github.com/quantskills/skill-sector-group-pocket-pivot
  current_repository: skill-sector-group-pocket-pivot
  current_repository_url: https://github.com/quantskills/skill-sector-group-pocket-pivot
  recommended_repository: skill-sector-group-pocket-pivot
  recommended_repository_url: https://github.com/quantskills/skill-sector-group-pocket-pivot
  maintainer: Community-maintained by this repository
  project_type: skill
  community_status: community research tooling; not officially endorsed
  data_boundary: PandaData gateway or offline fixtures only
---

# Sector Group Pocket Pivot Runtime Contract

## Required sequence

1. Load `config/defaults.yml`; its `rule_version` and `data_version` are part of
   every interpretation.
2. Run `python scripts/validate.py --offline` before trusting offline output.
3. Use `--online` only when credentials and explicit online intent are present.
   A missing, skipped, or failed online check is not a success.
4. Read production output only after validating its publication manifest and
   hashes. Preserve the analysis date; do not silently substitute a newer date.
5. Cite count/rate, quality, and statistical evidence separately, including
   warnings and any unavailable evidence.

## Supported workflows

- `scripts/scan.py`: deterministic scans from an offline fixture or the
  explicit online PandaData gateway, publishing validated artifacts.
- `scripts/event_study.py`: fixed-cohort forward research from a declared
  offline event-study fixture.
- `scripts/validate.py`: offline contract checks or explicit online/publication
  validation.

The canonical input names, point-in-time membership rules, indicator separation,
state priorities, and output schema are documented in `references/`. Do not
replace raw liquidity fields with adjusted prices or use future membership and
price information in a historical decision.

Treat `config/defaults.yml` as the sole source of truth for base, pivot, group,
and scoring thresholds. Do not duplicate those values in prompts or runtime
code.

## Evidence boundary

Offline fixtures demonstrate code behavior only. They do not prove live-data
freshness, production completeness, manual review, community acceptance,
execution feasibility, or predictive performance. A PandaData credential does
not by itself establish that a result is correct. Missing manual or community
review remains unverified.

This project is research and education material. It is not investment advice,
does not promise returns, and is not an official endorsement by QuantSkills,
PandaData, Codex, Claude Code, Hermes, OpenClaw, or any other organization.
