# PandaAI for DeepSeek Harness

An independent third-party DeepSeek Harness plugin monorepo for PandaAI financial data and research. It makes no changes to the upstream Harness repository. Five feature plugins can be installed independently, while `PandaAI Suite` is the recommended composed bundle.

Current version: `0.1.0` Release Candidate. The packages are not published to npm. The source repository is maintained privately on GitHub during development; publication requires separate owner approval.

Repository: [github.com/lxj808624/pandaai-dsh-plugins](https://github.com/lxj808624/pandaai-dsh-plugins)

[中文](README.zh.md)

## Prerequisite: install DeepSeek Harness first

PandaAI plugins run inside DeepSeek Harness, so install and launch the Harness before installing this repository:

- [Official Harness quick start](https://www.deepseek.com/harness/en/) — launch the Web UI with `npx @deepseek-ai/dsh web`.
- [DeepSeek Harness source repository](https://github.com/deepseek-ai/deepseek-harness) — source, releases, and setup details.
- [Harness plugin documentation](https://deepseek-harness.github.io/deepseek-harness/develop/basic/) — plugin forms, configuration, development, packaging, and installation.

| Display name | Package | Capability |
| --- | --- | --- |
| PandaAI Connect | `@panda-ai/dsh-connect` | PandaData OAuth 2.1/PKCE, Host-only credentials, refresh/disconnect, redacted status UI |
| PandaAI Data | `@panda-ai/dsh-data` | Six official PandaData MCP meta-tools, search→docs→call workflow, provenance, large-result spill compatibility |
| PandaAI Data View | `@panda-ai/dsh-data-view` | Financial tables, PandaAI result marks, sorting, paging, column visibility, CSV/JSON, Research handoff |
| PandaAI Experience | `@panda-ai/dsh-experience` | Supplied PandaAI logo and astronaut artwork, runtime brand, light/dark tokens, common finance-task entry points |
| PandaAI Research | `@panda-ai/dsh-research` | Durable notebooks, filtering/sorting, five chart types, provenance, CSV/XLSX/Markdown/HTML |
| PandaAI Suite | `@panda-ai/dsh-suite` | Adds one sidebar entry; clicking it activates all five plugins |

## Source RC quick start

Requirements: Node `^22.19.0 || >=24.0.0`, pnpm `11.19.x`, and DeepSeek Harness `0.1.1-rc.2`.

```bash
pnpm install --frozen-lockfile
pnpm check
pnpm release:pack
```

Prebuilt tarballs are written to `dist/packs/`. Once published, installation is one command:

```bash
dsh plugin --profile web add @panda-ai/dsh-suite
```

The `@panda-ai` packages are not yet on npm. A local packed-install must make the five dependency tarballs available to the profile and activate only Suite; see the [Chinese installation guide](docs/install.zh.md).

Suite is deliberately opt-in at runtime: the native DSH Web remains in control after installation, with one PandaAI entry added to the sidebar. Clicking that entry activates Connect, Data, Data View, Experience, and Research together; clicking the active entry closes the PandaAI layer and restores native DSH, while restarting the Host also returns to the inactive state.

## Security and data rules

- The product path uses the official PandaData OAuth page. Tokens and PKCE state remain in Host-side DSH Credentials and never cross browser RPC.
- `local/*.local.json` and `user.json` are ignored. The optional SDK live-smoke script suppresses account logs and does not persist SDK login state.
- Data cards preserve provider, method, parameters, retrieval time, as-of date, warnings, and a content hash.
- Research reports label source facts, programmatic calculations, and model inference separately.
- The plugins perform research and information organization only. They do not trade or promise returns.

See [SECURITY.md](SECURITY.md), the [architecture](docs/architecture.zh.md), [compatibility matrix](docs/compatibility/0.1.0.md), and [RC acceptance report](docs/acceptance-0.1.0-rc.md).

## Known boundaries

- The Experience plugin embeds the supplied PandaAI logo and astronaut background in its browser bundle; Connect and Data View also embed the logo in their standalone browser bundles.
- Runtime extensions can brand the DSH sidebar, hero, and theme, but not the browser title, favicon, or PWA manifest. A full PandaAI Web distribution is a later product layer.
- A real PandaData SDK query has passed. The official MCP OAuth acceptance step still requires the user to authorize in their browser.
- All packages remain `UNLICENSED` until the owner selects a license and approves publication.

## Contributors

This project is maintained by PandaAI project contributor `liuxiangjun`. If you find a problem, please [open an issue](https://github.com/lxj808624/pandaai-dsh-plugins/issues).

[Implementation plan](PLAN.md) · [Changelog](CHANGELOG.md)
