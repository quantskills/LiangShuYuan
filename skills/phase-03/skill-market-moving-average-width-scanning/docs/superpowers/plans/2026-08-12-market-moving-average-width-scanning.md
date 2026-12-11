# Market Moving Average Width Scanning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a complete QuantSkills Community Skill that computes point-in-time A-share moving-average breadth, compares five benchmark indices, classifies explainable market states, and publishes validated Parquet/JSON/Markdown production artifacts.

**Architecture:** Create one independent repository with a short root declaration layer, a typed Python package under `market-moving-average-width-scanning/`, and a read-only production-result layer. Historical backfill and daily incremental runs share the same pure calculation functions; PandaData access, universe construction, calculations, state rules, persistence, reporting, and validation remain separate modules.

**Tech Stack:** Python 3.10+, `panda_data>=0.0.12`, pandas, NumPy, PyArrow, PyYAML, jsonschema, pytest, pytest-cov, Hypothesis, standard-library dataclasses and argparse.

---

## Preconditions and working directory

Execute every command from:

```bash
cd /Users/dmiwu/work/PythonProject/PandaAIQuant/claude_code_skills/skill-market-moving-average-width-scanning
```

The directory is currently not a Git repository. Task 1 initializes it as an independent repository before the first commit. Read the approved design before implementation:

```text
docs/specs/2026-08-12-market-moving-average-width-scanning-design.md
```

Do not commit PandaData credentials, raw licensed data, generated full-history Parquet files, or production run caches.

## Locked file map

```text
skill-market-moving-average-width-scanning/
├── .gitignore
├── LICENSE
├── pyproject.toml
├── SKILL.md
├── README.md
├── README.en.md
├── AGENTS.md
├── CLAUDE.md
├── HERMES.md
├── OPENCLAW.md
├── skill.json
├── docs/specs/2026-08-12-market-moving-average-width-scanning-design.md
├── docs/superpowers/plans/2026-08-12-market-moving-average-width-scanning.md
├── market-moving-average-width-scanning/
│   ├── SKILL.md
│   ├── config/defaults.yml
│   ├── references/data_guide.md
│   ├── references/market_state_rules.md
│   ├── references/market_state.schema.json
│   ├── references/manual_validation.md
│   ├── scripts/scan.py
│   ├── scripts/validate.py
│   ├── src/market_breadth/
│   │   ├── __init__.py
│   │   ├── cli.py
│   │   ├── config.py
│   │   ├── models.py
│   │   ├── errors.py
│   │   ├── data_adapter/{__init__.py,gateway.py,panda.py,normalize.py,retry.py,benchmarks.py}
│   │   ├── universes/{__init__.py,builder.py}
│   │   ├── breadth/{__init__.py,calculator.py}
│   │   ├── indicators/{__init__.py,changes.py,arrangement.py,divergence.py,peaks.py,cross_market.py}
│   │   ├── state_engine/{__init__.py,scoring.py,classifier.py}
│   │   ├── storage/{__init__.py,cache.py,parquet.py,json_output.py,publisher.py}
│   │   ├── pipeline/{__init__.py,backfill.py,daily.py,common.py}
│   │   ├── reporting.py
│   │   └── validation.py
│   └── tests/
│       ├── fixtures/
│       ├── unit/
│       ├── integration/
│       └── golden/
└── market-moving-average-width-scanning-production/
    ├── SKILL.md
    ├── MANIFEST.example.json
    ├── latest/.gitkeep
    ├── history/.gitkeep
    └── validation/.gitkeep
```

Each Python file above has one responsibility. Do not introduce a second calculation path inside CLI or reporting code.

### Task 1: Initialize the repository and Python package

**Files:**
- Create: `.gitignore`
- Create: `pyproject.toml`
- Create: `market-moving-average-width-scanning/src/market_breadth/__init__.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/data_adapter/__init__.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/universes/__init__.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/breadth/__init__.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/indicators/__init__.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/state_engine/__init__.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/storage/__init__.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/pipeline/__init__.py`
- Create: `market-moving-average-width-scanning/tests/unit/test_package.py`

- [ ] **Step 1: Initialize the independent Git repository**

Run:

```bash
git init -b main
```

Expected: `Initialized empty Git repository` and `git branch --show-current` prints `main`.

- [ ] **Step 2: Write the failing package import test**

```python
def test_package_exposes_version() -> None:
    import market_breadth

    assert market_breadth.__version__ == "0.1.0"
```

- [ ] **Step 3: Run the test and verify the package does not exist**

Run:

```bash
python -m pytest market-moving-average-width-scanning/tests/unit/test_package.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'market_breadth'`.

- [ ] **Step 4: Create the project configuration and minimal package**

Use this dependency and pytest configuration in `pyproject.toml`:

```toml
[build-system]
requires = ["setuptools>=69", "wheel"]
build-backend = "setuptools.build_meta"

[project]
name = "market-moving-average-width-scanning"
version = "0.1.0"
requires-python = ">=3.10"
dependencies = [
  "panda_data>=0.0.12",
  "pandas>=2.0",
  "numpy>=1.24",
  "pyarrow>=14",
  "PyYAML>=6",
  "jsonschema>=4.20",
]

[project.optional-dependencies]
dev = ["pytest>=8", "pytest-cov>=5", "hypothesis>=6"]

[tool.setuptools]
package-dir = {"" = "market-moving-average-width-scanning/src"}

[tool.setuptools.packages.find]
where = ["market-moving-average-width-scanning/src"]

[tool.pytest.ini_options]
testpaths = ["market-moving-average-width-scanning/tests"]
pythonpath = ["market-moving-average-width-scanning/src"]
addopts = "-ra"
markers = ["online: requires authorized PandaData credentials and network access"]
```

Create `__init__.py`:

```python
"""Point-in-time A-share moving-average breadth analysis."""

__version__ = "0.1.0"
```

Create each subpackage `__init__.py` with a one-line module docstring naming its responsibility; do not re-export implementation functions until their public APIs are stable.

Create `.gitignore` with these exact exclusions:

```gitignore
.venv/
__pycache__/
*.py[cod]
.pytest_cache/
.coverage
htmlcov/
*.tmp
*.bak
.env
market-moving-average-width-scanning-production/latest/*
market-moving-average-width-scanning-production/history/*
market-moving-average-width-scanning-production/validation/*
market-moving-average-width-scanning-production/.validation/
market-moving-average-width-scanning/.cache/
!market-moving-average-width-scanning-production/latest/.gitkeep
!market-moving-average-width-scanning-production/history/.gitkeep
!market-moving-average-width-scanning-production/validation/.gitkeep
```

- [ ] **Step 5: Install, test, and commit**

Run:

```bash
python -m pip install -e '.[dev]'
python -m pytest market-moving-average-width-scanning/tests/unit/test_package.py -v
git add .gitignore pyproject.toml docs market-moving-average-width-scanning/src/market_breadth market-moving-average-width-scanning/tests/unit/test_package.py
git commit -m "build: initialize market breadth skill package"
```

Expected: one passing test and a clean commit.

### Task 2: Define configuration, domain enums, and quality thresholds

**Files:**
- Create: `market-moving-average-width-scanning/config/defaults.yml`
- Create: `market-moving-average-width-scanning/src/market_breadth/models.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/config.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/errors.py`
- Test: `market-moving-average-width-scanning/tests/unit/test_config.py`

- [ ] **Step 1: Write failing tests for defaults and validation**

```python
from pathlib import Path
import pytest

from market_breadth.config import load_settings

CONFIG = Path("market-moving-average-width-scanning/config/defaults.yml")


def test_default_settings_are_versioned() -> None:
    settings = load_settings(CONFIG)
    assert settings.rule_version == "breadth-rules-v1"
    assert settings.price_mode == "unadjusted"
    assert settings.ma_windows == (5, 20, 60, 120)
    assert settings.percentile_window == 250
    assert settings.benchmark_names["all_a"] == "中证全指"


def test_coverage_threshold_order_is_enforced(tmp_path: Path) -> None:
    path = tmp_path / "bad.yml"
    path.write_text("coverage:\n  block_below: 0.96\n  warn_below: 0.95\n", encoding="utf-8")
    with pytest.raises(ValueError, match="block_below"):
        load_settings(path)
```

- [ ] **Step 2: Run the tests and verify failure**

Run: `python -m pytest market-moving-average-width-scanning/tests/unit/test_config.py -v`

Expected: FAIL because `market_breadth.config` is missing.

- [ ] **Step 3: Implement immutable models and errors**

Define these exact public types in `models.py`:

```python
from dataclasses import dataclass
from enum import Enum


class Universe(str, Enum):
    ALL_A = "all_a"
    HS300 = "hs300"
    ZZ500 = "zz500"
    CHINEXT = "chinext"
    STAR50 = "star50"


class CoverageBand(str, Enum):
    BLOCKED = "blocked"
    WARNING = "warning"
    PASS = "pass"


@dataclass(frozen=True)
class Settings:
    rule_version: str
    data_version: str
    price_mode: str
    ma_windows: tuple[int, ...]
    percentile_window: int
    change_windows: tuple[int, ...]
    min_listing_days: int
    coverage_block_below: float
    coverage_warn_below: float
    low_percentile: float
    high_percentile: float
    confirm_days: int
    arrangement_tolerance: float
    peak_lookback: int
    peak_min_drop: float
    benchmark_names: dict[str, str]
```

Define `ConfigurationError`, `DataContractError`, `AuthenticationError`, `InsufficientCoverageError`, `PublicationError`, and `ValidationError` as `RuntimeError` subclasses in `errors.py`.

- [ ] **Step 4: Add the versioned YAML and loader**

`defaults.yml` must contain:

```yaml
rule_version: breadth-rules-v1
data_version: real-v1
price_mode: unadjusted
ma_windows: [5, 20, 60, 120]
percentile_window: 250
change_windows: [5, 20]
min_listing_days: 60
coverage:
  block_below: 0.90
  warn_below: 0.95
state:
  low_percentile: 0.10
  high_percentile: 0.90
  confirm_days: 2
  arrangement_tolerance: 0.01
peak:
  lookback: 20
  min_drop: 0.05
benchmark_names:
  all_a: 中证全指
  hs300: 沪深300
  zz500: 中证500
  chinext: 创业板指
  star50: 科创50
```

Implement `load_settings(path: Path) -> Settings` with this construction pattern, followed by explicit numeric range and unique-positive-window checks:

```python
def load_settings(path: Path) -> Settings:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    block = float(raw["coverage"]["block_below"])
    warn = float(raw["coverage"]["warn_below"])
    if not 0 < block < warn <= 1:
        raise ValueError("coverage block_below must be lower than warn_below")
    ma_windows = tuple(int(value) for value in raw["ma_windows"])
    if any(value <= 0 for value in ma_windows) or len(set(ma_windows)) != len(ma_windows):
        raise ValueError("ma_windows must contain unique positive integers")
    if raw["price_mode"] != "unadjusted":
        raise ValueError("V1 price_mode must be unadjusted")
    return Settings(
        rule_version=str(raw["rule_version"]), data_version=str(raw["data_version"]),
        price_mode=str(raw["price_mode"]), ma_windows=ma_windows,
        percentile_window=int(raw["percentile_window"]),
        change_windows=tuple(int(value) for value in raw["change_windows"]),
        min_listing_days=int(raw["min_listing_days"]), coverage_block_below=block,
        coverage_warn_below=warn, low_percentile=float(raw["state"]["low_percentile"]),
        high_percentile=float(raw["state"]["high_percentile"]),
        confirm_days=int(raw["state"]["confirm_days"]),
        arrangement_tolerance=float(raw["state"]["arrangement_tolerance"]),
        peak_lookback=int(raw["peak"]["lookback"]),
        peak_min_drop=float(raw["peak"]["min_drop"]),
        benchmark_names={str(k): str(v) for k, v in raw["benchmark_names"].items()},
    )
```

- [ ] **Step 5: Run tests and commit**

Run:

```bash
python -m pytest market-moving-average-width-scanning/tests/unit/test_config.py -v
git add market-moving-average-width-scanning/config market-moving-average-width-scanning/src/market_breadth/{models.py,config.py,errors.py} market-moving-average-width-scanning/tests/unit/test_config.py
git commit -m "feat: add versioned breadth configuration"
```

Expected: both tests PASS.

### Task 3: Build the PandaData gateway, retries, and schema normalization

**Files:**
- Create: `market-moving-average-width-scanning/src/market_breadth/data_adapter/gateway.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/data_adapter/panda.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/data_adapter/retry.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/data_adapter/normalize.py`
- Create: `market-moving-average-width-scanning/references/data_guide.md`
- Test: `market-moving-average-width-scanning/tests/unit/test_data_adapter.py`

- [ ] **Step 1: Write failing tests for credential safety, retry, and aliases**

```python
import pandas as pd
import pytest

from market_breadth.data_adapter.normalize import normalize_daily
from market_breadth.data_adapter.panda import credentials_from_env


def test_credentials_are_environment_only(monkeypatch) -> None:
    monkeypatch.delenv("PANDA_DATA_USERNAME", raising=False)
    monkeypatch.delenv("PANDA_DATA_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="PANDA_DATA_USERNAME"):
        credentials_from_env()


def test_daily_aliases_normalize_to_stable_schema() -> None:
    raw = pd.DataFrame({
        "trade_date": ["20260811"],
        "stock_symbol": ["000001.SZ"],
        "close": [10.5],
        "trade_status": [1],
        "name": ["平安银行"],
    })
    got = normalize_daily(raw)
    assert list(got.columns) == ["date", "symbol", "close", "trade_status", "name"]
    assert got.loc[0, "date"] == "2026-08-11"


def test_request_chunks_stay_below_sdk_limit() -> None:
    chunks = date_chunks("20200101", "20260811", max_calendar_days=1460)
    assert chunks[0][0] == "20200101"
    assert chunks[-1][1] == "20260811"
    assert all((pd.Timestamp(end) - pd.Timestamp(start)).days <= 1460 for start, end in chunks)
```

- [ ] **Step 2: Run the tests and verify failure**

Run: `python -m pytest market-moving-average-width-scanning/tests/unit/test_data_adapter.py -v`

Expected: FAIL because adapter modules do not exist.

- [ ] **Step 3: Define the testable gateway contract**

In `gateway.py`, define a `Protocol` with these methods and DataFrame returns:

```python
class MarketDataGateway(Protocol):
    def trade_calendar(self, start_date: str, end_date: str) -> pd.DataFrame:
        raise NotImplementedError
    def trade_list(self, date: str) -> pd.DataFrame:
        raise NotImplementedError
    def stock_daily(self, symbols: list[str], start_date: str, end_date: str) -> pd.DataFrame:
        raise NotImplementedError
    def stock_detail(self, symbols: list[str]) -> pd.DataFrame:
        raise NotImplementedError
    def index_detail(self) -> pd.DataFrame:
        raise NotImplementedError
    def index_weights(self, index_symbol: str, start_date: str, end_date: str) -> pd.DataFrame:
        raise NotImplementedError
    def index_daily(self, symbols: list[str], start_date: str, end_date: str) -> pd.DataFrame:
        raise NotImplementedError
```

This protocol is the only dependency allowed in universe and pipeline modules.

- [ ] **Step 4: Implement the concrete gateway and normalizers**

Use the installed SDK signatures verified on 2026-08-12:

```python
panda_data.get_trade_cal(start_date="20260101", end_date="20260811", exchange="SH", is_trading_day=1)
panda_data.get_trade_list(date="20260811", exchange="SH")
panda_data.get_stock_daily(symbol=["000001.SZ"], start_date="20260101", end_date="20260811", st=True)
panda_data.get_stock_detail(symbol=["000001.SZ"], status=None)
panda_data.get_index_detail(symbol=None, status=1)
panda_data.get_index_weights(index_symbol=benchmark_symbols["hs300"], start_date="20260101", end_date="20260811")
panda_data.get_index_daily(symbol=list(benchmark_symbols.values()), start_date="20260101", end_date="20260811")
```

Implement `_call_with_retry(fn, *, attempts=6, base_wait=1.0, **kwargs)` so token code `200004` triggers re-login, rate-limit code `500010` and network errors retry with bounded exponential waits, and schema/authentication failures are not swallowed. Use `logging`; never include credential values.

```python
def credentials_from_env() -> tuple[str, str]:
    username = os.environ.get("PANDA_DATA_USERNAME")
    password = os.environ.get("PANDA_DATA_PASSWORD")
    if not username or not password:
        raise AuthenticationError(
            "Set PANDA_DATA_USERNAME and PANDA_DATA_PASSWORD in the process environment"
        )
    return username, password


def _call_with_retry(fn: Callable[..., T], *, attempts: int = 6,
                     base_wait: float = 1.0, **kwargs: object) -> T:
    for attempt in range(attempts):
        try:
            return fn(**kwargs)
        except ServiceError as exc:
            message = str(exc)
            if "200004" in message and attempt + 1 < attempts:
                panda_data.init_token(*credentials_from_env())
                continue
            if "500010" not in message or attempt + 1 == attempts:
                raise
        except (TimeoutError, ConnectionError, OSError):
            if attempt + 1 == attempts:
                raise
        time.sleep(min(base_wait * 2**attempt, 30.0))
    raise AssertionError("retry loop must return or raise")
```

`PandaDataGateway.from_environment()` calls `credentials_from_env()`, then `panda_data.init_token(username=username, password=password)`, and returns a gateway whose seven public methods call `_call_with_retry` and the matching normalizer.

Because `get_stock_daily` and `get_index_daily` reject ranges longer than five years, split every request into contiguous chunks of at most 1,460 calendar days and concatenate with primary-key deduplication. Split security lists into deterministic sorted batches of 200 symbols, so retries repeat only one bounded batch.

Normalizers must accept only documented aliases and produce stable schemas:

```python
DAILY_ALIASES = {
    "date": ("date", "trade_date"),
    "symbol": ("symbol", "stock_symbol"),
    "close": ("close",),
    "trade_status": ("trade_status",),
    "name": ("name", "stock_name"),
}
```

Raise `DataContractError` if a required canonical field has no source alias, reject duplicate `date + symbol` rows, convert dates to ISO strings, and coerce `close` to numeric without filling nulls.

```python
def normalize_daily(raw: pd.DataFrame) -> pd.DataFrame:
    renamed = _rename_aliases(raw, DAILY_ALIASES)
    out = renamed[["date", "symbol", "close", "trade_status", "name"]].copy()
    out["date"] = pd.to_datetime(out["date"], errors="raise").dt.strftime("%Y-%m-%d")
    out["close"] = pd.to_numeric(out["close"], errors="coerce")
    if out.duplicated(["date", "symbol"]).any():
        raise DataContractError("duplicate daily date+symbol rows")
    return out.sort_values(["symbol", "date"]).reset_index(drop=True)
```

- [ ] **Step 5: Document the exact SDK contract, test, and commit**

Record the seven signatures above, authentication variables, date format, stable schemas, error codes, and field alias policy in `references/data_guide.md`.

Run:

```bash
python -m pytest market-moving-average-width-scanning/tests/unit/test_data_adapter.py -v
git add market-moving-average-width-scanning/src/market_breadth/data_adapter market-moving-average-width-scanning/references/data_guide.md market-moving-average-width-scanning/tests/unit/test_data_adapter.py
git commit -m "feat: add PandaData gateway and contracts"
```

Expected: adapter tests PASS without network access.

### Task 4: Resolve five benchmark indices by name

**Files:**
- Create: `market-moving-average-width-scanning/src/market_breadth/data_adapter/benchmarks.py`
- Test: `market-moving-average-width-scanning/tests/unit/test_benchmarks.py`
- Test fixture: `market-moving-average-width-scanning/tests/fixtures/index_detail.csv`

- [ ] **Step 1: Create a fixture and failing name-resolution test**

The fixture must contain five rows with columns `symbol,name,status`, using deterministic offline symbols `IDX.ALL`, `IDX.300`, `IDX.500`, `IDX.CYB`, and `IDX.KC50`.

```python
from market_breadth.data_adapter.benchmarks import resolve_benchmark_symbols


def test_resolves_every_configured_benchmark(index_detail, settings) -> None:
    got = resolve_benchmark_symbols(index_detail, settings.benchmark_names)
    assert got == {
        "all_a": "IDX.ALL",
        "hs300": "IDX.300",
        "zz500": "IDX.500",
        "chinext": "IDX.CYB",
        "star50": "IDX.KC50",
    }
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest market-moving-average-width-scanning/tests/unit/test_benchmarks.py -v`

Expected: FAIL because `resolve_benchmark_symbols` is missing.

- [ ] **Step 3: Implement strict resolution**

```python
def resolve_benchmark_symbols(
    index_detail: pd.DataFrame,
    benchmark_names: dict[str, str],
) -> dict[str, str]:
    active = index_detail.loc[index_detail["status"].eq(1)]
    resolved: dict[str, str] = {}
    for universe, name in benchmark_names.items():
        matches = active.loc[active["name"].eq(name), "symbol"].drop_duplicates()
        if len(matches) != 1:
            raise DataContractError(
                f"benchmark {name!r} resolved to {len(matches)} active symbols"
            )
        resolved[universe] = str(matches.iloc[0])
    return resolved
```

Do not add guessed provider symbols as fallback values.

- [ ] **Step 4: Test and commit**

Run:

```bash
python -m pytest market-moving-average-width-scanning/tests/unit/test_benchmarks.py -v
git add market-moving-average-width-scanning/src/market_breadth/data_adapter/benchmarks.py market-moving-average-width-scanning/tests/{fixtures/index_detail.csv,unit/test_benchmarks.py}
git commit -m "feat: resolve benchmark indices from PandaData"
```

Expected: PASS and all five logical universes resolve exactly once.

### Task 5: Build point-in-time universe membership

**Files:**
- Create: `market-moving-average-width-scanning/src/market_breadth/universes/builder.py`
- Test: `market-moving-average-width-scanning/tests/unit/test_universes.py`

- [ ] **Step 1: Write failing tests for eligibility and historical weights**

```python
def test_all_a_excludes_st_suspension_and_young_listing() -> None:
    got = build_all_a_membership(
        date="2026-08-11",
        trade_list=trade_list_fixture(),
        daily=daily_status_fixture(),
        details=stock_detail_fixture(),
        trading_days=calendar_fixture(),
        min_listing_days=60,
    )
    assert set(got.loc[got["included"], "symbol"]) == {"000001.SZ"}
    assert set(got.loc[~got["included"], "exclusion_reason"]) == {
        "risk_warning", "suspended", "listing_age"
    }


def test_index_membership_never_uses_future_snapshot() -> None:
    got = expand_index_membership(weights_fixture(), ["2026-06-30", "2026-07-01"])
    assert got.query("date == '2026-06-30'")["snapshot_date"].max() <= "2026-06-30"


def test_stock_delisted_after_analysis_date_remains_historically_eligible() -> None:
    details = stock_detail_fixture(delist_date="2026-12-31")
    got = build_all_a_membership(
        "2026-08-11", trade_list_fixture(), daily_status_fixture(),
        details, calendar_fixture(), 60,
    )
    assert bool(got.query("symbol == '000001.SZ'").iloc[0]["included"])
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest market-moving-average-width-scanning/tests/unit/test_universes.py -v`

Expected: FAIL because universe functions are missing.

- [ ] **Step 3: Implement all-A eligibility with explicit reasons**

`build_all_a_membership(date, trade_list, daily, details, trading_days, min_listing_days)` must return:

```text
date, universe, symbol, included, exclusion_reason, source, snapshot_date
```

Apply rules in this deterministic order: absent from the date-specific trade list, not yet listed or already delisted as of the analysis date, risk warning (`name` begins with `ST`, `*ST`, or contains the normalized risk-warning marker), suspended (`trade_status != 1`), listing age below 60 trading days, included. Current `status=0` alone must never remove a stock from dates before its `delist_date`. Preserve excluded rows for auditability.

```python
def _active_as_of(details: pd.DataFrame, date: str) -> pd.Series:
    listed = details["list_date"].le(date)
    not_delisted = details["delist_date"].isna() | details["delist_date"].gt(date)
    return listed & not_delisted


def _exclusion_reason(row: pd.Series, min_listing_days: int) -> str:
    if not row["in_trade_list"]:
        return "not_trade_listed"
    if not row["active_as_of"]:
        return "not_active_as_of"
    if row["risk_warning"]:
        return "risk_warning"
    if row["trade_status"] != 1:
        return "suspended"
    if row["listing_trading_days"] < min_listing_days:
        return "listing_age"
    return ""
```

- [ ] **Step 4: Implement as-of index snapshots**

For each requested trading date, select the maximum `weights.date <= requested_date`, then emit that snapshot's members. Never backfill from a later snapshot. Add a `missing_historical_snapshot` quality error if no earlier snapshot exists.

```python
def _snapshot_date(weights: pd.DataFrame, requested_date: str) -> str:
    candidates = weights.loc[weights["date"].le(requested_date), "date"]
    if candidates.empty:
        raise DataContractError(f"missing_historical_snapshot:{requested_date}")
    return str(candidates.max())
```

The four index universes use historical weights; `all_a` does not use 中证全指 constituents.

- [ ] **Step 5: Test invariants and commit**

Run:

```bash
python -m pytest market-moving-average-width-scanning/tests/unit/test_universes.py -v
git add market-moving-average-width-scanning/src/market_breadth/universes market-moving-average-width-scanning/tests/unit/test_universes.py
git commit -m "feat: build point-in-time stock universes"
```

Expected: PASS; every included row has an empty exclusion reason and every excluded row has exactly one reason.

### Task 6: Compute security moving averages and breadth facts

**Files:**
- Create: `market-moving-average-width-scanning/src/market_breadth/breadth/calculator.py`
- Test: `market-moving-average-width-scanning/tests/unit/test_breadth.py`

- [ ] **Step 1: Write failing arithmetic and denominator tests**

```python
def test_close_equal_to_ma_is_not_above() -> None:
    prices = prices_for_two_symbols_with_equal_ma5()
    got = compute_security_mas(prices, windows=(5,))
    row = got.query("symbol == '000001.SZ'").iloc[-1]
    assert not bool(row["above_ma5"])


def test_breadth_uses_calculable_count_not_eligible_count() -> None:
    got = aggregate_breadth(membership_with_one_short_history(), security_mas(), (120,))
    row = got.iloc[0]
    assert row["eligible_count"] == 3
    assert row["calculable_count"] == 2
    assert row["above_ma_count"] == 1
    assert row["breadth"] == 0.5
    assert row["coverage"] == 2 / 3
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest market-moving-average-width-scanning/tests/unit/test_breadth.py -v`

Expected: FAIL because breadth functions are missing.

- [ ] **Step 3: Implement security-level moving averages**

Sort by `symbol,date`, reject duplicate keys and non-positive closes, then compute:

```python
for window in windows:
    ma_col = f"ma{window}"
    out[ma_col] = out.groupby("symbol", sort=False)["close"].transform(
        lambda values: values.rolling(window, min_periods=window).mean()
    )
    out[f"above_ma{window}"] = out["close"].gt(out[ma_col])
    out.loc[out[ma_col].isna(), f"above_ma{window}"] = pd.NA
```

- [ ] **Step 4: Implement breadth aggregation and invariants**

Join included membership to security MAs on `date,symbol`. For each `date,universe,ma_window`, calculate the five agreed counts/ratios. If `calculable_count == 0`, set breadth to null and emit `no_calculable_members`; do not emit zero breadth.

Assert:

```python
assert (above_ma_count <= calculable_count).all()
assert (calculable_count <= eligible_count).all()
assert breadth.dropna().between(0, 1).all()
assert coverage.between(0, 1).all()
```

- [ ] **Step 5: Test and commit**

Run:

```bash
python -m pytest market-moving-average-width-scanning/tests/unit/test_breadth.py -v
git add market-moving-average-width-scanning/src/market_breadth/breadth market-moving-average-width-scanning/tests/unit/test_breadth.py
git commit -m "feat: calculate moving-average breadth"
```

Expected: PASS for equality, missing-history, and invariant cases.

### Task 7: Add historical percentiles, changes, and multi-period arrangements

**Files:**
- Create: `market-moving-average-width-scanning/src/market_breadth/indicators/changes.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/indicators/arrangement.py`
- Test: `market-moving-average-width-scanning/tests/unit/test_changes.py`
- Test: `market-moving-average-width-scanning/tests/unit/test_arrangement.py`

- [ ] **Step 1: Write failing no-lookahead percentile tests**

```python
def test_percentile_uses_only_prior_observations() -> None:
    series = pd.Series([0.1, 0.2, 0.3, 0.4], index=pd.date_range("2026-01-01", periods=4))
    got = trailing_percentile(series, window=3)
    assert pd.isna(got.iloc[2])
    assert got.iloc[3] == 1.0


def test_change_metrics_use_trading_rows() -> None:
    got = add_change_metrics(breadth_fixture(), windows=(5, 20))
    assert got.iloc[20]["breadth_change_20d"] == pytest.approx(
        got.iloc[20]["breadth"] - got.iloc[0]["breadth"]
    )
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest market-moving-average-width-scanning/tests/unit/test_changes.py -v`

Expected: FAIL because the indicator functions are missing.

- [ ] **Step 3: Implement prior-only percentile and changes**

For each current position `i`, use exactly `series.iloc[i-window:i]`; return null until `i >= window`; compute `mean(history <= current)`. Add 5-day and 20-day differences and `breadth_slope_5d = breadth_change_5d / 5`. Compute a second prior-only 250-day percentile for `breadth_change_5d` to normalize the speed score.

```python
def trailing_percentile(series: pd.Series, window: int) -> pd.Series:
    result = pd.Series(np.nan, index=series.index, dtype=float)
    for i in range(window, len(series)):
        history = series.iloc[i - window:i].dropna()
        current = series.iloc[i]
        if len(history) == window and pd.notna(current):
            result.iloc[i] = float(history.le(current).mean())
    return result


def add_change_metrics(frame: pd.DataFrame, windows: tuple[int, ...]) -> pd.DataFrame:
    out = frame.sort_values(["universe", "ma_window", "date"]).copy()
    grouped = out.groupby(["universe", "ma_window"], sort=False)["breadth"]
    for window in windows:
        out[f"breadth_change_{window}d"] = grouped.diff(window)
    out["breadth_slope_5d"] = out["breadth_change_5d"] / 5.0
    return out
```

- [ ] **Step 4: Write and satisfy arrangement tests**

Use these stable labels:

```python
ARRANGEMENTS = {
    "short_stronger", "short_weaker", "synchronous_expansion",
    "synchronous_contraction", "short_repair_unconfirmed",
    "short_weak_long_strong", "conflict",
}
```

`classify_arrangement(row, tolerance)` compares MA5/20/60/120 levels and their 5-day changes. Differences within tolerance are equal. Synchronous labels require all available period changes to share a sign; missing MA60 or MA120 produces `conflict`, not an inferred long-term label.

```python
def classify_arrangement(row: Mapping[str, float], tolerance: float) -> str:
    levels = [row[f"ma{window}_breadth"] for window in (5, 20, 60, 120)]
    changes = [row[f"ma{window}_change_5d"] for window in (5, 20, 60, 120)]
    if any(pd.isna(value) for value in levels + changes):
        return "conflict"
    if all(value > tolerance for value in changes):
        return "synchronous_expansion"
    if all(value < -tolerance for value in changes):
        return "synchronous_contraction"
    if levels[0] > levels[1] + tolerance and changes[0] > 0:
        return "short_stronger"
    if levels[0] < levels[1] - tolerance and changes[0] < 0:
        return "short_weaker"
    if changes[0] > tolerance and changes[1] <= tolerance:
        return "short_repair_unconfirmed"
    if changes[0] < -tolerance and levels[2] > levels[0] + tolerance:
        return "short_weak_long_strong"
    return "conflict"
```

- [ ] **Step 5: Run both suites and commit**

Run:

```bash
python -m pytest market-moving-average-width-scanning/tests/unit/test_changes.py market-moving-average-width-scanning/tests/unit/test_arrangement.py -v
git add market-moving-average-width-scanning/src/market_breadth/indicators/{changes.py,arrangement.py} market-moving-average-width-scanning/tests/unit/{test_changes.py,test_arrangement.py}
git commit -m "feat: add breadth change and arrangement indicators"
```

Expected: PASS and the first 250 percentile rows remain null.

### Task 8: Add index analytics, divergence, and future-safe peak decay

**Files:**
- Create: `market-moving-average-width-scanning/src/market_breadth/indicators/divergence.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/indicators/peaks.py`
- Test: `market-moving-average-width-scanning/tests/unit/test_divergence.py`
- Test: `market-moving-average-width-scanning/tests/unit/test_peaks.py`

- [ ] **Step 1: Write failing divergence tests**

```python
def test_rising_index_and_falling_breadth_is_negative_divergence() -> None:
    row = detect_divergence(index_return_20d=0.062, breadth_change_20d=-0.17,
                            index_new_high_60d=False, breadth_peak_gap=0.0)
    assert row.direction == "index_up_breadth_down"
    assert row.active is True


def test_falling_index_and_rising_breadth_is_positive_divergence() -> None:
    row = detect_divergence(index_return_20d=-0.04, breadth_change_5d=0.08,
                            index_new_high_60d=False, breadth_peak_gap=0.0)
    assert row.direction == "index_down_breadth_up"
```

- [ ] **Step 2: Write the future-safe peak test and verify failure**

```python
def test_peak_is_confirmed_only_after_observed_drop() -> None:
    values = pd.Series([0.60, 0.70, 0.82, 0.81, 0.76])
    got = confirm_peaks(values, lookback=5, min_drop=0.05)
    assert not bool(got.loc[2, "confirmed"])
    assert got.loc[4, "peak_index"] == 2
    assert bool(got.loc[4, "confirmed"])
```

Run both test files; expected FAIL because functions are absent.

- [ ] **Step 3: Implement index features and divergence strength**

Compute 1/5/20/60-row returns, 20/60/120-day prior-high flags, rolling drawdown, and trend sign. Divergence direction is determined by signed index return and signed breadth change. Define strength as the clipped mean of the absolute historical-percentile distances of the two signals, in `[0,1]`; record start date and consecutive duration.

```python
def add_index_features(frame: pd.DataFrame) -> pd.DataFrame:
    out = frame.sort_values(["benchmark_index", "date"]).copy()
    grouped = out.groupby("benchmark_index", sort=False)["close"]
    for window in (1, 5, 20, 60):
        out[f"return_{window}d"] = grouped.pct_change(window, fill_method=None)
    for window in (20, 60, 120):
        prior_high = grouped.transform(lambda value: value.shift(1).rolling(window).max())
        out[f"new_high_{window}d"] = out["close"].gt(prior_high)
    running_high = grouped.cummax()
    out["drawdown"] = out["close"] / running_high - 1.0
    return out
```

- [ ] **Step 4: Implement lagged peak confirmation**

At each date, find the highest breadth in the trailing `lookback` rows including the current row. Confirm it only when a later observed breadth is at least `min_drop` below that peak. Emit `peak_date`, `confirmation_date`, `peak_value`, `drop_from_peak`, and `confirmed`; never inspect rows after the confirmation date.

```python
for i, current in enumerate(values):
    start = max(0, i - lookback + 1)
    local_values = values.iloc[start:i + 1].to_numpy(dtype=float)
    peak_index = start + int(np.nanargmax(local_values))
    peak_value = float(values.iloc[peak_index])
    confirmed = peak_index < i and peak_value - float(current) >= min_drop
    rows.append({"confirmation_index": i, "peak_index": peak_index,
                 "peak_value": peak_value, "drop_from_peak": peak_value - float(current),
                 "confirmed": confirmed})
```

For divergence strength, first compute prior-only historical percentiles for index return and breadth change, then use:

```python
strength = float(np.clip(
    abs(index_return_percentile - 0.5) + abs(breadth_change_percentile - 0.5),
    0.0, 1.0,
))
```

- [ ] **Step 5: Test and commit**

Run:

```bash
python -m pytest market-moving-average-width-scanning/tests/unit/test_divergence.py market-moving-average-width-scanning/tests/unit/test_peaks.py -v
git add market-moving-average-width-scanning/src/market_breadth/indicators/{divergence.py,peaks.py} market-moving-average-width-scanning/tests/unit/{test_divergence.py,test_peaks.py}
git commit -m "feat: detect index divergence and breadth peak decay"
```

Expected: PASS and no peak is marked on its own date.

### Task 9: Compare all five indices and universes

**Files:**
- Create: `market-moving-average-width-scanning/src/market_breadth/indicators/cross_market.py`
- Test: `market-moving-average-width-scanning/tests/unit/test_cross_market.py`

- [ ] **Step 1: Write failing ranking and pairwise-spread tests**

```python
def test_return_and_breadth_rankings_are_independent() -> None:
    comparison, spreads = compare_markets(cross_market_fixture())
    assert comparison.iloc[0]["return_rank_20d"] == 1
    assert comparison.iloc[0]["breadth_rank_ma20"] == 2
    assert bool(comparison.iloc[0]["participation_mismatch"])
    pair = spreads.query("left_index == 'hs300' and right_index == 'zz500'").iloc[0]
    assert pair["return_20d_spread"] == pytest.approx(0.041)
    assert pair["ma20_breadth_spread"] == pytest.approx(-0.083)
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest market-moving-average-width-scanning/tests/unit/test_cross_market.py -v`

Expected: FAIL because `compare_markets` is missing.

- [ ] **Step 3: Implement comparison tables**

For each date, rank descending with `method="min"` for index 20-day return, MA20 breadth, MA20 percentile, and 5-day repair speed. Generate all unordered pairs with `itertools.combinations`, then emit both the raw left-minus-right spreads and the logical left/right identifiers. `participation_mismatch` is true when return rank differs from breadth rank by at least one.

```python
def _rank(group: pd.DataFrame, column: str) -> pd.Series:
    return group[column].rank(method="min", ascending=False).astype("Int64")


def _pairwise(group: pd.DataFrame) -> list[dict[str, object]]:
    indexed = group.set_index("universe")
    rows: list[dict[str, object]] = []
    for left, right in combinations(sorted(indexed.index), 2):
        rows.append({
            "date": group["date"].iloc[0], "left_index": left, "right_index": right,
            "return_20d_spread": indexed.loc[left, "return_20d"] - indexed.loc[right, "return_20d"],
            "ma20_breadth_spread": indexed.loc[left, "ma20_breadth"] - indexed.loc[right, "ma20_breadth"],
        })
    return rows
```

- [ ] **Step 4: Implement structure labels**

Apply these deterministic labels in order and keep the matched evidence:

1. all five MA20 and MA60 changes positive -> `broad_synchronous_expansion`;
2. HS300 return ranks first while HS300 breadth rank is lower -> `large_cap_index_narrow_leadership`;
3. ZZ500 breadth and repair speed rank first -> `mid_cap_leadership`;
4. CHINEXT and STAR50 both outrank HS300 in breadth change -> `growth_led_repair`;
5. CHINEXT and STAR50 breadth ranks differ by at least two -> `growth_internal_divergence`;
6. all five MA20 changes negative -> `synchronous_contraction`;
7. otherwise -> `structural_conflict`.

Implement the ordered rules as a tuple of named predicates so the first match and every supporting metric are recorded in the output rather than hidden in nested conditionals.

```python
STRUCTURE_RULE_ORDER = (
    "broad_synchronous_expansion", "large_cap_index_narrow_leadership",
    "mid_cap_leadership", "growth_led_repair", "growth_internal_divergence",
    "synchronous_contraction", "structural_conflict",
)
```

- [ ] **Step 5: Test and commit**

Run:

```bash
python -m pytest market-moving-average-width-scanning/tests/unit/test_cross_market.py -v
git add market-moving-average-width-scanning/src/market_breadth/indicators/cross_market.py market-moving-average-width-scanning/tests/unit/test_cross_market.py
git commit -m "feat: add five-market comparison"
```

Expected: comparison, mismatch, pairwise spread, and structure-label tests PASS.

### Task 10: Implement the explainable state engine

**Files:**
- Create: `market-moving-average-width-scanning/src/market_breadth/state_engine/scoring.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/state_engine/classifier.py`
- Create: `market-moving-average-width-scanning/references/market_state_rules.md`
- Test: `market-moving-average-width-scanning/tests/unit/test_state_engine.py`

- [ ] **Step 1: Write failing score, evidence, and confirmation tests**

```python
def test_heat_score_uses_locked_weights() -> None:
    score = heat_score(ma20_pct=0.8, ma60_pct=0.6, speed_pct=0.7,
                       arrangement_score=75.0, cross_confirmation=0.6)
    assert score == pytest.approx(70.25)


def test_state_requires_three_evidence_items_and_two_days() -> None:
    got = classify_state(two_day_bottom_repair_fixture(), settings())
    assert got.iloc[0]["candidate_state"] == "bottom_repair"
    assert got.iloc[0]["confirmed_state"] == "state_uncertain"
    assert got.iloc[1]["confirmed_state"] == "bottom_repair"
    assert len(got.iloc[1]["evidence"]) >= 3


def test_blocked_coverage_forces_unknown() -> None:
    got = classify_state(low_coverage_fixture(0.89), settings())
    assert got.iloc[0]["confirmed_state"] == "unknown"
    assert pd.isna(got.iloc[0]["confidence"])
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest market-moving-average-width-scanning/tests/unit/test_state_engine.py -v`

Expected: FAIL because state modules are absent.

- [ ] **Step 3: Implement scoring**

```python
def heat_score(ma20_pct: float, ma60_pct: float, speed_pct: float,
               arrangement_score: float, cross_confirmation: float) -> float:
    return round(
        30 * ma20_pct
        + 25 * ma60_pct
        + 20 * speed_pct
        + 0.15 * arrangement_score
        + 10 * cross_confirmation,
        6,
    )
```

Map arrangements to scores: synchronous expansion 100, short stronger 75, repair unconfirmed 65, conflict 50, short weak/long strong 40, short weaker 25, synchronous contraction 0.

```python
ARRANGEMENT_SCORES = {
    "synchronous_expansion": 100.0,
    "short_stronger": 75.0,
    "short_repair_unconfirmed": 65.0,
    "conflict": 50.0,
    "short_weak_long_strong": 40.0,
    "short_weaker": 25.0,
    "synchronous_contraction": 0.0,
}
```

- [ ] **Step 4: Implement candidate rules, conflicts, and confidence**

Use the approved five candidate rules and retain every matched rule. If multiple mutually exclusive base states match, emit `state_uncertain` plus `conflicting_rules`. Require two consecutive identical candidates for confirmation. Warnings for divergence and peak decay remain separate and do not silently replace the base state.

```python
def candidate_states(row: Mapping[str, float], settings: Settings) -> list[str]:
    low = min(row["ma20_percentile"], row["ma60_percentile"]) <= settings.low_percentile
    high = min(row["ma20_percentile"], row["ma60_percentile"]) >= settings.high_percentile
    repairing = row["ma20_change_5d"] > 0 and row["ma20_change_20d"] >= 0
    diverging = row["index_return_20d"] > 0 and (
        row["ma20_change_20d"] < 0 or row["peak_decay"] or row["cross_market_divergence"]
    )
    if low:
        return ["bottom_repair" if repairing else "oversold_ice"]
    if diverging:
        return ["high_divergence"]
    if high and row["cross_confirmation"] >= 0.6:
        return ["high_boil"]
    if (row["ma20_change_5d"] > 0 and row["ma60_change_5d"] > 0
            and row["arrangement"] == "synchronous_expansion"):
        return ["trend_expansion"]
    return []
```

For non-Unknown rows calculate:

```text
confidence = 0.35 * coverage_component
           + 0.25 * evidence_agreement
           + 0.20 * threshold_margin
           + 0.20 * cross_confirmation
```

Set `coverage_component = min(coverage / coverage_warn_below, 1)`. Set `evidence_agreement` to supporting evidence count divided by all non-missing evidence considered. Set `threshold_margin` to the selected rule's smallest normalized distance beyond its threshold, clipped to `[0,1]`. Clip final confidence to `[0,1]`; rows in the warning coverage band therefore receive a direct confidence penalty. Require at least three evidence records containing `metric`, `value`, `threshold`, `direction`, and `source_date`.

```python
def _confirm_candidates(candidates: pd.Series, days: int) -> pd.Series:
    same_run = candidates.groupby(candidates.ne(candidates.shift()).cumsum()).cumcount() + 1
    return candidates.where(same_run.ge(days), "state_uncertain")


def _quality_state(coverage: float, block: float, warn: float) -> str:
    if coverage < block:
        return "blocked"
    if coverage < warn:
        return "warning"
    return "pass"
```

- [ ] **Step 5: Document rules, test, and commit**

Document all labels, formulas, seed thresholds, conflict behavior, two-day confirmation, and the fact that confidence is not a return probability.

Run:

```bash
python -m pytest market-moving-average-width-scanning/tests/unit/test_state_engine.py -v
git add market-moving-average-width-scanning/src/market_breadth/state_engine market-moving-average-width-scanning/references/market_state_rules.md market-moving-average-width-scanning/tests/unit/test_state_engine.py
git commit -m "feat: classify explainable market states"
```

Expected: scoring, coverage, evidence, conflict, and two-day confirmation tests PASS.

### Task 11: Persist Parquet tables and validate daily JSON

**Files:**
- Create: `market-moving-average-width-scanning/src/market_breadth/storage/parquet.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/storage/cache.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/storage/json_output.py`
- Create: `market-moving-average-width-scanning/references/market_state.schema.json`
- Test: `market-moving-average-width-scanning/tests/unit/test_storage.py`
- Golden file: `market-moving-average-width-scanning/tests/golden/market_state.json`

- [ ] **Step 1: Write failing round-trip and schema tests**

```python
def test_partition_round_trip_preserves_primary_key(tmp_path) -> None:
    write_partition(breadth_fixture(), tmp_path, table="breadth", date="2026-08-11")
    got = read_table(tmp_path, "breadth")
    assert not got.duplicated(["date", "universe", "ma_window"]).any()


def test_daily_json_matches_schema(golden_market_state, market_state_schema) -> None:
    jsonschema.validate(golden_market_state, market_state_schema)


def test_cache_key_changes_with_data_contract_version() -> None:
    assert cache_key("stock_daily", {"date": "20260811"}, "real-v1") != cache_key(
        "stock_daily", {"date": "20260811"}, "real-v2"
    )
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest market-moving-average-width-scanning/tests/unit/test_storage.py -v`

Expected: FAIL because storage modules and schema do not exist.

- [ ] **Step 3: Implement partitioned Parquet IO**

Write date-partition files as `table/date=YYYY-MM-DD/part-0.parquet` with a temporary suffix followed by `os.replace`. Before writing, enforce each table's primary key from the design and sort deterministically. CSV export reads the same normalized table and never recomputes metrics.

These partitions are the resumable working cache under `market-moving-average-width-scanning/.cache/`. Cache keys include endpoint name, canonical request parameters, data-contract version, and normalized schema version. Production publication consolidates each table to the six approved files under `market-moving-average-width-scanning-production/history/*.parquet`; it never publishes raw endpoint responses.

```python
PRIMARY_KEYS = {
    "universe_membership": ["date", "universe", "symbol"],
    "breadth": ["date", "universe", "ma_window"],
    "derived_indicators": ["date", "universe", "ma_window"],
    "market_states": ["date", "universe", "rule_version"],
    "index_comparison": ["date", "benchmark_index"],
    "pairwise_spreads": ["date", "left_index", "right_index"],
}


def write_partition(frame: pd.DataFrame, root: Path, table: str, date: str) -> Path:
    key = PRIMARY_KEYS[table]
    if frame.duplicated(key).any():
        raise DataContractError(f"duplicate primary key in {table}")
    target = root / table / f"date={date}" / "part-0.parquet"
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".parquet.tmp")
    frame.sort_values(key).to_parquet(temporary, index=False)
    os.replace(temporary, target)
    return target
```

- [ ] **Step 4: Define and enforce daily JSON**

The JSON Schema must require `date`, `data_version`, `rule_version`, `price_mode`, `generated_at`, `benchmark_symbols`, `universes`, `index_comparison`, `pairwise_spreads`, `cross_universe_state`, and `data_quality`. Set `additionalProperties: false` at the root and define evidence item fields explicitly.

`build_daily_payload(date, settings, benchmark_symbols, universes, comparisons, spreads, cross_state, quality)` converts NumPy/pandas scalars to JSON-native values, uses ISO timestamps, validates against the schema before writing, and writes UTF-8 with `ensure_ascii=False`.

```python
def write_daily_payload(payload: dict[str, object], schema: dict[str, object], path: Path) -> None:
    jsonschema.validate(payload, schema)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)
```

- [ ] **Step 5: Test and commit**

Run:

```bash
python -m pytest market-moving-average-width-scanning/tests/unit/test_storage.py -v
git add market-moving-average-width-scanning/src/market_breadth/storage market-moving-average-width-scanning/references/market_state.schema.json market-moving-average-width-scanning/tests/{unit/test_storage.py,golden/market_state.json}
git commit -m "feat: add validated result storage"
```

Expected: Parquet round-trip and JSON Schema tests PASS.

### Task 12: Build shared backfill and daily pipelines

**Files:**
- Create: `market-moving-average-width-scanning/src/market_breadth/pipeline/common.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/pipeline/backfill.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/pipeline/daily.py`
- Test: `market-moving-average-width-scanning/tests/integration/test_pipeline_consistency.py`

- [ ] **Step 1: Write the failing backfill-versus-daily test**

```python
def test_backfill_equals_repeated_daily_runs(fake_gateway, settings, tmp_path) -> None:
    batch = run_backfill(fake_gateway, settings, "2026-01-02", "2026-03-31", tmp_path / "batch")
    daily = pd.concat([
        run_daily(fake_gateway, settings, date, tmp_path / "daily").breadth
        for date in fake_gateway.trading_dates("2026-01-02", "2026-03-31")
    ], ignore_index=True)
    pd.testing.assert_frame_equal(
        canonicalize(batch.breadth), canonicalize(daily), check_dtype=True
    )
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest market-moving-average-width-scanning/tests/integration/test_pipeline_consistency.py -v`

Expected: FAIL because pipeline functions are absent.

- [ ] **Step 3: Implement the common pure calculation pipeline**

Define `calculate_range(inputs: NormalizedInputs, settings: Settings) -> PipelineResult`. It performs only universe construction, breadth, indicators, index comparison, state classification, and payload creation. It must not import `panda_data`, read credentials, parse CLI arguments, or write production files.

```python
@dataclass(frozen=True)
class NormalizedInputs:
    calendar: pd.DataFrame
    trade_lists: dict[str, pd.DataFrame]
    stock_daily: pd.DataFrame
    stock_detail: pd.DataFrame
    index_detail: pd.DataFrame
    index_weights: dict[str, pd.DataFrame]
    index_daily: pd.DataFrame


@dataclass(frozen=True)
class PipelineResult:
    universe_membership: pd.DataFrame
    breadth: pd.DataFrame
    derived_indicators: pd.DataFrame
    market_states: pd.DataFrame
    index_comparison: pd.DataFrame
    pairwise_spreads: pd.DataFrame
    daily_payloads: dict[str, dict[str, object]]
    quality: pd.DataFrame
```

`calculate_range` calls the modules in this fixed order:

```python
membership = build_universes(inputs, settings)
security_mas = compute_security_mas(inputs.stock_daily, settings.ma_windows)
breadth = aggregate_breadth(membership, security_mas, settings.ma_windows)
derived = build_derived_indicators(breadth, inputs.index_daily, settings)
comparison, spreads = compare_markets(derived)
states = classify_all_states(derived, comparison, settings)
return assemble_pipeline_result(membership, breadth, derived, states, comparison, spreads, settings)
```

- [ ] **Step 4: Implement orchestration and warm-up rules**

`run_backfill` resolves the last three years when no dates are supplied, fetches an additional `max(ma_windows) + percentile_window + max(change_windows)` trading-row warm-up, computes once, and only publishes requested dates.

`run_daily` loads cached history, fetches through the requested completed trading day, recomputes the smallest affected tail, and returns the same `PipelineResult` schema. A source revision requires an explicit `recompute_start_date` and records `revision_reason`.

```python
warmup_rows = max(settings.ma_windows) + settings.percentile_window + max(settings.change_windows)
requested_dates = trading_dates_between(calendar, start_date, end_date)
fetch_start = trading_date_offset(calendar, requested_dates[0], -warmup_rows)
inputs = fetch_and_normalize(gateway, fetch_start, requested_dates[-1], settings)
result = calculate_range(inputs, settings)
return slice_result_dates(result, set(requested_dates))
```

- [ ] **Step 5: Test and commit**

Run:

```bash
python -m pytest market-moving-average-width-scanning/tests/unit market-moving-average-width-scanning/tests/integration/test_pipeline_consistency.py -v
git add market-moving-average-width-scanning/src/market_breadth/pipeline market-moving-average-width-scanning/tests/integration/test_pipeline_consistency.py
git commit -m "feat: add shared backfill and daily pipelines"
```

Expected: all tests PASS and batch/daily frames are byte-stable after canonical sorting.

### Task 13: Add reporting and safe production publication

**Files:**
- Create: `market-moving-average-width-scanning/src/market_breadth/reporting.py`
- Create: `market-moving-average-width-scanning/src/market_breadth/storage/publisher.py`
- Create: `market-moving-average-width-scanning-production/MANIFEST.example.json`
- Test: `market-moving-average-width-scanning/tests/unit/test_reporting.py`
- Test: `market-moving-average-width-scanning/tests/integration/test_publication.py`

- [ ] **Step 1: Write failing evidence-only report tests**

```python
def test_report_contains_only_payload_facts(golden_market_state) -> None:
    report = render_markdown(golden_market_state)
    assert "数据日期：2026-08-11" in report
    assert "不构成投资建议" in report
    assert "政策利好" not in report
    assert "建议买入" not in report
```

- [ ] **Step 2: Write failing rollback test**

```python
def test_failed_validation_preserves_previous_latest(tmp_path) -> None:
    seed_valid_publication(tmp_path, marker="old")
    with pytest.raises(PublicationError):
        publish_result(invalid_result(), tmp_path)
    assert json.loads((tmp_path / "latest/market_state.json").read_text())["marker"] == "old"
```

- [ ] **Step 3: Implement deterministic Markdown reporting**

Render sections for summary, five universes, five indices, pairwise differences, divergences, evidence, and quality warnings. Every sentence must be built from payload fields; use a fixed phrase table keyed by state and structure labels.

```python
STATE_PHRASES = {
    "oversold_ice": "宽度处于历史极低区域",
    "bottom_repair": "低位宽度正在修复",
    "trend_expansion": "中短期参与度同步扩散",
    "high_boil": "多周期参与度处于历史高位",
    "high_divergence": "指数强势与内部参与度出现分化",
    "state_uncertain": "指标之间存在冲突",
    "unknown": "数据质量不足，无法分类",
}


def render_markdown(payload: Mapping[str, object]) -> str:
    lines = [f"# 市场均线宽度报告", "", f"数据日期：{payload['date']}"]
    lines.extend(render_universe_sections(payload["universes"], STATE_PHRASES))
    lines.extend(render_index_comparison(payload["index_comparison"]))
    lines.extend(["", "本报告仅供研究与教育使用，不构成投资建议。"]) 
    return "\n".join(lines) + "\n"
```

- [ ] **Step 4: Implement staged publication and manifest checksums**

Write a complete staged batch under a temporary directory in the production parent. Validate JSON schema, primary keys, coverage rules, and expected files. Compute SHA-256 for each artifact. Back up current `latest`, replace files, write `MANIFEST.json` last as the commit marker, and restore the backup on any exception.

Acquire an exclusive `fcntl.flock` on `production_root/.publish.lock` for the full operation so two daily jobs cannot interleave. `write_and_validate_stage` writes the three latest files plus all six history tables; `backup_latest` copies the previous latest directory; `replace_latest_files` uses `os.replace` per validated file; `restore_latest` copies the backup back if any replace or manifest write fails; `write_manifest_last` uses a temporary file plus `os.replace`.

The six consolidated history filenames are exactly `universe_membership.parquet`, `breadth.parquet`, `derived_indicators.parquet`, `market_states.parquet`, `index_comparison.parquet`, and `pairwise_spreads.parquet`.

`MANIFEST.example.json` must show concrete example values for `data_date`, `generated_at`, `data_version`, `rule_version`, `price_mode`, five resolved benchmark symbols, command, validation status, and file hashes made of 64 hexadecimal characters.

```python
def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def publish_result(result: PipelineResult, production_root: Path) -> None:
    stage = Path(tempfile.mkdtemp(prefix="breadth-publish-", dir=production_root.parent))
    backup = production_root / ".latest.backup"
    try:
        write_and_validate_stage(result, stage)
        backup_latest(production_root / "latest", backup)
        replace_latest_files(stage / "latest", production_root / "latest")
        write_manifest_last(stage / "MANIFEST.json", production_root / "MANIFEST.json")
    except Exception as exc:
        restore_latest(backup, production_root / "latest")
        raise PublicationError(str(exc)) from exc
```

- [ ] **Step 5: Test and commit**

Run:

```bash
python -m pytest market-moving-average-width-scanning/tests/unit/test_reporting.py market-moving-average-width-scanning/tests/integration/test_publication.py -v
git add market-moving-average-width-scanning/src/market_breadth/{reporting.py,storage/publisher.py} market-moving-average-width-scanning-production/MANIFEST.example.json market-moving-average-width-scanning/tests/{unit/test_reporting.py,integration/test_publication.py}
git commit -m "feat: publish validated market breadth results"
```

Expected: evidence-only reporting, checksum, rollback, and concurrent-publisher tests PASS.

### Task 14: Add CLI entry points

**Files:**
- Create: `market-moving-average-width-scanning/src/market_breadth/cli.py`
- Create: `market-moving-average-width-scanning/scripts/scan.py`
- Create: `market-moving-average-width-scanning/scripts/validate.py`
- Test: `market-moving-average-width-scanning/tests/unit/test_cli.py`

- [ ] **Step 1: Write failing parser and credential-leak tests**

```python
def test_scan_parser_has_backfill_and_daily() -> None:
    parser = build_scan_parser()
    assert parser.parse_args(["backfill"]).command == "backfill"
    assert parser.parse_args(["daily", "--date", "2026-08-11"]).date == "2026-08-11"


def test_parser_rejects_credential_arguments() -> None:
    help_text = build_scan_parser().format_help()
    assert "password" not in help_text.lower()
    assert "username" not in help_text.lower()


def test_validate_modes_are_mutually_exclusive() -> None:
    parser = build_validate_parser()
    assert parser.parse_args(["--offline"]).offline
    with pytest.raises(SystemExit):
        parser.parse_args(["--offline", "--online"])
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest market-moving-average-width-scanning/tests/unit/test_cli.py -v`

Expected: FAIL because the CLI is missing.

- [ ] **Step 3: Implement exact commands**

`scan.py` delegates to `market_breadth.cli.main_scan` and exposes:

```text
backfill [--start-date YYYY-MM-DD] [--end-date YYYY-MM-DD]
         [--universes all_a,hs300,zz500,chinext,star50]
         [--percentile-window 120|250|500] [--output-dir PATH]
daily [--date YYYY-MM-DD] [--recompute-start-date YYYY-MM-DD]
      [--revision-reason TEXT] [--output-dir PATH]
```

Require `--revision-reason` whenever `--recompute-start-date` is supplied. `validate.py` delegates to `main_validate` and provides mutually exclusive validation modes: `--offline`, `--online`, `--consistency BACKFILL_DIR`, `--prepare-manual-sample OUTPUT_CSV`, and `--manual-sample INPUT_CSV`. Consistency mode also requires `--daily-output` and accepts `--latest-days` defaulting to 20; sample preparation accepts `--sample-size` defaulting to 20 and a required reproducibility seed.

```python
def build_scan_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="scan.py")
    commands = parser.add_subparsers(dest="command", required=True)
    backfill = commands.add_parser("backfill")
    backfill.add_argument("--start-date", type=iso_date)
    backfill.add_argument("--end-date", type=iso_date)
    backfill.add_argument("--universes", type=parse_universes,
                          default="all_a,hs300,zz500,chinext,star50")
    backfill.add_argument("--percentile-window", type=int, choices=(120, 250, 500), default=250)
    backfill.add_argument("--output-dir", type=Path)
    daily = commands.add_parser("daily")
    daily.add_argument("--date", type=iso_date)
    daily.add_argument("--recompute-start-date", type=iso_date)
    daily.add_argument("--revision-reason")
    daily.add_argument("--output-dir", type=Path)
    return parser


def build_validate_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="validate.py")
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument("--offline", action="store_true")
    modes.add_argument("--online", action="store_true")
    modes.add_argument("--consistency", type=Path, metavar="BACKFILL_DIR")
    modes.add_argument("--prepare-manual-sample", type=Path, metavar="OUTPUT_CSV")
    modes.add_argument("--manual-sample", type=Path, metavar="INPUT_CSV")
    parser.add_argument("--daily-output", type=Path)
    parser.add_argument("--latest-days", type=int, default=20)
    parser.add_argument("--sample-size", type=int, default=20)
    parser.add_argument("--seed", type=int)
    return parser
```

- [ ] **Step 4: Test help and error exits**

Run:

```bash
python market-moving-average-width-scanning/scripts/scan.py --help
python market-moving-average-width-scanning/scripts/validate.py --help
python -m pytest market-moving-average-width-scanning/tests/unit/test_cli.py -v
```

Expected: help lists no credential parameters; invalid date and invalid universe exit with code 2.

- [ ] **Step 5: Commit**

Run:

```bash
git add market-moving-average-width-scanning/src/market_breadth/cli.py market-moving-average-width-scanning/scripts market-moving-average-width-scanning/tests/unit/test_cli.py
git commit -m "feat: add breadth scan command line interfaces"
```

Expected: the commit contains CLI delegation and parser tests only.

### Task 15: Add offline validation, causal tests, and golden fixtures

**Files:**
- Create: `market-moving-average-width-scanning/src/market_breadth/validation.py`
- Create: `market-moving-average-width-scanning/tests/integration/test_causality.py`
- Create: `market-moving-average-width-scanning/tests/integration/test_golden_output.py`
- Create: `market-moving-average-width-scanning/tests/unit/test_invariants.py`
- Create: deterministic CSV fixtures under `market-moving-average-width-scanning/tests/fixtures/`

- [ ] **Step 1: Write a future-data causality test**

```python
def test_appending_future_rows_does_not_change_past(fake_gateway, settings) -> None:
    before = calculate_until(fake_gateway, settings, "2026-06-30")
    fake_gateway.append_future_fixture("2026-07-01")
    after = calculate_until(fake_gateway, settings, "2026-06-30")
    assert stable_hash(before) == stable_hash(after)
```

- [ ] **Step 2: Add property tests for breadth invariants**

Use Hypothesis to generate integer triples satisfying `0 <= above <= calculable <= eligible`, and verify emitted breadth/coverage ranges. Add a separate generated case with `calculable=0` and assert breadth is null.

```python
@given(eligible=st.integers(min_value=1, max_value=5000), data=st.data())
def test_count_invariants(eligible: int, data) -> None:
    calculable = data.draw(st.integers(min_value=0, max_value=eligible))
    above = data.draw(st.integers(min_value=0, max_value=calculable))
    breadth = None if calculable == 0 else above / calculable
    coverage = calculable / eligible
    assert breadth is None or 0 <= breadth <= 1
    assert 0 <= coverage <= 1
```

- [ ] **Step 3: Implement `run_offline_validation`**

It must run configuration validation, fixture schema validation, universe eligibility, breadth invariants, prior-only percentile, causal stability, state evidence count, JSON schema, and golden hash checks. Return a structured list of check names, pass/fail, and messages; exit nonzero if any check fails.

```python
@dataclass(frozen=True)
class ValidationCheck:
    name: str
    passed: bool
    message: str


def run_offline_validation() -> list[ValidationCheck]:
    checks = [
        check_default_config(), check_fixture_schemas(), check_universe_eligibility(),
        check_breadth_invariants(), check_prior_only_percentile(), check_causal_stability(),
        check_state_evidence(), check_daily_json_schema(), check_golden_hashes(),
    ]
    if not all(check.passed for check in checks):
        failed = ", ".join(check.name for check in checks if not check.passed)
        raise ValidationError(f"offline validation failed: {failed}")
    return checks
```

- [ ] **Step 4: Run the complete offline gate**

Run:

```bash
python market-moving-average-width-scanning/scripts/validate.py --offline
python -m pytest market-moving-average-width-scanning/tests -m 'not online' --cov=market_breadth --cov-branch --cov-report=term-missing
```

Expected: `offline validation: PASS`, all tests pass, and calculation/state/storage modules each have at least 90% branch coverage.

- [ ] **Step 5: Commit**

Run:

```bash
git add market-moving-average-width-scanning/src/market_breadth/validation.py market-moving-average-width-scanning/tests/{fixtures,unit/test_invariants.py,integration/test_causality.py,integration/test_golden_output.py,golden}
git commit -m "test: add offline validation gate"
```

Expected: the commit contains only deterministic, distributable fixtures and validation code.

### Task 16: Add online validation and 20-date manual sampling workflow

**Files:**
- Create: `market-moving-average-width-scanning/tests/integration/test_panda_online.py`
- Create: `market-moving-average-width-scanning/references/manual_validation.md`
- Create: `market-moving-average-width-scanning/tests/fixtures/manual_sample_template.csv`
- Modify: `market-moving-average-width-scanning/src/market_breadth/validation.py`

- [ ] **Step 1: Add explicitly marked online smoke tests**

Mark tests with `@pytest.mark.online`. They must authenticate from environment, resolve all five benchmark names exactly once, fetch one recent trade calendar range, fetch one all-A trade list, fetch a small stock daily sample, fetch historical weights for four indices, and fetch daily data for five indices.

```python
@pytest.mark.online
def test_panda_endpoints_and_benchmark_resolution() -> None:
    gateway = PandaDataGateway.from_environment()
    calendar = gateway.trade_calendar("20260801", "20260811")
    resolved = resolve_benchmark_symbols(gateway.index_detail(), settings().benchmark_names)
    assert set(resolved) == {"all_a", "hs300", "zz500", "chinext", "star50"}
    assert not calendar.empty
    assert not gateway.trade_list("20260811").empty
    assert not gateway.stock_daily(["000001.SZ"], "20260801", "20260811").empty
    for universe in ("hs300", "zz500", "chinext", "star50"):
        assert not gateway.index_weights(resolved[universe], "20260701", "20260811").empty
    assert not gateway.index_daily(list(resolved.values()), "20260801", "20260811").empty
```

- [ ] **Step 2: Add online validation assertions**

Assert normalized schemas, nonempty frames, dates not later than the requested end date, unique primary keys, active benchmark status, and no credential values in captured logs. A missing credential is a clear failure for `validate.py --online`, but online pytest tests may skip unless `RUN_PANDA_ONLINE=1`.

`validate.py --online` also creates or updates `market-moving-average-width-scanning-production/validation/ANALYSIS_REPORT.md` with the command, package versions, resolved symbols, checked date range, endpoint/schema results, and secret-redaction result. It must never include environment variable values.

- [ ] **Step 3: Define the 20-date sample template and checker**

Use columns:

```text
date,universe,ma_window,expected_eligible_count,expected_calculable_count,
expected_above_ma_count,actual_eligible_count,actual_calculable_count,
actual_above_ma_count,matched,reviewer_note
```

`validate_manual_sample(path)` requires at least 20 distinct dates and calculates exact-row agreement. Fail below 95%; on success, update the manual-agreement section of `market-moving-average-width-scanning-production/validation/ANALYSIS_REPORT.md` through the acceptance-report writer.

```python
def validate_manual_sample(path: Path) -> float:
    frame = pd.read_csv(path)
    if frame["date"].nunique() < 20:
        raise ValidationError("manual sample requires at least 20 distinct dates")
    expected = frame[["expected_eligible_count", "expected_calculable_count",
                      "expected_above_ma_count"]].to_numpy()
    actual = frame[["actual_eligible_count", "actual_calculable_count",
                    "actual_above_ma_count"]].to_numpy()
    frame["matched"] = (expected == actual).all(axis=1)
    agreement = float(frame["matched"].mean())
    frame.to_csv(path, index=False)
    if agreement < 0.95:
        raise ValidationError(f"manual agreement {agreement:.2%} is below 95%")
    return agreement
```

- [ ] **Step 4: Run online validation in the authorized environment**

Run:

```bash
python market-moving-average-width-scanning/scripts/validate.py --online
RUN_PANDA_ONLINE=1 python -m pytest market-moving-average-width-scanning/tests/integration/test_panda_online.py -v
```

Expected: five benchmarks resolved, every endpoint returns the required stable schema, and no secrets appear in output. Supply credentials through the process environment or secret manager; never paste real values into repository files or shell scripts.

- [ ] **Step 5: Commit the workflow, not generated licensed data**

Run:

```bash
git add market-moving-average-width-scanning/tests/integration/test_panda_online.py market-moving-average-width-scanning/tests/fixtures/manual_sample_template.csv market-moving-average-width-scanning/references/manual_validation.md market-moving-average-width-scanning/src/market_breadth/validation.py
git commit -m "test: add PandaData online validation workflow"
```

Expected: no real API response is staged.

### Task 17: Write root, runtime, inner-skill, and production documentation

**Files:**
- Create: `SKILL.md`
- Create: `README.md`
- Create: `README.en.md`
- Create: `AGENTS.md`
- Create: `CLAUDE.md`
- Create: `HERMES.md`
- Create: `OPENCLAW.md`
- Create: `skill.json`
- Create: `LICENSE`
- Create: `market-moving-average-width-scanning/SKILL.md`
- Create: `market-moving-average-width-scanning-production/SKILL.md`
- Test: `market-moving-average-width-scanning/tests/unit/test_repository_contract.py`

- [ ] **Step 1: Write failing repository contract tests**

```python
def test_required_root_files_exist(repo_root: Path) -> None:
    required = {"SKILL.md", "README.md", "README.en.md", "AGENTS.md", "CLAUDE.md",
                "HERMES.md", "OPENCLAW.md", "skill.json", "LICENSE"}
    assert required <= {p.name for p in repo_root.iterdir()}


def test_skill_metadata_declares_community_identity(skill_frontmatter) -> None:
    assert skill_frontmatter["name"] == "skill-market-moving-average-width-scanning"
    assert skill_frontmatter["license"] == "GPL-3.0-only"
    assert skill_frontmatter["metadata"]["organization"] == "QuantSkills"
    assert skill_frontmatter["metadata"]["project_type"] == "skill"
```

- [ ] **Step 2: Verify failure**

Run: `python -m pytest market-moving-average-width-scanning/tests/unit/test_repository_contract.py -v`

Expected: FAIL listing missing files.

- [ ] **Step 3: Write root and runtime declarations**

Root `SKILL.md` must include maintainer `WesleyWu2020`, repository metadata, data sources, all five universes and indices, configuration, outputs, limitations, Community Project status, license, and non-investment-advice language.

Each runtime file must contain only: runtime title, repository skill name, instruction to read root then inner `SKILL.md`, instruction to read production `SKILL.md` for precomputed results, and prohibitions on credentials, recomputation during result lookup, return promises, and official endorsement.

`skill.json` must declare both Chinese and English, all four runtime entries, `GPL-3.0-only`, repository `skill-market-moving-average-width-scanning`, and a research-only disclaimer.

- [ ] **Step 4: Write user and production documentation**

README files document installation, the four CLI commands, environment variables, Parquet/JSON/Markdown outputs, validation gates, known data limitations, default three-year range, and non-goals.

The inner `SKILL.md` documents every formula, primary key, state label, evidence schema, failure behavior, and success checklist. Production `SKILL.md` instructs agents to read only validated `latest`/history artifacts, verify manifest hashes and dates, fall back to the last valid batch if freshness fails, never recompute during lookup, and state the data date in every answer.

Copy the standard GPL-3.0-only license text exactly from the local reference repository `../skill-munger-mental-model/LICENSE`; do not modify copyright terms.

- [ ] **Step 5: Test and commit**

Run:

```bash
python -m pytest market-moving-average-width-scanning/tests/unit/test_repository_contract.py -v
git add SKILL.md README.md README.en.md AGENTS.md CLAUDE.md HERMES.md OPENCLAW.md skill.json LICENSE market-moving-average-width-scanning/SKILL.md market-moving-average-width-scanning-production/SKILL.md market-moving-average-width-scanning/tests/unit/test_repository_contract.py
git commit -m "docs: add community skill and runtime documentation"
```

Expected: repository file, metadata, frontmatter, disclaimer, and local Markdown-link checks PASS.

### Task 18: Run the final acceptance gate and produce a production validation report

**Files:**
- Create when authorized: `market-moving-average-width-scanning-production/validation/ANALYSIS_REPORT.md`
- Create when authorized: `market-moving-average-width-scanning-production/validation/sampled_checks.csv`
- Generate locally: `market-moving-average-width-scanning-production/latest/*`
- Generate locally: `market-moving-average-width-scanning-production/history/*`
- Generate locally: `market-moving-average-width-scanning-production/MANIFEST.json`

- [ ] **Step 1: Run static and offline verification from a clean checkout**

Run:

```bash
python -m pip install -e '.[dev]'
python -m pytest market-moving-average-width-scanning/tests -m 'not online' -v
python market-moving-average-width-scanning/scripts/validate.py --offline
```

Expected: all offline tests and validation checks PASS.

- [ ] **Step 2: Run the real three-year backfill**

With credentials supplied securely, run:

```bash
python market-moving-average-width-scanning/scripts/scan.py backfill --output-dir market-moving-average-width-scanning-production
```

Expected: five universes, five resolved benchmark symbols, MA5/20/60/120 breadth, derived indicators, states, index comparisons, pairwise spreads, quality outputs, and a validated manifest. No output date may be later than the last completed trading day.

- [ ] **Step 3: Prove daily/backfill consistency**

Run:

```bash
python market-moving-average-width-scanning/scripts/validate.py --consistency market-moving-average-width-scanning-production --daily-output market-moving-average-width-scanning-production/.validation/daily-consistency --latest-days 20
```

The validator selects the latest 20 completed trading days, invokes the daily pipeline for each date, canonicalizes all six tables, and compares stable hashes. Expected: `consistency validation: PASS`, with zero differing rows.

- [ ] **Step 4: Complete manual sampling and analysis report**

Randomly select at least 20 distinct trading dates with a fixed recorded seed. Independently verify membership and MA counts, populate `sampled_checks.csv`, and require at least 95% exact agreement. `ANALYSIS_REPORT.md` records commands, environment/package versions without secrets, resolved index symbols, date range, coverage distribution, state frequencies, conflict rate, confirmation durations, manual agreement, known limitations, and the final pass/fail decision.

Prepare and validate the deterministic sample with:

```bash
python market-moving-average-width-scanning/scripts/validate.py --prepare-manual-sample market-moving-average-width-scanning-production/validation/sampled_checks.csv --sample-size 20 --seed 20260812
python market-moving-average-width-scanning/scripts/validate.py --manual-sample market-moving-average-width-scanning-production/validation/sampled_checks.csv
```

Between the two commands, the reviewer independently fills the `expected_*` columns and `reviewer_note`; generated `actual_*` columns must not be manually edited. Expected after review: `manual agreement: PASS (>=95%)`.

Use the three-year output to compute a calibration table for each state and universe: observation count, share of valid dates, median duration, 5th/50th/95th percentile breadth, conflict share, and transition counts. Review the 10%/90% seed thresholds against that table. If thresholds change, increment `rule_version`, update `defaults.yml` and `market_state_rules.md`, rerun Tasks 10–18, and preserve the previous version's output; never overwrite historical classifications under the old rule version.

- [ ] **Step 5: Validate production publication and repository cleanliness**

Run:

```bash
python market-moving-average-width-scanning/scripts/validate.py --online
git status --short
git check-ignore market-moving-average-width-scanning-production/history/breadth.parquet
```

Expected: online validation PASS; generated licensed history is ignored; only the intentionally publishable validation report and approved sample evidence appear for review.

- [ ] **Step 6: Commit the final publishable evidence**

After confirming that sampled evidence is licensed and contains no sensitive/raw data:

```bash
git add market-moving-average-width-scanning-production/validation/ANALYSIS_REPORT.md market-moving-average-width-scanning-production/validation/sampled_checks.csv
git commit -m "test: document market breadth acceptance results"
```

Expected: final commit contains validation evidence only, not full production datasets or credentials.

## Spec traceability

| Approved design requirement | Implemented and verified by |
|---|---|
| Five point-in-time universes and five named benchmarks | Tasks 4–5, 12, 16 |
| MA5/20/60/120 counts, breadth, and coverage | Task 6 |
| ST, suspension, delisting, listing-age, and history filters | Tasks 3, 5–6 |
| No current constituent backfill or survivorship bias | Tasks 5 and 15 |
| Unified unadjusted-close price mode | Tasks 2, 6, 13 |
| Prior-only percentiles and no future leakage | Tasks 7–8 and 15 |
| Changes and multi-period arrangement | Task 7 |
| Divergence and peak decay | Task 8 |
| Five market states with three-item evidence | Task 10 |
| Cross-index ranks, pairwise differences, and structure labels | Task 9 |
| At least 20 manually checked dates and 95% agreement | Tasks 16 and 18 |
| Coverage quality gates and Unknown behavior | Tasks 10–11 and 15 |
| Backfill/daily equivalence | Tasks 12, 15, and 18 |
| Safe production publication and complete manifest | Tasks 11 and 13 |
| Community identity, license, limitations, and non-advice boundary | Task 17 |
| Historical calibration and versioned threshold changes | Tasks 10 and 18 |

## Final definition of done

- [ ] All 20 acceptance requirements in the approved design map to Tasks 5–18.
- [ ] Offline validation passes without network access.
- [ ] Online validation passes with authorized PandaData credentials.
- [ ] Three-year backfill and repeated daily runs match on overlapping dates.
- [ ] Five benchmark indices are resolved by exact PandaData names and frozen in the manifest.
- [ ] Every non-Unknown state has at least three evidence items.
- [ ] Coverage below 90% produces `Unknown`; 90–95% produces a warning.
- [ ] At least 20 dates are manually checked with at least 95% agreement.
- [ ] Failed publication preserves the previous valid production output.
- [ ] Root and inner Skill documentation satisfies Community Rules and contains no official-endorsement or return claims.
- [ ] Git history contains no credentials, raw licensed responses, or full generated production history.
