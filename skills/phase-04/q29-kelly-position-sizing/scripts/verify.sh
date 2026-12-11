#!/usr/bin/env bash
# 简版自检入口（完整功能见 verify.py）
set -euo pipefail
cd "$(dirname "$0")"
exec python3 verify.py "$@"
