#!/usr/bin/env python3
"""
Test suite for query_litigation_arbitration.py adapter.

All tests use mocks — no real panda-data SDK or network calls.
Run: python3 -m pytest tests/test_adapter.py -v
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pandas as pd
import numpy as np

# Ensure the scripts directory is in the path
SCRIPT_DIR = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPT_DIR))

import query_litigation_arbitration as adapter


# ---------------------------------------------------------------------------
# Mock data helpers
# ---------------------------------------------------------------------------

AUTH_ENV_NAMES = {
    "PANDA_DATA_USERNAME",
    "PANDA_DATA_PASSWORD",
    "PANDA_DATA_BASE_URL",
    "DEFAULT_USERNAME",
    "DEFAULT_PASSWORD",
    "HTTP_SERVICE_BASE_URL",
    "JAVA_SERVICE_BASE_URL",
}


def _without_auth_env() -> dict[str, str]:
    return {
        key: value
        for key, value in os.environ.items()
        if key not in AUTH_ENV_NAMES
    }


def _make_mock_df(columns: list[str] | None = None, n_rows: int = 3) -> pd.DataFrame:
    """Create a minimal valid DataFrame matching the 20-field contract."""
    cols = columns or adapter.ALL_FIELDS
    data: dict[str, list] = {c: [] for c in cols}
    for i in range(n_rows):
        for c in cols:
            if c == "symbol":
                data[c].append(f"000001.SZ")
            elif c == "name":
                data[c].append("平安银行")
            elif c == "info_date":
                data[c].append(f"20240{i+1}01")
            elif c == "lawsuit_type":
                data[c].append("CI")
            elif c == "filing_date":
                data[c].append(f"2023120{i+1}")
            elif c == "involved_amount":
                data[c].append(float((i + 1) * 1000000))
            elif c == "currency_code":
                data[c].append("CNY")
            elif c == "is_appeal_flg":
                data[c].append("0")
            elif c == "appellant_type":
                data[c].append(None)
            elif c in ("first_judgment_date", "second_judgment_date"):
                data[c].append(pd.NaT)
            else:
                data[c].append(f"test_{c}_{i}")
    return pd.DataFrame(data)


def _mock_resolution_info(compat="baseline", source="reader_module", func=None):
    info = adapter.ResolutionInfo()
    info.sdk_version = "0.0.12"
    info.compatibility_status = compat
    info.resolution_source = source
    info.func = func or (lambda **kw: _make_mock_df())
    return info


# ---------------------------------------------------------------------------
# Parameter normalization tests
# ---------------------------------------------------------------------------

class TestDateNormalization(unittest.TestCase):
    """§10.2 — date format and validation."""

    def test_yyyymmdd_unchanged(self):
        self.assertEqual(adapter._normalize_date("20240101", "test"), "20240101")

    def test_yyyy_mm_dd_stripped(self):
        self.assertEqual(adapter._normalize_date("2024-01-01", "test"), "20240101")

    def test_invalid_format_rejected(self):
        with self.assertRaises(adapter.AdapterError):
            adapter._normalize_date("2024/01/01", "test")

    def test_non_numeric_rejected(self):
        with self.assertRaises(adapter.AdapterError):
            adapter._normalize_date("abcd-ef-gh", "test")

    def test_short_rejected(self):
        with self.assertRaises(adapter.AdapterError):
            adapter._normalize_date("202401", "test")

    def test_reversed_range_rejected(self):
        adapter._validate_date_range("20240101", "20240115")  # ok
        with self.assertRaises(adapter.AdapterError):
            adapter._validate_date_range("20240115", "20240101")


class TestListFlattening(unittest.TestCase):
    """§10.2 — list parameter flattening and duplicate detection."""

    def test_simple_list(self):
        self.assertEqual(adapter._flatten_list(["a", "b"], "test"), ["a", "b"])

    def test_comma_separated_flattened(self):
        self.assertEqual(adapter._flatten_list(["a,b", "c"], "test"), ["a", "b", "c"])

    def test_duplicate_rejected(self):
        with self.assertRaises(adapter.AdapterError):
            adapter._flatten_list(["a,b,a"], "test")

    def test_repeated_flag_duplicate_rejected(self):
        with self.assertRaises(adapter.AdapterError):
            adapter._flatten_list(["a", "a"], "test")

    def test_empty_tokens_skipped(self):
        self.assertEqual(adapter._flatten_list(["a,,b", ""], "test"), ["a", "b"])


class TestLawsuitTypeMapping(unittest.TestCase):
    """§10.2 — lawsuit type resolution."""

    def test_raw_code_passthrough(self):
        self.assertEqual(adapter._resolve_lawsuit_type("CI"), "CI")
        self.assertEqual(adapter._resolve_lawsuit_type("AR"), "AR")

    def test_chinese_full(self):
        self.assertEqual(adapter._resolve_lawsuit_type("民事诉讼"), "CI")
        self.assertEqual(adapter._resolve_lawsuit_type("行政诉讼"), "AD")
        self.assertEqual(adapter._resolve_lawsuit_type("刑事诉讼"), "CR")
        self.assertEqual(adapter._resolve_lawsuit_type("仲裁"), "AR")

    def test_chinese_short(self):
        self.assertEqual(adapter._resolve_lawsuit_type("民事"), "CI")
        self.assertEqual(adapter._resolve_lawsuit_type("行政"), "AD")
        self.assertEqual(adapter._resolve_lawsuit_type("刑事"), "CR")

    def test_unknown_rejected(self):
        with self.assertRaises(adapter.AdapterError):
            adapter._resolve_lawsuit_type("经济纠纷")


class TestFieldInjection(unittest.TestCase):
    """§10.2 — field auto-injection."""

    def test_default_all_fields(self):
        """No --fields → all 20 fields."""
        ns = mock.MagicMock()
        ns.fields = None
        params = adapter._build_sdk_params(ns)
        self.assertEqual(params["fields"], adapter.ALL_FIELDS)

    def test_user_fields_auto_inject(self):
        """User picks 3 fields → symbol+info_date injected."""
        ns = mock.MagicMock()
        ns.fields = ["name", "involved_amount", "case_summary"]
        params = adapter._build_sdk_params(ns)
        self.assertIn("symbol", params["fields"])
        self.assertIn("info_date", params["fields"])
        self.assertIn("name", params["fields"])

    def test_no_double_inject(self):
        """User already includes symbol+info_date → no duplicate injection."""
        ns = mock.MagicMock()
        ns.fields = ["symbol", "info_date", "name"]
        params = adapter._build_sdk_params(ns)
        self.assertEqual(params["fields"].count("symbol"), 1)
        self.assertEqual(params["fields"].count("info_date"), 1)


# ---------------------------------------------------------------------------
# Version gating tests
# ---------------------------------------------------------------------------

class TestVersionGating(unittest.TestCase):
    """§10.2 — version range checks."""

    def test_baseline_accepted(self):
        self.assertEqual(adapter._check_version("0.0.12"), "baseline")

    def test_compatible_unverified(self):
        self.assertEqual(adapter._check_version("0.0.15"), "compatible_unverified")

    def test_too_old_rejected(self):
        with self.assertRaises(adapter.AdapterError):
            adapter._check_version("0.0.8")

    def test_too_new_rejected(self):
        with self.assertRaises(adapter.AdapterError):
            adapter._check_version("0.1.0")

    def test_unparseable_rejected(self):
        with self.assertRaises(adapter.AdapterError):
            adapter._check_version("not.a.version")

    @mock.patch.object(adapter, "_sdk_version", return_value="0.0.12")
    def test_resolution_baseline(self, _m):
        # Mock panda_data with NO top-level func → must fall to reader
        mock_pd = mock.MagicMock(spec=[])  # spec=[] prevents auto-attrs
        with mock.patch.dict(sys.modules, {"panda_data": mock_pd}):
            with mock.patch.object(adapter, "_check_version", return_value="baseline"):
                with self.assertRaises(adapter.AdapterError):
                    # No top-level func, no reader module → raise
                    adapter._resolve_function("0.0.12")


# ---------------------------------------------------------------------------
# Function resolution tests (with mocks)
# ---------------------------------------------------------------------------

class TestFunctionResolution(unittest.TestCase):
    """§10.2 — function resolution: top-level vs reader vs not found."""

    def test_top_level_found(self):
        """When panda_data has get_stock_litigation_arbitration at top level."""
        fake_func = lambda **kw: _make_mock_df()
        mock_pd = mock.MagicMock()
        mock_pd.get_stock_litigation_arbitration = fake_func
        with mock.patch.dict(sys.modules, {"panda_data": mock_pd}):
            with mock.patch.object(adapter, "_check_version", return_value="baseline"):
                info = adapter._resolve_function("0.0.12")
                self.assertEqual(info.resolution_source, "top_level")
                self.assertIs(info.func, fake_func)

    def test_reader_module_found(self):
        """When top level missing but reader module has it."""
        mock_pd = mock.MagicMock(spec=[])
        del mock_pd.get_stock_litigation_arbitration  # ensure absent
        fake_func = lambda **kw: _make_mock_df()
        mock_reader = mock.MagicMock()
        mock_reader.get_stock_litigation_arbitration = fake_func
        with mock.patch.dict(sys.modules, {"panda_data": mock_pd}):
            with mock.patch.dict(sys.modules, {adapter.READER_MODULE: mock_reader}):
                with mock.patch.object(adapter, "_check_version", return_value="baseline"):
                    info = adapter._resolve_function("0.0.12")
                    self.assertEqual(info.resolution_source, "reader_module")
                    self.assertIs(info.func, fake_func)

    def test_both_missing_error(self):
        """When neither location has the function."""
        mock_pd = mock.MagicMock(spec=[])
        del mock_pd.get_stock_litigation_arbitration
        mock_reader = mock.MagicMock(spec=[])
        del mock_reader.get_stock_litigation_arbitration
        with mock.patch.dict(sys.modules, {"panda_data": mock_pd}):
            with mock.patch.dict(sys.modules, {adapter.READER_MODULE: mock_reader}):
                with mock.patch.object(adapter, "_check_version", return_value="baseline"):
                    with self.assertRaises(adapter.AdapterError):
                        adapter._resolve_function("0.0.12")

    def test_signature_missing_params(self):
        """Function lacks required parameters."""
        def bad_func(start_date=None, end_date=None):  # missing symbol, lawsuit_type, fields
            return _make_mock_df()
        with self.assertRaises(adapter.AdapterError):
            adapter._check_signature(bad_func)

    def test_signature_ok(self):
        """Function has all required parameters."""
        def good_func(start_date=None, end_date=None, symbol=None,
                      lawsuit_type=None, fields=None, **kwargs):
            return _make_mock_df()
        adapter._check_signature(good_func)  # no exception


# ---------------------------------------------------------------------------
# Output and envelope tests
# ---------------------------------------------------------------------------

class TestOutputEnvelope(unittest.TestCase):
    """§10.2 — JSON envelope, CSV output, format resolution."""

    def setUp(self):
        self.df = _make_mock_df()
        self.info = _mock_resolution_info()
        self.params = {"start_date": "20240101", "end_date": "20240630",
                       "symbol": ["000001.SZ"], "fields": adapter.ALL_FIELDS}

    def test_envelope_structure(self):
        env = adapter._build_envelope(self.info, self.params, self.df, preview_rows=20)
        self.assertEqual(env["endpoint"], adapter.ENDPOINT)
        self.assertEqual(env["sdk_version"], "0.0.12")
        self.assertEqual(env["compatibility_status"], "baseline")
        self.assertEqual(env["resolution_source"], "reader_module")
        self.assertEqual(env["row_count"], 3)
        self.assertEqual(env["result_status"], "success-data")
        self.assertEqual(env["schema_status"], "expected")
        self.assertEqual(env["missing_expected_columns"], [])
        self.assertEqual(env["extra_columns"], [])
        self.assertIn("symbol", env["column_dtypes"])
        self.assertIn("columns", env)
        self.assertIn("records", env)
        self.assertFalse(env["truncated"])

    def test_envelope_truncated(self):
        env = adapter._build_envelope(self.info, self.params, self.df, preview_rows=1)
        self.assertTrue(env["truncated"])
        self.assertEqual(env["returned_rows"], 1)
        self.assertEqual(len(env["records"]), 1)

    def test_rows_zero_metadata_only(self):
        env = adapter._build_envelope(self.info, self.params, self.df, preview_rows=0)
        self.assertEqual(env["returned_rows"], 0)
        self.assertEqual(env["records"], [])
        self.assertFalse(env["truncated"])  # 0=no preview, not "truncated"

    def test_empty_result_has_explicit_status(self):
        df = pd.DataFrame(columns=adapter.ALL_FIELDS)
        env = adapter._build_envelope(self.info, self.params, df, preview_rows=20)
        self.assertEqual(env["result_status"], "success-empty")
        self.assertEqual(env["schema_status"], "expected")
        self.assertEqual(env["missing_expected_columns"], [])

    def test_column_drift_has_explicit_status(self):
        df = pd.DataFrame({"symbol": ["000001.SZ"], "unexpected": [1]})
        env = adapter._build_envelope(self.info, self.params, df, preview_rows=20)
        self.assertEqual(env["schema_status"], "drift")
        self.assertIn("name", env["missing_expected_columns"])
        self.assertEqual(env["extra_columns"], ["unexpected"])

    def test_NaN_serialized_as_null(self):
        df = pd.DataFrame({"a": [1.0, np.nan], "b": ["x", "y"]})
        records = adapter._dataframe_to_records(df)
        self.assertEqual(records[0]["a"], 1.0)
        self.assertIsNone(records[1]["a"])

    def test_NaT_serialized_as_string(self):
        df = pd.DataFrame({"dt": [pd.NaT, pd.Timestamp("2024-01-01")]})
        records = adapter._dataframe_to_records(df)
        self.assertIsNone(records[0]["dt"])
        self.assertEqual(records[1]["dt"], "20240101")

    def test_format_resolution_json_suffix(self):
        self.assertEqual(adapter._resolve_format(Path("out.json"), None), "json")

    def test_format_resolution_csv_suffix(self):
        self.assertEqual(adapter._resolve_format(Path("out.csv"), None), "csv")

    def test_format_explicit_overrides_suffix(self):
        self.assertEqual(adapter._resolve_format(Path("out.csv"), "json"), "json")

    def test_format_no_suffix_defaults_json(self):
        self.assertEqual(adapter._resolve_format(Path("out"), None), "json")

    def test_format_no_output_no_format(self):
        self.assertIsNone(adapter._resolve_format(None, None))

    def test_format_conflict_rejected(self):
        with self.assertRaises(adapter.AdapterError):
            adapter._validate_format_conflict(Path("out.json"), "csv", "csv")

    def test_format_no_conflict(self):
        adapter._validate_format_conflict(Path("out.json"), "json", "json")  # ok
        adapter._validate_format_conflict(Path("out.csv"), None, "csv")  # ok

    def test_save_json_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "result.json"
            env = adapter._build_envelope(self.info, self.params, self.df, preview_rows=20)
            adapter._save_output(env, self.df, out, "json")
            saved = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(saved["row_count"], 3)
            self.assertFalse(saved["truncated"])
            self.assertEqual(len(saved["records"]), 3)

    def test_save_csv_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "result.csv"
            env = adapter._build_envelope(self.info, self.params, self.df, preview_rows=20)
            adapter._save_output(env, self.df, out, "csv")
            df_back = pd.read_csv(out)
            self.assertEqual(len(df_back), 3)


# ---------------------------------------------------------------------------
# Authentication tests
# ---------------------------------------------------------------------------

class TestAuthentication(unittest.TestCase):
    @mock.patch.object(adapter, "_ensure_authenticated")
    def test_execute_without_authorization_never_authenticates_or_queries(self, ensure_authenticated):
        func = mock.Mock(return_value=_make_mock_df(n_rows=1))
        with self.assertRaisesRegex(adapter.AdapterError, "--authorize-login"):
            adapter._execute(
                func,
                {"start_date": "20240101", "end_date": "20240102"},
                "0.0.12",
            )
        ensure_authenticated.assert_not_called()
        func.assert_not_called()

    @mock.patch.object(adapter, "_sdk_is_authenticated", return_value=True)
    def test_existing_auth_skips_login(self, _authenticated):
        with mock.patch.object(adapter.importlib, "import_module") as importer:
            adapter._ensure_authenticated("0.0.12", non_interactive=True)
        importer.assert_not_called()

    @mock.patch.object(adapter, "_sdk_is_authenticated", return_value=False)
    def test_dedicated_env_precedes_sdk_compat_env(self, _authenticated):
        sdk = mock.Mock()
        sdk.init_token.return_value = "sensitive-token"
        env = _without_auth_env()
        env.update(
            {
                "PANDA_DATA_USERNAME": "preferred-user",
                "PANDA_DATA_PASSWORD": "preferred-password",
                "PANDA_DATA_BASE_URL": "http://preferred.example",
                "DEFAULT_USERNAME": "fallback-user",
                "DEFAULT_PASSWORD": "fallback-password",
                "JAVA_SERVICE_BASE_URL": "http://fallback.example",
            }
        )
        with mock.patch.dict(os.environ, env, clear=True):
            with mock.patch.object(
                adapter.importlib,
                "import_module",
                return_value=sdk,
            ):
                adapter._ensure_authenticated("0.0.12", non_interactive=True)

        sdk.init_token.assert_called_once_with(
            username="preferred-user",
            password="preferred-password",
            base_url="http://preferred.example",
        )

    @mock.patch.object(adapter, "_sdk_is_authenticated", return_value=False)
    def test_non_interactive_missing_credentials(self, _authenticated):
        with mock.patch.dict(os.environ, _without_auth_env(), clear=True):
            with self.assertRaisesRegex(adapter.AuthError, "缺少 Panda Data 凭据"):
                adapter._ensure_authenticated("0.0.12", non_interactive=True)

    @mock.patch.object(adapter, "_sdk_is_authenticated", return_value=False)
    def test_login_failure_does_not_echo_password(self, _authenticated):
        sdk = mock.Mock()
        sdk.init_token.side_effect = RuntimeError(
            "username or password error: do-not-repeat"
        )
        with mock.patch.object(
            adapter.importlib,
            "import_module",
            return_value=sdk,
        ):
            with self.assertRaises(adapter.AuthError) as caught:
                adapter._ensure_authenticated(
                    "0.0.12",
                    username="test-user",
                    password="do-not-repeat",
                    non_interactive=True,
                )
        self.assertNotIn("do-not-repeat", str(caught.exception))

    @mock.patch.object(adapter, "_ensure_authenticated")
    def test_execute_authenticates_before_query(self, ensure_authenticated):
        func = mock.Mock(return_value=_make_mock_df(n_rows=1))
        result = adapter._execute(
            func,
            {"start_date": "20240101", "end_date": "20240102"},
            "0.0.12",
            authorize_login=True,
            auth_persistence="keep",
            username="test-user",
            base_url="http://example.test",
            non_interactive=True,
        )
        ensure_authenticated.assert_called_once_with(
            "0.0.12",
            username="test-user",
            base_url="http://example.test",
            non_interactive=True,
        )
        self.assertEqual(len(result), 1)

    def test_ephemeral_auth_cleans_on_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            auth_path = Path(tmp) / "user.json"
            func = mock.Mock(return_value=_make_mock_df(n_rows=1))
            with mock.patch.object(adapter, "_sdk_is_authenticated", return_value=False), \
                    mock.patch.object(adapter, "_persisted_auth_path", return_value=auth_path), \
                    mock.patch.object(adapter, "_ensure_authenticated") as ensure_authenticated, \
                    mock.patch.object(adapter, "_clear_transient_auth") as clear_auth:
                result = adapter._execute(
                    func,
                    {"start_date": "20240101", "end_date": "20240102"},
                    "0.0.12",
                    authorize_login=True,
                    auth_persistence="ephemeral",
                    non_interactive=True,
                )
            self.assertEqual(len(result), 1)
            ensure_authenticated.assert_called_once()
            clear_auth.assert_called_once_with()

    def test_ephemeral_auth_cleans_on_query_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            auth_path = Path(tmp) / "user.json"
            func = mock.Mock(side_effect=RuntimeError("404 not found"))
            with mock.patch.object(adapter, "_sdk_is_authenticated", return_value=False), \
                    mock.patch.object(adapter, "_persisted_auth_path", return_value=auth_path), \
                    mock.patch.object(adapter, "_ensure_authenticated"), \
                    mock.patch.object(adapter, "_clear_transient_auth") as clear_auth:
                with self.assertRaises(adapter.AuthError):
                    adapter._execute(
                        func,
                        {"start_date": "20240101", "end_date": "20240102"},
                        "0.0.12",
                        authorize_login=True,
                        auth_persistence="ephemeral",
                        non_interactive=True,
                    )
            clear_auth.assert_called_once_with()

    def test_ephemeral_auth_refuses_existing_persisted_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            auth_path = Path(tmp) / "user.json"
            auth_path.write_text("encrypted-state", encoding="utf-8")
            func = mock.Mock(return_value=_make_mock_df(n_rows=1))
            with mock.patch.object(adapter, "_sdk_is_authenticated", return_value=False), \
                    mock.patch.object(adapter, "_persisted_auth_path", return_value=auth_path), \
                    mock.patch.object(adapter, "_ensure_authenticated") as ensure_authenticated:
                with self.assertRaisesRegex(adapter.AdapterError, "已有 panda-data"):
                    adapter._execute(
                        func,
                        {"start_date": "20240101", "end_date": "20240102"},
                        "0.0.12",
                        authorize_login=True,
                        auth_persistence="ephemeral",
                    )
            ensure_authenticated.assert_not_called()
            func.assert_not_called()

    def test_keep_auth_does_not_clear(self):
        with tempfile.TemporaryDirectory() as tmp:
            auth_path = Path(tmp) / "user.json"
            func = mock.Mock(return_value=_make_mock_df(n_rows=1))
            with mock.patch.object(adapter, "_sdk_is_authenticated", return_value=False), \
                    mock.patch.object(adapter, "_persisted_auth_path", return_value=auth_path), \
                    mock.patch.object(adapter, "_ensure_authenticated"), \
                    mock.patch.object(adapter, "_clear_transient_auth") as clear_auth:
                adapter._execute(
                    func,
                    {"start_date": "20240101", "end_date": "20240102"},
                    "0.0.12",
                    authorize_login=True,
                    auth_persistence="keep",
                )
            clear_auth.assert_not_called()

    def test_http_502_is_server_unavailable(self):
        with self.assertRaisesRegex(adapter.AuthError, "登录服务暂时不可用"):
            adapter._classify_login_exception(
                RuntimeError("HTTP 502: Bad Gateway"),
                "0.0.12",
            )


# ---------------------------------------------------------------------------
# Exception classification tests
# ---------------------------------------------------------------------------

class TestExceptionClassification(unittest.TestCase):
    """§10.2 — SDK exception mapping."""

    def test_auth_401(self):
        with self.assertRaises(adapter.AuthError):
            adapter._classify_sdk_exception(
                Exception("HTTP 401 Unauthorized"), "0.0.12")

    def test_auth_403(self):
        with self.assertRaises(adapter.AuthError):
            adapter._classify_sdk_exception(
                Exception("403 Forbidden - invalid token"), "0.0.12")

    def test_not_initialized(self):
        with self.assertRaises(adapter.AuthError):
            adapter._classify_sdk_exception(
                Exception("client not initialized"), "0.0.12")

    def test_endpoint_not_found(self):
        with self.assertRaises(adapter.AuthError):
            adapter._classify_sdk_exception(
                Exception("404 not found"), "0.0.12")

    def test_server_error(self):
        with self.assertRaises(adapter.AuthError):
            adapter._classify_sdk_exception(
                Exception("500 Internal Server Error"), "0.0.12")

    def test_unknown_error(self):
        with self.assertRaises(adapter.AuthError):
            adapter._classify_sdk_exception(
                Exception("something weird happened"), "0.0.12")


# ---------------------------------------------------------------------------
# CLI integration tests
# ---------------------------------------------------------------------------

class TestCLIIntegration(unittest.TestCase):
    """§10.2 — end-to-end CLI parameter handling."""

    def setUp(self):
        self.mock_df = _make_mock_df()
        self.mock_info = _mock_resolution_info()

    @mock.patch.object(adapter, "_execute")
    @mock.patch.object(adapter, "_sdk_version")
    def test_missing_authorization_stops_before_sdk_or_query(self, sdk_version, execute):
        rc = adapter.main([
            "--start-date", "20240101",
            "--end-date", "20240630",
        ])
        self.assertEqual(rc, 2)
        sdk_version.assert_not_called()
        execute.assert_not_called()

    @mock.patch.object(adapter, "_auth_state_summary", return_value={
        "authenticated": False,
        "persisted_credentials_present": False,
    })
    @mock.patch.object(adapter, "_check_signature")
    @mock.patch.object(adapter, "_sdk_version", return_value="0.0.12")
    @mock.patch.object(adapter, "_resolve_function")
    @mock.patch.object(adapter, "_execute")
    def test_check_only_never_queries(
        self, execute, resolve, sdk_version, check_signature, auth_summary
    ):
        resolve.return_value = self.mock_info
        rc = adapter.main(["--check-only"])
        self.assertEqual(rc, 0)
        execute.assert_not_called()
        auth_summary.assert_called_once_with()

    @mock.patch.object(adapter, "_check_signature")  # no-op: mock funcs won't have real signatures
    @mock.patch.object(adapter, "_sdk_version", return_value="0.0.12")
    @mock.patch.object(adapter, "_resolve_function")
    @mock.patch.object(adapter, "_execute")
    def test_minimal_valid_call(self, mock_exec, mock_resolve, mock_ver, mock_sig):
        mock_resolve.return_value = self.mock_info
        mock_exec.return_value = self.mock_df

        rc = adapter.main([
            "--authorize-login",
            "--start-date", "2024-01-01",
            "--end-date", "20240630",
            "--symbol", "000001.SZ",
        ])
        self.assertEqual(rc, 0)

    @mock.patch.object(adapter, "_check_signature")
    @mock.patch.object(adapter, "_sdk_version", return_value="0.0.12")
    @mock.patch.object(adapter, "_resolve_function")
    @mock.patch.object(adapter, "_execute")
    def test_lawsuit_type_chinese(self, mock_exec, mock_resolve, mock_ver, mock_sig):
        mock_resolve.return_value = self.mock_info
        mock_exec.return_value = self.mock_df

        rc = adapter.main([
            "--authorize-login",
            "--start-date", "20240101",
            "--end-date", "20240630",
            "--symbol", "000001.SZ",
            "--lawsuit-type", "民事,行政",
        ])
        self.assertEqual(rc, 0)

    @mock.patch.object(adapter, "_check_signature")
    @mock.patch.object(adapter, "_sdk_version", return_value="0.0.12")
    @mock.patch.object(adapter, "_resolve_function")
    @mock.patch.object(adapter, "_execute")
    def test_fields_with_auto_inject(self, mock_exec, mock_resolve, mock_ver, mock_sig):
        mock_resolve.return_value = self.mock_info
        mock_exec.return_value = self.mock_df

        rc = adapter.main([
            "--authorize-login",
            "--start-date", "20240101",
            "--end-date", "20240630",
            "--symbol", "000001.SZ",
            "--fields", "name,involved_amount",
        ])
        self.assertEqual(rc, 0)

    @mock.patch.object(adapter, "_check_signature")
    @mock.patch.object(adapter, "_sdk_version", return_value="0.0.12")
    @mock.patch.object(adapter, "_resolve_function")
    @mock.patch.object(adapter, "_execute")
    def test_output_json_file(self, mock_exec, mock_resolve, mock_ver, mock_sig):
        mock_resolve.return_value = self.mock_info
        mock_exec.return_value = self.mock_df
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "result.json"
            rc = adapter.main([
                "--authorize-login",
                "--start-date", "20240101",
                "--end-date", "20240630",
                "--symbol", "000001.SZ",
                "--output", str(out),
            ])
            self.assertEqual(rc, 0)
            self.assertTrue(out.exists())

    @mock.patch.object(adapter, "_check_signature")
    @mock.patch.object(adapter, "_sdk_version", return_value="0.0.12")
    @mock.patch.object(adapter, "_resolve_function")
    @mock.patch.object(adapter, "_execute")
    def test_format_suffix_conflict(self, mock_exec, mock_resolve, mock_ver, mock_sig):
        mock_resolve.return_value = self.mock_info
        mock_exec.return_value = self.mock_df
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "result.json"
            rc = adapter.main([
                "--authorize-login",
                "--start-date", "20240101",
                "--end-date", "20240630",
                "--symbol", "000001.SZ",
                "--output", str(out),
                "--format", "csv",
            ])
            self.assertNotEqual(rc, 0)

    @mock.patch.object(adapter, "_check_signature")
    @mock.patch.object(adapter, "_sdk_version", return_value="0.0.12")
    @mock.patch.object(adapter, "_resolve_function")
    @mock.patch.object(adapter, "_execute")
    def test_rows_zero(self, mock_exec, mock_resolve, mock_ver, mock_sig):
        mock_resolve.return_value = self.mock_info
        mock_exec.return_value = self.mock_df

        rc = adapter.main([
            "--authorize-login",
            "--start-date", "20240101",
            "--end-date", "20240630",
            "--symbol", "000001.SZ",
            "--rows", "0",
        ])
        self.assertEqual(rc, 0)

    @mock.patch.object(adapter, "_check_signature")
    @mock.patch.object(adapter, "_sdk_version", return_value="0.0.12")
    @mock.patch.object(adapter, "_resolve_function")
    @mock.patch.object(adapter, "_execute")
    def test_empty_dataframe(self, mock_exec, mock_resolve, mock_ver, mock_sig):
        mock_resolve.return_value = self.mock_info
        mock_exec.return_value = pd.DataFrame(columns=adapter.ALL_FIELDS)

        rc = adapter.main([
            "--authorize-login",
            "--start-date", "20240101",
            "--end-date", "20240630",
            "--symbol", "000001.SZ",
        ])
        self.assertEqual(rc, 0)  # empty is not an error

    @mock.patch.object(adapter, "_check_signature")
    @mock.patch.object(adapter, "_sdk_version", return_value="0.0.12")
    @mock.patch.object(adapter, "_resolve_function")
    @mock.patch.object(adapter, "_execute")
    def test_schema_drift_columns_preserved(self, mock_exec, mock_resolve, mock_ver, mock_sig):
        """Missing expected columns + extra columns handled gracefully."""
        mock_resolve.return_value = self.mock_info
        df = pd.DataFrame({
            "symbol": ["000001.SZ"],
            "info_date": ["20240101"],
            "extra_new_field": [42],
        })
        mock_exec.return_value = df

        rc = adapter.main([
            "--authorize-login",
            "--start-date", "20240101",
            "--end-date", "20240630",
            "--symbol", "000001.SZ",
        ])
        self.assertEqual(rc, 0)

    def test_missing_start_date(self):
        rc = adapter.main([
            "--authorize-login",
            "--end-date", "20240630",
            "--symbol", "000001.SZ",
        ])
        self.assertEqual(rc, 2)

    @mock.patch.object(adapter, "_check_signature")
    @mock.patch.object(adapter, "_sdk_version", return_value="0.0.12")
    @mock.patch.object(adapter, "_resolve_function")
    @mock.patch.object(adapter, "_execute")
    def test_negative_rows_rejected(self, mock_exec, mock_resolve, mock_ver, mock_sig):
        mock_resolve.return_value = self.mock_info
        mock_exec.return_value = self.mock_df
        rc = adapter.main([
            "--authorize-login",
            "--start-date", "20240101",
            "--end-date", "20240630",
            "--rows", "-1",
        ])
        self.assertNotEqual(rc, 0)


# ---------------------------------------------------------------------------
# SDK missing / import error tests
# ---------------------------------------------------------------------------

class TestSDKMissing(unittest.TestCase):
    """§10.2 — environment error handling."""

    @mock.patch.object(adapter, "_sdk_version", side_effect=adapter.AdapterError(
        "未安装 panda-data。请安装 panda-data>=0.0.12,<0.1"))
    def test_sdk_not_installed(self, _m):
        rc = adapter.main([
            "--authorize-login",
            "--start-date", "20240101",
            "--end-date", "20240630",
            "--symbol", "000001.SZ",
        ])
        self.assertEqual(rc, 2)

    @mock.patch.object(adapter, "_sdk_version", return_value="0.0.12")
    def test_module_not_found_in_resolve(self, _m):
        """When panda_data module can't be imported."""
        missing = ModuleNotFoundError("No module named 'panda_data'")
        missing.name = "panda_data"
        with mock.patch.object(
            adapter.importlib, "import_module", side_effect=missing
        ):
            rc = adapter.main([
                "--authorize-login",
                "--start-date", "20240101",
                "--end-date", "20240630",
            ])
        self.assertEqual(rc, 2)


# ---------------------------------------------------------------------------
# Duplicate value rejection tests
# ---------------------------------------------------------------------------

class TestDuplicateRejection(unittest.TestCase):
    """§10.2 — duplicate values in list parameters must error."""

    @mock.patch.object(adapter, "_sdk_version", return_value="0.0.12")
    def test_duplicate_symbol_rejected(self, _m):
        rc = adapter.main([
            "--authorize-login",
            "--start-date", "20240101",
            "--end-date", "20240630",
            "--symbol", "000001.SZ,000001.SZ",
        ])
        self.assertNotEqual(rc, 0)

    @mock.patch.object(adapter, "_sdk_version", return_value="0.0.12")
    def test_duplicate_fields_rejected(self, _m):
        rc = adapter.main([
            "--authorize-login",
            "--start-date", "20240101",
            "--end-date", "20240630",
            "--fields", "name,name",
        ])
        self.assertNotEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
