# Rule contract

The active rule set is `rule_version: v1.1.0-relaxed` in `config/defaults.yml`.
It defines candidate-base windows, strict stock pivot gates, quality scores,
sector aggregation thresholds, state-priority ordering, and interpolation
nodes. Consumers must load the YAML rather than duplicate thresholds in prompts
or scripts.

The previous strict settings are retained in `config/defaults.strict.bak.yml`
for comparison. The active file is a research configuration, not a certified or
production-approved rule set. Its inline 80-day comparison is an internal
research note and is not evidence of out-of-sample predictive performance or
realizable returns.

Outputs distinguish stock rejection reasons, daily group resonance,
three-day diffusion, isolated leaders, and insufficient evidence. Zero market
rates are represented safely with an explicit infinite-multiple flag; they are
not silently converted into an ordinary finite ratio. The output schema and
disclaimer are in `references/output.schema.json`.
