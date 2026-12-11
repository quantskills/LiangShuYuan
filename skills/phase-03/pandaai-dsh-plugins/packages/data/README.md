# PandaAI Data

Official PandaData MCP tools for DeepSeek Harness with stable names, server schemas, strict search→docs→call guidance, reconnect, actionable errors, provenance envelopes, and DSH Spill compatibility. Its Bundle also composes PandaAI Connect and DSH Authorization.

Read-only MCP calls use bounded backoff retries for transient network failures. When the discovered `call_pandadata` schema explicitly requires a nested `parameters`/`params` object, direct unknown method arguments are adapted to that contract and the effective sent shape is retained in provenance.

Host diagnostics redact token-shaped values. MCP discovery is capped at 64 tools/16 pages with 64 KiB schema and description limits; presentation metadata is bounded to 256 KiB and oversized rendered text is capped before entering the DSH pipeline.
