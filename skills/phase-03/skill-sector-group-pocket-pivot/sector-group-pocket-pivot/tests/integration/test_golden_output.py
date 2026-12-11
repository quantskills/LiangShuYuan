from __future__ import annotations

from pathlib import Path

import pytest
from sector_group_pocket_pivot import validation
from sector_group_pocket_pivot.validation import validate_offline


def test_offline_validation_passes_all_named_checks() -> None:
    result = validate_offline()

    assert result.passed is True
    assert result.checks == {
        "config": True,
        "fixture_pipeline": True,
        "schema": True,
        "causality": True,
        "golden_hashes": True,
    }


def test_identical_runs_are_byte_identical() -> None:
    first = validate_offline()
    second = validate_offline()

    assert first.artifacts == second.artifacts


@pytest.mark.parametrize("failure", ["config", "fixture"])
def test_offline_validation_reports_broken_config_or_fixture(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: str
) -> None:
    if failure == "config":
        broken_config = tmp_path / "broken.yml"
        broken_config.write_text("base: [broken", encoding="utf-8")
        monkeypatch.setattr(validation, "_CONFIG", broken_config)
    else:

        def broken_bars() -> tuple[object, object]:
            raise ValueError("broken fixture")

        monkeypatch.setattr(validation, "_bars", broken_bars)

    result = validate_offline()

    assert result.passed is False
    assert set(result.checks) == {
        "config",
        "fixture_pipeline",
        "schema",
        "causality",
        "golden_hashes",
    }
    assert all(isinstance(passed, bool) for passed in result.checks.values())
    assert result.checks["config"] is (failure != "config")
    assert result.checks["fixture_pipeline"] is False
