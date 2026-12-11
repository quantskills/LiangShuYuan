# Market breadth CLI

Run commands from the package directory. Credentials are read only from the gateway's process environment; they are never accepted as command-line arguments or printed by help.

```bash
python scripts/scan.py daily --config config/defaults.yml --output-dir output
python scripts/scan.py backfill --start-date 2026-01-05 --end-date 2026-08-11 \
  --universes all_a,hs300 --output-mode all --output-dir output
python scripts/validate.py --offline --config-only --config config/defaults.yml
```

If `daily --date` or `backfill --end-date` is omitted, the command selects the last completed trading day returned by the gateway calendar. Explicit range endpoints must be valid trading days and start must not be after end.

Output modes are `all`, `json`, `markdown`, `parquet`, and `manifest`. `all` writes every artifact; the format-specific modes write that format plus a checksum manifest; `manifest` writes only a manifest with no data artifacts. A successful publication always writes a checksum manifest for the selected validated artifacts.

Use `--offline --config-only` for repository checks without production artifacts. Use `--offline --output PATH` only for a separately authorized publication directory.

Exit codes: `0` means success, `1` means an operational/configuration/gateway failure, and `2` means invalid input or failed data/artifact validation.
