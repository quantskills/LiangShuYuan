# Task 14 CLI Fix Design

## Goal

Make the scan and validation command-line interfaces operational, deterministic, and safe for offline automation.

## Design

`market_breadth.cli` remains the public command boundary. It will parse a configurable settings path, output mode, date/range, and universe selection; normalize and validate those inputs before invoking the pipeline; and translate expected configuration, data-contract, publication, authentication, filesystem, and gateway failures into stable exit codes.

The scan command will resolve an omitted date from the last completed trading day returned by an injected gateway calendar. It will pass the selected universe tuple through both daily and backfill orchestration, publish results through the existing validated publisher, and support selecting JSON, Markdown, Parquet/history, manifest, or all outputs. The publisher remains the authority for artifact validation and checksums.

The validation command will perform real offline checks of configuration and publication artifacts, including JSON schema validation, Markdown presence, Parquet readability/canonical metadata, manifest checksums, and path/type safety. Online mode will additionally construct the configured gateway and verify calendar access without exposing credentials in arguments or help text. Validation failures return code 2; operational/configuration failures return code 1; success returns 0.

## Testing

Tests will cover parser/help contracts, universe forwarding, injectable completed-date resolution, reversed/non-trading ranges, offline and online validation behavior, safe path/type errors, output-mode selection, publication integration, and controlled CLI exit codes. Focused tests will be run red-green before the complete suite.
