"""Verify PandaData credentials and one minimal read without exposing secrets."""

from __future__ import annotations

import contextlib
import io
import json
import stat
from importlib.metadata import version
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CREDENTIALS_PATH = ROOT / "local" / "pandadata-credentials.local.json"


def load_credentials() -> tuple[str, str]:
    mode = stat.S_IMODE(CREDENTIALS_PATH.stat().st_mode)
    if mode & 0o077:
        raise PermissionError("credential file must be readable only by its owner")
    payload: Any = json.loads(CREDENTIALS_PATH.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise TypeError("credential file must contain a JSON object")
    username = payload.get("username")
    password = payload.get("password")
    if not isinstance(username, str) or not username:
        raise ValueError("username must be a non-empty string")
    if not isinstance(password, str) or not password:
        raise ValueError("password must be a non-empty string")
    return username, password


def redact(message: str, username: str, password: str) -> str:
    return message.replace(username, "[REDACTED_USERNAME]").replace(password, "[REDACTED_PASSWORD]")


def main() -> int:
    username, password = load_credentials()

    import panda_data
    from panda_data import auth_manager

    # The SDK otherwise writes encrypted credentials to repository-root
    # user.json. This verification keeps the token and credentials in memory.
    auth_manager._persist_credentials = lambda *_args, **_kwargs: None

    try:
        # Discard SDK informational output: the verification emits only a
        # bounded, non-sensitive JSON summary below.
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            token = panda_data.init_token(username=username, password=password)
            result = panda_data.get_stock_daily(
                symbol=["000001.SZ"],
                start_date="20250102",
                end_date="20250103",
                fields=["open", "high", "low", "close", "volume"],
            )
        if not isinstance(token, str) or not token:
            raise RuntimeError("authentication returned no token")
        if result.empty:
            raise RuntimeError("read-only query returned no rows")
        required = {"symbol", "date", "open", "high", "low", "close", "volume"}
        missing = sorted(required.difference(result.columns))
        if missing:
            raise RuntimeError(f"read-only query omitted required columns: {missing}")
    except Exception as error:
        summary = {
            "sdkVersion": version("panda_data"),
            "authentication": "failed",
            "query": "not-verified",
            "error": redact(str(error), username, password),
        }
        print(json.dumps(summary, ensure_ascii=False))
        return 1

    summary = {
        "sdkVersion": version("panda_data"),
        "authentication": "ok",
        "query": "ok",
        "symbol": "000001.SZ",
        "dateRange": ["20250102", "20250103"],
        "rows": int(len(result.index)),
        "columns": [str(column) for column in result.columns],
    }
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
