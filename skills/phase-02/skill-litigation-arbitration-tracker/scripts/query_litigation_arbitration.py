#!/usr/bin/env python3
"""
Query adapter for get_stock_litigation_arbitration (panda-data SDK).

Deterministic data access only — no model analysis. Authentication requires an
explicit gate and is transient by default; persistent SDK auth is opt-in.
Outputs JSON envelope or CSV with full metadata.

Target: panda-data >=0.0.12,<0.1
Endpoint: /stock/getStockLitigationArbitrationData
Source:  panda_data/readers/market_reference_reader.py
"""

from __future__ import annotations

import argparse
import csv
import getpass
import importlib
import inspect
import json
import os
import sys
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

ENDPOINT = "/stock/getStockLitigationArbitrationData"
FUNCTION_NAME = "get_stock_litigation_arbitration"
READER_MODULE = "panda_data.readers.market_reference_reader"

SDK_VERSION_RANGE = ">=0.0.12,<0.1"
BASELINE_VERSION = "0.0.12"
DEFAULT_BASE_URL = "http://pandadata.pandaaiquant.com"

REQUIRED_PARAMS = ("start_date", "end_date", "symbol", "lawsuit_type", "fields")

LAWSUIT_TYPE_MAP: dict[str, str] = {
    "CI": "CI",
    "AD": "AD",
    "CR": "CR",
    "AR": "AR",
    "民事诉讼": "CI",
    "行政诉讼": "AD",
    "刑事诉讼": "CR",
    "仲裁": "AR",
    "民事": "CI",
    "行政": "AD",
    "刑事": "CR",
}

ALL_FIELDS: list[str] = [
    "symbol",
    "name",
    "info_date",
    "lawsuit_type",
    "filing_date",
    "case_summary",
    "case_intro",
    "case_progress",
    "involved_amount",
    "currency_code",
    "plaintiff",
    "defendant",
    "first_court",
    "first_judgment_date",
    "is_appeal_flg",
    "appellant_type",
    "second_court",
    "second_judgment_date",
    "judgment_content",
    "remark",
]

# Fields SDK always adds regardless of user selection
AUTO_ADD_FIELDS = {"symbol", "info_date"}

# Valid --format values
VALID_FORMATS = {"json", "csv"}
VALID_AUTH_PERSISTENCE = {"ephemeral", "keep"}


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class AdapterError(RuntimeError):
    """User-facing error with exit code 2 (configuration / environment)."""
    exit_code: int = 2


class AuthError(RuntimeError):
    """Auth / server-side error with exit code 3."""
    exit_code: int = 3


# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------

def _first_env(*names: str) -> str | None:
    """Return the first non-empty environment value."""
    for name in names:
        value = os.getenv(name)
        if value and value.strip():
            return value.strip()
    return None


def _sdk_is_authenticated() -> bool:
    """Read SDK auth state without exposing token details."""
    try:
        auth_manager = importlib.import_module("panda_data.auth_manager")
        checker = getattr(auth_manager, "is_authenticated", None)
        return bool(checker()) if callable(checker) else False
    except Exception:
        return False


def _auth_manager() -> Any:
    """Import the SDK auth manager without exposing credential contents."""
    try:
        return importlib.import_module("panda_data.auth_manager")
    except Exception as exc:
        raise AdapterError("无法加载 panda-data 认证状态管理器。") from exc


def _persisted_auth_path() -> Path:
    """Return the SDK credential-state path without reading the file."""
    manager = _auth_manager()
    resolver = getattr(manager, "_get_user_json_path", None)
    if not callable(resolver):
        raise AdapterError(
            "当前 panda-data 版本不提供认证状态路径解析能力，"
            "无法保证临时认证不覆盖已有状态。"
        )
    return Path(resolver())


def _auth_state_summary() -> dict[str, bool]:
    """Return safe authentication status for diagnostics."""
    path = _persisted_auth_path()
    return {
        "authenticated": _sdk_is_authenticated(),
        "persisted_credentials_present": path.exists(),
    }


def _clear_transient_auth() -> None:
    """Clear SDK auth created by this invocation and verify removal."""
    manager = _auth_manager()
    clearer = getattr(manager, "clear_auth", None)
    if not callable(clearer):
        raise AdapterError("当前 panda-data 版本不支持清除临时认证状态。")
    clearer()

    path = _persisted_auth_path()
    checker = getattr(manager, "is_authenticated", None)
    still_authenticated = bool(checker()) if callable(checker) else False
    if path.exists() or still_authenticated:
        raise AdapterError(
            "临时认证清理失败。请停止继续查询并手动清除 panda-data 认证状态。"
        )


def _classify_login_exception(exc: Exception, ver_str: str) -> None:
    """Raise a credential or network-specific error without echoing secrets."""
    message = str(exc).lower()
    credential_markers = (
        "200005",
        "username or password",
        "username_or_password",
        "用户名或密码",
        "账号或密码",
        "用户未注册",
    )
    network_markers = (
        "network",
        "urlopen",
        "connection",
        "timed out",
        "timeout",
        "dns",
        "name resolution",
        "getaddrinfo",
        "proxy",
    )
    server_markers = (
        "http 500",
        "http 502",
        "http 503",
        "http 504",
        "bad gateway",
        "service unavailable",
        "gateway timeout",
        "internal server error",
    )

    if any(marker in message for marker in credential_markers):
        raise AuthError(
            f"panda-data {ver_str} 认证失败：账号、密码或账户状态无效。"
        ) from exc
    if any(marker in message for marker in server_markers):
        raise AuthError(
            "Panda Data 登录服务暂时不可用（HTTP 5xx），请稍后重试。"
        ) from exc
    if any(marker in message for marker in network_markers):
        raise AuthError(
            "Panda Data 网络连接失败：请检查 VPN、代理、DNS 和服务地址。"
        ) from exc
    raise AuthError(
        f"panda-data {ver_str} 登录失败（{type(exc).__name__}）。"
    ) from exc


def _ensure_authenticated(
    ver_str: str,
    *,
    username: str | None = None,
    password: str | None = None,
    base_url: str | None = None,
    non_interactive: bool = False,
) -> None:
    """Authenticate with the official SDK flow; never print token or password."""
    if _sdk_is_authenticated():
        return

    resolved_username = (
        username
        or _first_env("PANDA_DATA_USERNAME", "DEFAULT_USERNAME")
    )
    resolved_password = (
        password
        or _first_env("PANDA_DATA_PASSWORD", "DEFAULT_PASSWORD")
    )
    resolved_base_url = (
        base_url
        or _first_env(
            "PANDA_DATA_BASE_URL",
            "HTTP_SERVICE_BASE_URL",
            "JAVA_SERVICE_BASE_URL",
        )
        or DEFAULT_BASE_URL
    )

    can_prompt = not non_interactive and sys.stdin.isatty()
    if not resolved_username and can_prompt:
        resolved_username = input("Panda Data 账号：").strip()
    if not resolved_password and can_prompt:
        resolved_password = getpass.getpass("Panda Data 密码：")

    if not resolved_username or not resolved_password:
        raise AuthError(
            "缺少 Panda Data 凭据。仅在用户明确授权登录后，设置 "
            "PANDA_DATA_USERNAME 和 PANDA_DATA_PASSWORD，"
            "或在交互式终端运行。"
        )

    try:
        sdk = importlib.import_module("panda_data")
    except ModuleNotFoundError as exc:
        raise AdapterError(
            f"未安装 panda-data。请安装 {SDK_VERSION_RANGE}。"
        ) from exc

    login = getattr(sdk, "init_token", None)
    if not callable(login):
        raise AuthError(
            f"panda-data {ver_str} 不提供 init_token() 登录入口。"
        )

    try:
        token = login(
            username=resolved_username,
            password=resolved_password,
            base_url=resolved_base_url,
        )
    except Exception as exc:
        _classify_login_exception(exc, ver_str)
        raise  # pragma: no cover - classifier always raises

    if not token:
        raise AuthError("登录失败：服务端未返回有效 token。")


# ---------------------------------------------------------------------------
# Lawsuit type helpers
# ---------------------------------------------------------------------------

def _resolve_lawsuit_type(raw: str) -> str:
    """Resolve a single lawsuit type token (raw code or Chinese label)."""
    token = raw.strip()
    if token in LAWSUIT_TYPE_MAP:
        return LAWSUIT_TYPE_MAP[token]
    raise AdapterError(
        f"无法识别诉讼类型 {token!r}。支持: {', '.join(sorted(set(LAWSUIT_TYPE_MAP.values())))} "
        f"或中文: 民事诉讼(CI), 行政诉讼(AD), 刑事诉讼(CR), 仲裁(AR)"
    )


# ---------------------------------------------------------------------------
# Date helpers
# ---------------------------------------------------------------------------

def _normalize_date(raw: str, label: str) -> str:
    """Normalize YYYYMMDD or YYYY-MM-DD → YYYYMMDD."""
    val = raw.strip()
    if len(val) == 8 and val.isdigit():
        return val
    if len(val) == 10 and val[4] == "-" and val[7] == "-":
        parts = val.split("-")
        if parts[0].isdigit() and parts[1].isdigit() and parts[2].isdigit():
            return val.replace("-", "")
    raise AdapterError(f"{label} 格式无效: {val!r}。支持 YYYYMMDD 或 YYYY-MM-DD。")


def _validate_date_range(start: str, end: str) -> None:
    """Reject nonsensical date ranges."""
    if int(start) > int(end):
        raise AdapterError(f"开始日期 {start} 晚于结束日期 {end}。")


# ---------------------------------------------------------------------------
# List parameter helpers
# ---------------------------------------------------------------------------

def _flatten_list(items: list[str], label: str) -> list[str]:
    """Flatten comma-separated and repeated items; reject duplicates."""
    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        for part in item.split(","):
            token = part.strip()
            if not token:
                continue
            if token in seen:
                raise AdapterError(f"{label} 中存在重复值: {token!r}")
            seen.add(token)
            result.append(token)
    return result


# ---------------------------------------------------------------------------
# Version & function resolution
# ---------------------------------------------------------------------------

class ResolutionInfo:
    """Carries version + function resolution metadata."""

    def __init__(self) -> None:
        self.sdk_version: str = ""
        self.compatibility_status: str = ""      # baseline / compatible_unverified / incompatible
        self.resolution_source: str = ""         # top_level / reader_module / not_found
        self.func: Any = None


def _sdk_version() -> str:
    """Retrieve installed panda-data version string."""
    try:
        from importlib.metadata import PackageNotFoundError, version
    except ImportError:
        from importlib_metadata import PackageNotFoundError, version  # type: ignore[no-redef]
    try:
        return version("panda-data")
    except PackageNotFoundError:
        raise AdapterError(
            f"未安装 panda-data。请安装 {SDK_VERSION_RANGE}，例如:\n"
            f"  pip install 'panda-data>=0.0.12,<0.1'"
        ) from None


def _check_version(ver_str: str) -> str:
    """Gate the installed version; return compatibility_status."""
    from packaging.version import InvalidVersion, Version
    try:
        v = Version(ver_str)
    except InvalidVersion:
        raise AdapterError(
            f"无法解析 panda-data 版本号 {ver_str!r}，"
            f"需要 {SDK_VERSION_RANGE}。不自动升级或降级。"
        )
    lo = Version("0.0.12")
    hi = Version("0.1")
    if v < lo:
        raise AdapterError(
            f"panda-data {ver_str} 低于最低支持版本。需要 {SDK_VERSION_RANGE}。"
            f"当前版本过低，不自动升级。"
        )
    if v >= hi:
        raise AdapterError(
            f"panda-data {ver_str} 超出支持范围。需要 {SDK_VERSION_RANGE}。"
            f"当前版本过新，不自动降级。"
        )
    if ver_str == BASELINE_VERSION:
        return "baseline"
    return "compatible_unverified"


def _resolve_function(ver_str: str) -> ResolutionInfo:
    """Resolve get_stock_litigation_arbitration per spec §5.4 order."""
    info = ResolutionInfo()
    info.sdk_version = ver_str
    info.compatibility_status = _check_version(ver_str)

    # --- attempt 1: top-level (future export) ---
    try:
        panda_data = importlib.import_module("panda_data")
    except ModuleNotFoundError:
        raise AdapterError(
            f"未安装 panda-data。请安装 {SDK_VERSION_RANGE}，例如:\n"
            f"  pip install 'panda-data>=0.0.12,<0.1'"
        ) from None

    top_func = getattr(panda_data, FUNCTION_NAME, None)
    if top_func is not None and callable(top_func):
        info.resolution_source = "top_level"
        info.func = top_func
        return info

    # --- attempt 2: official reader module ---
    try:
        reader = importlib.import_module(READER_MODULE)
    except ModuleNotFoundError:
        raise AdapterError(
            f"SDK {ver_str} 中未找到模块 {READER_MODULE}。"
            f"当前版本与预期契约不匹配，不尝试其他数据接口。"
        )
    mod_func = getattr(reader, FUNCTION_NAME, None)
    if mod_func is not None and callable(mod_func):
        info.resolution_source = "reader_module"
        info.func = mod_func
        return info

    # --- not found ---
    raise AdapterError(
        f"在 panda_data {ver_str} 的两处解析位置均未找到 {FUNCTION_NAME}:\n"
        f"  - panda_data (顶层)\n"
        f"  - {READER_MODULE}\n"
        f"不建议盲目升级，请确认目标接口在该版本中可用。"
    )


def _check_signature(func: Any) -> None:
    """Validate that func has the 5 required parameter names."""
    try:
        sig = inspect.signature(func)
    except (ValueError, TypeError):
        return  # can't inspect — let the call itself fail with a clear error
    missing = [p for p in REQUIRED_PARAMS if p not in sig.parameters]
    if missing:
        raise AdapterError(
            f"函数 {FUNCTION_NAME} 签名缺少必要参数: {', '.join(missing)}。"
            f"当前 SDK 版本与预期契约不兼容，停止调用。"
        )


# ---------------------------------------------------------------------------
# Query execution
# ---------------------------------------------------------------------------

def _build_sdk_params(args: argparse.Namespace) -> dict[str, Any]:
    """Construct the keyword dict passed to the SDK function."""
    params: dict[str, Any] = {
        "start_date": args.start_date,
        "end_date": args.end_date,
    }

    if args.symbol:
        params["symbol"] = args.symbol

    if args.lawsuit_type:
        params["lawsuit_type"] = args.lawsuit_type

    # fields: default all; auto-add auto-fields to user selections
    if args.fields:
        # Support "*" / "all" / empty list → all fields
        if args.fields == ["*"] or args.fields == ["all"] or args.fields == []:
            params["fields"] = list(ALL_FIELDS)
        else:
            fields = list(args.fields)
            injected = [af for af in AUTO_ADD_FIELDS if af not in fields]
            if injected:
                print(
                    f"[适配器] 自动补入字段: {', '.join(injected)}",
                    file=sys.stderr,
                )
                fields.extend(injected)
            params["fields"] = fields
    else:
        params["fields"] = list(ALL_FIELDS)

    return params


def _execute(
    func: Any,
    params: dict[str, Any],
    ver_str: str,
    *,
    authorize_login: bool = False,
    auth_persistence: str = "ephemeral",
    username: str | None = None,
    base_url: str | None = None,
    non_interactive: bool = False,
) -> Any:
    """Authenticate with an explicit gate, call func, and clean transient auth."""
    import pandas as pd

    if not authorize_login:
        raise AdapterError(
            "未授权登录或查询。真实调用必须显式传入 --authorize-login；"
            "仅检查兼容性请使用 --check-only。"
        )
    if auth_persistence not in VALID_AUTH_PERSISTENCE:
        raise AdapterError(
            f"认证持久化模式无效: {auth_persistence!r}。"
            f"支持: {', '.join(sorted(VALID_AUTH_PERSISTENCE))}"
        )

    preexisting_authenticated = _sdk_is_authenticated()
    auth_path = _persisted_auth_path()
    preexisting_persisted = auth_path.exists()
    if auth_persistence == "ephemeral" and preexisting_persisted:
        raise AdapterError(
            "检测到已有 panda-data 持久化认证状态。临时模式不会覆盖或删除它；"
            "请先自行处理已有状态，或显式使用 --auth-persistence keep。"
        )

    cleanup_needed = (
        auth_persistence == "ephemeral"
        and not preexisting_authenticated
        and not preexisting_persisted
    )

    try:
        _ensure_authenticated(
            ver_str,
            username=username,
            base_url=base_url,
            non_interactive=non_interactive,
        )
        try:
            result = func(**params)
        except TypeError as exc:
            msg = str(exc)
            if "unexpected keyword" in msg.lower() or "got an unexpected" in msg:
                raise AdapterError(
                    f"SDK 拒绝了意外的关键字参数: {msg}。"
                    f"本适配器只使用规格定义参数，不传递扩展关键字。"
                ) from exc
            raise AdapterError(f"参数错误: {msg}") from exc
        except Exception as exc:
            _classify_sdk_exception(exc, ver_str)
            raise  # unreachable — _classify_sdk_exception always raises
    finally:
        if cleanup_needed:
            _clear_transient_auth()

    if not isinstance(result, pd.DataFrame):
        raise AdapterError(f"接口返回了非 DataFrame 类型: {type(result).__name__}")
    return result


def _classify_sdk_exception(exc: Exception, ver_str: str) -> None:
    """Map raw SDK/HTTP exceptions to user-friendly messages."""
    msg = str(exc).lower()

    # Auth / init failures
    if any(k in msg for k in ("401", "403", "unauthorized", "unauthenticated", "token", "credential")):
        raise AuthError(
            f"认证失败。请按 panda-data {ver_str} 官方流程完成登录，"
            f"不要在 skill 文件或命令行中保存秘密。"
        ) from exc

    if any(k in msg for k in ("not initialized", "client not initialized", "no client")):
        raise AuthError(
            f"panda-data 客户端未初始化。请按 SDK 官方文档完成初始化流程。"
        ) from exc

    # Endpoint not available
    if any(k in msg for k in ("404", "410", "not found", "deprecated", "not available", "no endpoint")):
        raise AuthError(
            f"目标接口 {ENDPOINT} 不可用（服务端返回 404/410 或已下线）。"
            f"panda-data 0.0.12 源码已标注此接口可能废弃或未上线。"
            f"不会回退到其他接口。"
        ) from exc

    # Server errors
    if any(k in msg for k in ("500", "502", "503", "504", "timeout", "timed out", "connection")):
        raise AuthError(
            f"服务端异常: {exc}。可稍后重试，或确认网络和服务状态。"
        ) from exc

    # Unknown — re-raise as AuthError to signal runtime issue
    raise AuthError(f"查询执行异常: {exc}") from exc


# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------

def _dataframe_to_records(df: Any) -> list[dict[str, Any]]:
    """Convert DataFrame rows to JSON-safe list-of-dicts."""
    import pandas as pd
    import numpy as np

    def _sanitize(val: Any) -> Any:
        if isinstance(val, (pd.Timestamp,)):
            return val.strftime("%Y%m%d")
        if isinstance(val, (np.integer,)):
            return int(val)
        if isinstance(val, (np.floating,)):
            if np.isnan(val):
                return None
            return float(val)
        if isinstance(val, (np.bool_,)):
            return bool(val)
        if isinstance(val, (np.ndarray,)):
            return val.tolist()
        if pd.isna(val):
            return None
        return val

    records: list[dict[str, Any]] = []
    for _, row in df.iterrows():
        records.append({col: _sanitize(row[col]) for col in df.columns})
    return records


def _build_envelope(
    info: ResolutionInfo,
    query_params: dict[str, Any],
    df: Any,
    preview_rows: int,
) -> dict[str, Any]:
    """Build the JSON envelope per spec §6.3."""
    total = len(df)
    preview = min(preview_rows, total) if preview_rows > 0 else 0
    columns = list(df.columns)
    missing_columns = [field for field in ALL_FIELDS if field not in columns]
    extra_columns = [field for field in columns if field not in ALL_FIELDS]
    return {
        "endpoint": ENDPOINT,
        "sdk_version": info.sdk_version,
        "compatibility_status": info.compatibility_status,
        "resolution_source": info.resolution_source,
        "query": query_params,
        "result_status": "success-data" if total else "success-empty",
        "schema_status": "expected" if not missing_columns and not extra_columns else "drift",
        "missing_expected_columns": missing_columns,
        "extra_columns": extra_columns,
        "column_dtypes": {column: str(df[column].dtype) for column in columns},
        "row_count": total,
        "returned_rows": preview,
        "truncated": preview > 0 and preview < total,
        "columns": columns,
        "records": _dataframe_to_records(df.head(preview)) if preview > 0 else [],
    }


def _build_check_report(info: ResolutionInfo) -> dict[str, Any]:
    """Build a no-network SDK compatibility report."""
    try:
        signature = str(inspect.signature(info.func))
    except (TypeError, ValueError):
        signature = None
    return {
        "mode": "check-only",
        "network_accessed": False,
        "credentials_submitted": False,
        "endpoint": ENDPOINT,
        "function": FUNCTION_NAME,
        "sdk_version": info.sdk_version,
        "compatibility_status": info.compatibility_status,
        "resolution_source": info.resolution_source,
        "required_parameters": list(REQUIRED_PARAMS),
        "resolved_signature": signature,
        "auth_state": _auth_state_summary(),
    }


def _print_preview(envelope: dict[str, Any]) -> None:
    """Terminal JSON preview (without records duplication)."""
    # Print metadata + records in one JSON blob
    print(json.dumps(envelope, ensure_ascii=False, indent=2, default=str))


def _save_output(
    envelope: dict[str, Any],
    df: Any,
    output_path: Path,
    fmt: str,
) -> None:
    """Save full results to file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)

    if fmt == "csv":
        df.to_csv(output_path, index=False, encoding="utf-8-sig")
    else:  # json
        # Full-envelope JSON (no row truncation)
        full = dict(envelope)
        full["records"] = _dataframe_to_records(df)
        full["returned_rows"] = full["row_count"]
        full["truncated"] = False
        output_path.write_text(
            json.dumps(full, ensure_ascii=False, indent=2, default=str),
            encoding="utf-8",
        )


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def make_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="query_litigation_arbitration.py",
        description=f"查询 A 股诉讼仲裁数据 — {FUNCTION_NAME}",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=f"目标接口: {ENDPOINT}\nSDK 要求: panda-data {SDK_VERSION_RANGE}",
    )
    p.add_argument(
        "--symbol", action="append", default=[],
        help="证券代码（可重复传入或逗号分隔），如 000001.SZ,600001.SH",
    )
    p.add_argument(
        "--start-date", "--start_date", dest="start_date",
        help="开始日期，YYYYMMDD 或 YYYY-MM-DD；真实查询必填",
    )
    p.add_argument(
        "--end-date", "--end_date", dest="end_date",
        help="结束日期，YYYYMMDD 或 YYYY-MM-DD；真实查询必填",
    )
    p.add_argument(
        "--lawsuit-type", "--lawsuit_type", dest="lawsuit_type_raw",
        action="append", default=[],
        help="诉讼类型: CI(民事), AD(行政), CR(刑事), AR(仲裁) 或中文（可重复传入或逗号分隔）",
    )
    p.add_argument(
        "--fields", action="append", default=[],
        help="返回字段（可重复传入或逗号分隔）。默认全部 20 字段。选字段时自动补入 symbol 和 info_date。",
    )
    p.add_argument(
        "--output", type=Path, default=None,
        help="保存结果文件路径，如 output.json 或 output.csv",
    )
    p.add_argument(
        "--format", dest="fmt", choices=sorted(VALID_FORMATS), default=None,
        help="输出格式 (json/csv)。省略时从 --output 后缀推断；无后缀默认 json。",
    )
    p.add_argument(
        "--rows", type=int, default=20,
        help="终端预览行数。0 只显示元数据，不限制文件保存。",
    )
    p.add_argument(
        "--username",
        help="Panda Data 账号；密码从安全环境变量或隐藏提示读取",
    )
    p.add_argument(
        "--base-url",
        help=f"Panda Data 服务根地址，默认 {DEFAULT_BASE_URL}",
    )
    p.add_argument(
        "--non-interactive",
        action="store_true",
        help="禁止凭据提示；缺少环境变量时直接报错",
    )
    p.add_argument(
        "--check-only",
        action="store_true",
        help="仅检查 SDK 版本、函数、签名、端点和安全认证状态；不登录、不联网",
    )
    p.add_argument(
        "--authorize-login",
        action="store_true",
        help="明确授权本次真实登录和查询；没有此参数时绝不提交凭据",
    )
    p.add_argument(
        "--auth-persistence",
        choices=sorted(VALID_AUTH_PERSISTENCE),
        default="ephemeral",
        help="认证状态处理：ephemeral 查询后清除本次状态（默认）；keep 沿用 SDK 持久化",
    )
    return p


def _resolve_format(output: Path | None, explicit_fmt: str | None) -> str | None:
    """Resolve output format from explicit --format or --output suffix."""
    if explicit_fmt is not None:
        return explicit_fmt

    if output is None:
        return None  # terminal only

    suffix = output.suffix.lower()
    if suffix == ".json":
        return "json"
    if suffix == ".csv":
        return "csv"

    # Unknown suffix — default JSON (terminal will still show preview)
    return "json"


def _validate_format_conflict(output: Path | None, explicit_fmt: str | None, resolved: str | None) -> None:
    """Detect format/suffix conflicts."""
    if explicit_fmt is None or output is None:
        return
    suffix = output.suffix.lower()
    if suffix == ".json" and explicit_fmt != "json":
        raise AdapterError(f"--format {explicit_fmt} 与输出后缀 .json 冲突。")
    if suffix == ".csv" and explicit_fmt != "csv":
        raise AdapterError(f"--format {explicit_fmt} 与输出后缀 .csv 冲突。")


def main(argv: list[str] | None = None) -> int:
    parser = make_parser()
    args = parser.parse_args(argv)

    try:
        # --- local SDK compatibility check (never authenticates or queries) ---
        if args.check_only:
            if args.authorize_login:
                raise AdapterError("--check-only 不能与 --authorize-login 同时使用。")
            if args.output or args.fmt:
                raise AdapterError("--check-only 仅向标准输出返回 JSON，不接受 --output/--format。")
            ver = _sdk_version()
            info = _resolve_function(ver)
            _check_signature(info.func)
            print(json.dumps(_build_check_report(info), ensure_ascii=False, indent=2))
            return 0

        if not args.authorize_login:
            raise AdapterError(
                "未授权登录或查询。真实调用必须显式传入 --authorize-login；"
                "仅检查兼容性请使用 --check-only。"
            )
        if not args.start_date or not args.end_date:
            raise AdapterError("真实查询必须同时提供 --start-date 和 --end-date。")

        # --- parameter normalization ---
        args.start_date = _normalize_date(args.start_date, "--start-date")
        args.end_date = _normalize_date(args.end_date, "--end-date")
        _validate_date_range(args.start_date, args.end_date)

        args.symbol = _flatten_list(args.symbol, "--symbol") if args.symbol else None

        if args.lawsuit_type_raw:
            flat = _flatten_list(args.lawsuit_type_raw, "--lawsuit-type")
            args.lawsuit_type = [_resolve_lawsuit_type(t) for t in flat]
        else:
            args.lawsuit_type = None

        if args.fields:
            args.fields = _flatten_list(args.fields, "--fields")
            # validate against known fields
            unknown = set(args.fields) - set(ALL_FIELDS)
            if unknown:
                print(
                    f"⚠ 警告: 字段 {sorted(unknown)} 不在接口文档列出的 20 个字段中。"
                    f"将继续传递但不保证服务端支持。",
                    file=sys.stderr,
                )
        else:
            args.fields = None  # adapter defaults to all

        if args.rows < 0:
            raise AdapterError("--rows 不能为负数。")

        resolved_fmt = _resolve_format(args.output, args.fmt)
        _validate_format_conflict(args.output, args.fmt, resolved_fmt)

        # --- SDK resolution ---
        ver = _sdk_version()
        info = _resolve_function(ver)
        _check_signature(info.func)

        # --- query ---
        params = _build_sdk_params(args)
        df = _execute(
            info.func,
            params,
            ver,
            authorize_login=args.authorize_login,
            auth_persistence=args.auth_persistence,
            username=args.username,
            base_url=args.base_url,
            non_interactive=args.non_interactive,
        )

        # --- output ---
        envelope = _build_envelope(info, params, df, args.rows)

        if args.output:
            _save_output(envelope, df, args.output, resolved_fmt or "json")
            print(f"已保存: {args.output} ({len(df)} 条记录)")
            # terminal summary (always JSON summary + capped preview)
            _print_preview(envelope)
        else:
            _print_preview(envelope)

        return 0

    except AdapterError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return exc.exit_code
    except AuthError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return exc.exit_code
    except Exception as exc:
        print(f"未预期的错误: {exc}", file=sys.stderr)
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
