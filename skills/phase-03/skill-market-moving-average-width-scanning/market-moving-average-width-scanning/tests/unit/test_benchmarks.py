from pathlib import Path

import pandas as pd
import pytest

from market_breadth.config import load_settings
from market_breadth.data_adapter.benchmarks import resolve_benchmark_symbols
from market_breadth.errors import DataContractError


ROOT = Path("market-moving-average-width-scanning")


@pytest.fixture
def index_detail() -> pd.DataFrame:
    return pd.read_csv(ROOT / "tests/fixtures/index_detail.csv")


@pytest.fixture
def settings():
    return load_settings(ROOT / "config/defaults.yml")


def test_resolves_every_configured_benchmark(index_detail, settings) -> None:
    got = resolve_benchmark_symbols(index_detail, settings.benchmark_names)
    assert got == {
        "all_a": "IDX.ALL",
        "hs300": "IDX.300",
        "zz500": "IDX.500",
        "chinext": "IDX.CYB",
        "star50": "IDX.KC50",
    }


def test_inactive_only_symbol_is_not_resolved() -> None:
    detail = pd.DataFrame(
        [{"symbol": "IDX.300", "name": "沪深300", "status": 0}]
    )

    with pytest.raises(DataContractError, match="resolved to 0 active symbols"):
        resolve_benchmark_symbols(detail, {"hs300": "沪深300"})


def test_duplicate_active_rows_resolve_once() -> None:
    detail = pd.DataFrame(
        [
            {"symbol": "IDX.300", "name": "沪深300", "status": 1},
            {"symbol": "IDX.300", "name": "沪深300", "status": 1},
        ]
    )

    assert resolve_benchmark_symbols(detail, {"hs300": "沪深300"}) == {
        "hs300": "IDX.300"
    }


def test_multiple_distinct_active_symbols_are_rejected() -> None:
    detail = pd.DataFrame(
        [
            {"symbol": "IDX.A", "name": "沪深300", "status": 1},
            {"symbol": "IDX.B", "name": "沪深300", "status": 1},
        ]
    )

    with pytest.raises(DataContractError, match="resolved to 2 active symbols"):
        resolve_benchmark_symbols(detail, {"hs300": "沪深300"})


@pytest.mark.parametrize("detail", [None, {"symbol": "IDX.300"}])
def test_malformed_schema_raises_data_contract_error(detail) -> None:
    with pytest.raises(DataContractError):
        resolve_benchmark_symbols(detail, {"hs300": "沪深300"})


@pytest.mark.parametrize("missing", ["symbol", "name", "status"])
def test_missing_required_column_raises_data_contract_error(missing) -> None:
    detail = pd.DataFrame(
        [{
            column: value
            for column, value in {
                "symbol": "IDX.300",
                "name": "沪深300",
                "status": 1,
            }.items()
            if column != missing
        }]
    )

    with pytest.raises(DataContractError, match="required columns"):
        resolve_benchmark_symbols(detail, {"hs300": "沪深300"})
