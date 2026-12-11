from pathlib import Path

import pytest
from sector_group_pocket_pivot.config import load_config
from sector_group_pocket_pivot.errors import ConfigurationError

DEFAULTS = Path("sector-group-pocket-pivot/config/defaults.yml")


def config_with_replacement(tmp_path: Path, old: str, new: str) -> Path:
    path = tmp_path / "config.yml"
    source = DEFAULTS.read_text(encoding="utf-8")
    assert source.count(old) >= 1, f"replacement target not found: {old!r}"
    updated = source.replace(old, new, 1)
    assert updated != source and new in updated, f"replacement was not applied: {new!r}"
    path.write_text(updated, encoding="utf-8")
    return path


def test_defaults_encode_active_contract() -> None:
    config = load_config(DEFAULTS)
    assert config.rule_version == "v1.1.0-relaxed"
    assert config.data_version == "panda-data-v1"
    assert config.base.windows == (40, 30, 20, 15)
    assert config.base.min_contraction_conditions == 1
    assert config.pivot.min_close_location == 0.50
    assert config.group.min_fisher_pvalue == 0.05
    assert config.score.quality_weights == (0.30, 0.25, 0.20, 0.15, 0.10)
    assert config.score.prior_volume_nodes == ((1.2, 50.0), (1.5, 75.0), (2.0, 100.0))


def test_invalid_weights_are_rejected(tmp_path: Path) -> None:
    path = config_with_replacement(
        tmp_path,
        "quality_weights: [0.30, 0.25, 0.20, 0.15, 0.10]",
        "quality_weights: [0.30, bad, 0.20, 0.15, 0.10]",
    )
    with pytest.raises(ConfigurationError):
        load_config(path)


@pytest.mark.parametrize("bad_weights", ["{volume: 1.0}", "not-a-list"])
def test_malformed_nested_weights_raise_configuration_error(
    tmp_path: Path, bad_weights: str
) -> None:
    path = config_with_replacement(
        tmp_path,
        "quality_weights: [0.30, 0.25, 0.20, 0.15, 0.10]",
        f"quality_weights: {bad_weights}",
    )
    with pytest.raises(ConfigurationError):
        load_config(path)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("windows: [40, 30, 20, 15]", "windows: [40, 30, 20, 0]"),
        ("windows: [40, 30, 20, 15]", "windows: [40, 30, 20, true]"),
        ("min_coverage: 0.90", "min_coverage: 1.1"),
        ("max_range: 0.28", "max_range: 1.1"),
        ("max_six_day_return: 0.18", "max_six_day_return: -0.1"),
        ("max_three_day_return: 0.22", "max_three_day_return: 1.1"),
        ("min_close_location: 0.50", "min_close_location: -0.1"),
        ("min_return: 0.015", "min_return: 1.1"),
        ("min_ma10_extension: 0.00", "min_ma10_extension: -0.1"),
        ("max_ma10_extension: 0.12", "max_ma10_extension: 1.1"),
        ("max_ma20_extension: 0.18", "max_ma20_extension: 1.1"),
        ("max_prior_base_extension: 0.07", "max_prior_base_extension: 1.1"),
        ("min_signal_rate: 0.10", "min_signal_rate: -0.1"),
        ("min_three_day_coverage: 0.20", "min_three_day_coverage: 1.1"),
    ],
)
def test_invalid_rule_values_are_rejected(tmp_path: Path, old: str, new: str) -> None:
    path = config_with_replacement(tmp_path, old, new)
    with pytest.raises(ConfigurationError):
        load_config(path)


@pytest.mark.parametrize(
    "replacement",
    [
        "windows: [40, 40, 20, 15]",
        "windows: [40, 30, 30, 15]",
        "windows: [40, 30, 20, 20]",
        "windows: [40, 30, 20, -1]",
    ],
)
def test_windows_must_be_positive_and_strictly_decreasing(tmp_path: Path, replacement: str) -> None:
    path = config_with_replacement(tmp_path, "windows: [40, 30, 20, 15]", replacement)
    with pytest.raises(ConfigurationError):
        load_config(path)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("min_contraction_conditions: 1", "min_contraction_conditions: 1.5"),
        ("min_members: 8", "min_members: true"),
        ("min_signals: 3", "min_signals: 3.0"),
        ("min_three_day_members: 4", "min_three_day_members: 4.0"),
        ("min_three_day_quality_members: 2", "min_three_day_quality_members: false"),
        ("display_decimals: 2", "display_decimals: 2.0"),
    ],
)
def test_integer_fields_reject_coercible_non_integers(tmp_path: Path, old: str, new: str) -> None:
    with pytest.raises(ConfigurationError):
        load_config(config_with_replacement(tmp_path, old, new))


@pytest.mark.parametrize(
    ("old", "new"),
    [
        (
            "volume_nodes: [[1.0, 50], [1.2, 70], [1.5, 90], [2.0, 100]]",
            "volume_nodes: [[1.0, 50], [1.0, 70], [1.5, 90], [2.0, 100]]",
        ),
        (
            "close_location_nodes: [[0.60, 50], [0.75, 75], [0.90, 100]]",
            "close_location_nodes: [[0.60, 50], [0.75, 101], [0.90, 100]]",
        ),
        (
            "body_gain_nodes: [[0.0, 20], [0.02, 60], [0.05, 100]]",
            "body_gain_nodes: [[0.0, 20, 1], [0.02, 60], [0.05, 100]]",
        ),
    ],
)
def test_score_nodes_must_match_declared_contract(tmp_path: Path, old: str, new: str) -> None:
    with pytest.raises(ConfigurationError):
        load_config(config_with_replacement(tmp_path, old, new))


def test_loaded_configuration_is_immutable() -> None:
    config = load_config(DEFAULTS)
    with pytest.raises(AttributeError):
        config.rule_version = "v2.0.0"  # type: ignore[misc]
