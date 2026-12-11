# Production lookup contract

Production agents must read only validated precomputed artifacts. The committed
repository state is manifest-only and contains no result data. Read
`latest/market_state.json`, `latest/report.md`, `latest/quality.json`, and
`MANIFEST.json`; use `history/` Parquet only for historical questions. Do not
recompute during lookup, call the data gateway, or manufacture missing values.

Before answering, verify that `MANIFEST.json` has `validation_status: pass`,
that every referenced file exists, that each SHA-256 hash matches, and that the
requested answer’s date is covered by the manifest `start_date`/`end_date` and
artifact dates. Verify `data_version`, `rule_version`, and `price_mode` are
consistent. The five universes and five benchmark indices must be complete for
claims that compare the full market.

If freshness, hash, schema, date, or completeness validation fails, do not use
the partial or fresh batch. Fall back to the last valid batch whose manifest
passes all checks, and state that fallback batch’s data date. If no valid batch
exists, report that no validated result is available.

Every answer must state the data date (not merely the generation time), identify
whether it came from `latest` or history, and include: “Research and education
only; not investment advice.” Production publication is not an official
endorsement. Credentials are prohibited, promises/uncertain asynchronous
returns are prohibited, and recomputation during result lookup is prohibited.

`validation/ANALYSIS_REPORT.md` and `validation/manual_sample.csv` are
synthetic/offline acceptance evidence only; they are not production results.
