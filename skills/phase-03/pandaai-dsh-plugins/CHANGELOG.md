# Changelog

## 0.1.0 Release Candidate — 2026-08-24

Initial PandaAI for DeepSeek Harness monorepo.

### Added

- PandaAI Connect with MCP SDK OAuth 2.1/PKCE, DSH Authorization/Credentials integration, loopback callback, cancellation/expiry/replay handling, safe status UI, and redaction.
- PandaAI Data with authenticated Streamable HTTP MCP, paginated tool discovery, stable names, schema preservation/fallback, reconnect, provenance envelopes, error hints, and DSH Spill compatibility.
- PandaAI Data View with dedicated cards for six official tools, safe result parsing, financial formatting, sorting, paging, column visibility, copy, CSV/JSON, diagnostics, error states, and Research handoff.
- PandaAI Experience with PandaAI runtime mark/name, light/dark theme tokens, common finance tasks, public presentation overrides, and reversible styling.
- PandaAI Research with durable notebooks and model/RPC tools, source/calculation/inference labels, filtering/sorting, line/bar/area/scatter/candlestick charts, stable chart references, and CSV/XLSX/Markdown/HTML export.
- PandaAI Suite with deterministic five-plugin assembly and exact internal `0.1.0` dependencies.
- Unit tests, mock OAuth state tests, in-memory MCP integration tests, Research service/export tests, packed DSH boot/UI verification, live PandaData SDK smoke script, CI, license report, and CycloneDX SBOM generation.
- Dependency-hardened OOXML export backed by zero-transitive-dependency `fflate`; ExcelJS and its legacy `uuid` chain were removed after consumer-profile audit.

### Compatibility

- DeepSeek Harness `0.1.1-rc.2`, source baseline `b150a551b8`.
- Node `^22.19.0 || >=24.0.0`; pnpm `11.19.x`.

### Known release gates

- Official PandaData MCP OAuth requires a user-completed browser authorization before live chain acceptance can be signed off.
- Final PandaAI logo, public license, npm scope ownership, remote repository, npm publication, and external deployment require owner approval.
