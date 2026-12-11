# Manual and community validation

The repository's offline tests cover deterministic contracts, causality,
schema safety, publication integrity, and selected golden outputs. They do not
constitute manual review, independent research replication, PandaData service
availability, or community acceptance.

Before treating a scan as a research artifact, record the analysis date, rule
and data versions, fixture or gateway provenance, validation mode, publication
manifest result, coverage, warnings, and the three evidence classes: count/rate,
quality, and statistics. If an online, manual, or community check was not run,
report it as `NOT_RUN`. Do not infer endorsement or investment usefulness from
the existence of a repository, a passing offline test, or a high score.

## Task 18 sampling and agreement

Run `uv run python sector-group-pocket-pivot/scripts/sample_validation.py
--output-dir PATH` to create a deterministic review bundle from the declared
`tests/fixtures/manual_validation/sample_fixture.json`. The default sample
contains 20 trading days with 20 stocks per day (400 stock-day rows) and 60
available industry-date combinations across 3 distinct industries. The review
sample selects 30 industry-date combinations; it does not claim coverage of 30
distinct industries. The seed, rule version, data version, and data date are
recorded in the fixture and generated artifacts.

Fill `stock_review_template.csv` and the industry template. Agreement is
`sum(matches) / sum(reviewed)` over reviewed rows only. `PASS` requires all 400
stock rows and all 30 industry-date combinations to be reviewed, with a rate
of at least 0.95 for each sample. A lower complete rate is `FAIL`; a supplied
but incomplete review is `INCOMPLETE`; no review file is `NOT_RUN`.

The generated `status.json` and `ANALYSIS_REPORT.md` keep offline fixture
generation, human review, and online PandaData validation separate. In
particular, no credentials are needed for sampling and online status remains
`NOT_RUN` unless an explicitly authorized online check is actually performed.
