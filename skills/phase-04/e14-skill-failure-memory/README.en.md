# skill-failure-memory · Failure Research Memory

![tests](https://img.shields.io/badge/offline%20tests-32%20passing-success)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![license](https://img.shields.io/badge/license-MIT-green)

> **Community Project** — for quantitative research & education only. Not investment advice.

Answers official task **TS202610209727CB**: *Can failure research memory reduce repeated trial-and-error?*

## TL;DR

Record failed hypotheses (hypothesis + condition + evidence) into a **searchable failure memory**, then run a controlled experiment proving: a researcher **with** memory repeats fewer mistakes, discovers more valid hypotheses under the same budget, and — because memory is **condition-aware** — does **not** wrongly discard valuable cross-condition variants.

## Core results (50-round average, reproducible via fixed seed)

| Metric | No memory | With memory | Change |
|---|---|---|---|
| Duplicate rate | 15.25% | 0% | **-100%** |
| Discoveries (budget 40) | 6.0 | 7.74 | **+1.74** |
| False rejection of valid variant | — | conditional 0 / global 1 | condition-aware avoids it |

**Multi-regime robustness** (same space/budget, 50-round avg): trending +1.74 / choppy +1.48 / bear +1.46 / all-market +1.56 — duplicate rate drops to 0 and discovery gain stays positive in all four regimes.

## Quick start

```bash
cd 开发产物
python scripts/test.py              # 32 offline tests
python scripts/build.py             # run experiment, produce artifacts
python scripts/validate_build.py    # validate artifacts
```

Dependencies: `pandas`, `pyarrow`. No external data, no account required.

## Method

Abstract "research search" into a reproducible controlled experiment:

1. **Hypothesis space** — 100 strategy hypotheses (20% valid / 80% invalid), some valid ones are *conditional* (e.g. momentum works in trending regime, fails in choppy regime)
2. **Researcher** — tries hypotheses under a fixed budget
3. **Failure memory** — records `{hypothesis, condition, evidence}`, retrieves **by condition**
4. **Control** — no-memory vs with-memory
5. **Rejection test** — condition-aware memory keeps cross-condition variants; global blacklist discards them

## Data source & known limitations

- Synthetic hypothesis space (seed=42); results validate the *mechanism*, not a real factor library
- Quantitatively verified across four regimes (trending/choppy/bear/all-market); no further regime types (e.g. regime-switch, liquidity-split) introduced
- "Cost" is proxied by attempt count, not real compute/token/time cost

## License

[MIT](./LICENSE) · Community Project
