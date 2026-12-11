from pathlib import Path

import pytest

from market_breadth.config import load_settings
from market_breadth.errors import ConfigurationError


CONFIG = Path("market-moving-average-width-scanning/config/defaults.yml")


def test_default_settings_are_versioned() -> None:
    settings = load_settings(CONFIG)
    assert settings.rule_version == "breadth-rules-v1"
    assert settings.price_mode == "qfq"
    assert settings.ma_windows == (5, 20, 60, 120)
    assert settings.percentile_window == 250
    assert settings.benchmark_names["all_a"] == "中证全指"


def test_benchmark_names_are_immutable() -> None:
    settings = load_settings(CONFIG)
    with pytest.raises(TypeError):
        settings.benchmark_names["all_a"] = "changed"


def test_coverage_threshold_order_is_enforced(tmp_path: Path) -> None:
    path = tmp_path / "bad.yml"
    path.write_text(
        "coverage:\n  block_below: 0.96\n  warn_below: 0.95\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="block_below"):
        load_settings(path)


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("ma_windows", "ma_windows: []"),
        ("change_windows", "change_windows: []"),
    ],
)
def test_window_lists_must_not_be_empty(
    tmp_path: Path, field: str, replacement: str
) -> None:
    path = tmp_path / f"empty-{field}.yml"
    contents = CONFIG.read_text(encoding="utf-8")
    original = next(line for line in contents.splitlines() if line.startswith(f"{field}:"))
    path.write_text(contents.replace(original, replacement), encoding="utf-8")
    with pytest.raises(ValueError, match=field):
        load_settings(path)


def test_invalid_utf8_is_a_configuration_error(tmp_path: Path) -> None:
    path = tmp_path / "invalid-utf8.yml"
    path.write_bytes(b"\xff\xfe")
    with pytest.raises(ConfigurationError, match="could not load configuration"):
        load_settings(path)


def test_benchmark_names_must_match_all_universes(tmp_path: Path) -> None:
    path = tmp_path / "missing-benchmark.yml"
    contents = CONFIG.read_text(encoding="utf-8")
    path.write_text(contents.replace("  all_a: 中证全指\n", ""), encoding="utf-8")
    with pytest.raises(ValueError, match="benchmark_names"):
        load_settings(path)
