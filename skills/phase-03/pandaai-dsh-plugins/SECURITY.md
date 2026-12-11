# Security policy

## Supported version

Only the unreleased `0.1.0` Release Candidate is currently maintained. Do not deploy it as an internet-facing service. DeepSeek Harness Web must remain behind its loopback/trusted-host boundary.

## Credential handling

- Production authentication uses PandaData's official OAuth flow with PKCE.
- Access tokens, refresh tokens, dynamic-client information, discovery state, and code verifiers stay in Host-side DSH Credentials. No Client RPC returns them.
- OAuth callbacks are loopback-only, state-bound, one-shot, replay-resistant, cancellable, and time-limited.
- Diagnostic messages redact OAuth query fields and bearer/JWT-shaped values.
- `local/*.local.json`, `user.json`, `.env*`, build output, and coverage output are ignored. The local PandaData SDK verifier suppresses the SDK's account logs and forbids persistent SDK login state.

Never commit or report credentials. If a credential was exposed, revoke it in PandaData immediately, disconnect PandaAI Connect, rotate the account secret, and remove it from Git history before sharing the repository.

## Browser boundary

PandaAI browser modules use DSH loopback-authority RPC. Data and Research content can be sensitive financial work product; do not expose a profile over an untrusted network. Public brand configuration is presentation-only and rejects arbitrary CSS terminators; it must never contain secrets.

## Data and export safety

- Results carry source, method, redacted parameters, query time, as-of date, warnings, and a SHA-256 content reference.
- Browser previews are capped. Oversized model-facing text is left to the DSH Spill policy and its session-scoped private backend.
- HTML reports escape all source values. Data View and Research CSV/clipboard output prepend a quote to formula-leading `=`, `+`, `-`, and `@` values. XLSX is generated as OOXML with only inline-string/number cells, never formula cells, and includes a separate provenance sheet.
- Research limits notebook count, rows, columns, row/dataset/notebook bytes, parameters, exports, charts, notes, and filenames to bound memory/storage use.
- No plugin performs trades or represents inference as PandaData fact.

## Dependency controls

- The pnpm lockfile is committed; installation uses a build allowlist with only `esbuild`.
- DSH peers are pinned to the tested `0.1.1-rc.2` release candidate.
- CI runs production dependency audit, license inventory, CycloneDX SBOM generation, type checking, tests, build, and pack.
- Generated reports live at `docs/dependency-licenses.json` and `docs/sbom.cdx.json`.
- The final root workspace and Suite-only consumer-profile audits both report no known vulnerabilities. ExcelJS was removed after consumer testing exposed its legacy `uuid` chain; XLSX generation now uses `fflate`, which has no transitive dependencies.

## Reporting a vulnerability

This repository has no public security contact yet. Until the owner publishes one, report privately to the PandaAI project owner and do not open a public issue containing credentials, exploit details, private financial data, or account identifiers.
