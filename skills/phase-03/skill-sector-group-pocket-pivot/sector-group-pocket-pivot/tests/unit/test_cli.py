from __future__ import annotations

import json
from pathlib import Path

import pytest
from sector_group_pocket_pivot.cli import _range_calendar_dates, main


def test_cli_rejects_incomplete_date_range(capsys) -> None:
    with pytest.raises(SystemExit) as error:
        main(["scan", "--start-date", "20260801"])
    assert error.value.code == 2
    assert "--end-date" in capsys.readouterr().err


@pytest.mark.parametrize("command", ["scan", "event-study"])
def test_cli_rejects_inverted_date_range_with_argparse_error(
    command: str, tmp_path: Path, capsys
) -> None:
    arguments = [
        command,
        "--start-date",
        "20260812",
        "--end-date",
        "20260801",
    ]
    arguments.extend(["--offline-fixture", str(tmp_path)])

    with pytest.raises(SystemExit) as error:
        main(arguments)

    assert error.value.code == 2
    assert "--start-date must not be later than --end-date" in capsys.readouterr().err


def test_cli_rejects_single_csv_as_offline_fixture(tmp_path: Path, capsys) -> None:
    fixture = tmp_path / "raw_bars.csv"
    fixture.write_text("date,symbol\n20260812,000001.SZ\n", encoding="utf-8")
    code = main(["scan", "--date", "20260812", "--offline-fixture", str(fixture)])
    assert code == 2
    assert "directory" in capsys.readouterr().err


def test_cli_validate_requires_explicit_mode(capsys) -> None:
    code = main(["validate"])
    assert code == 2
    assert "--offline" in capsys.readouterr().err


def test_event_study_rejects_offline_and_online_together(capsys, tmp_path: Path) -> None:
    import pytest

    with pytest.raises(SystemExit) as error:
        main(
            [
                "event-study",
                "--date",
                "20260812",
                "--offline",
                "--online",
                "--offline-fixture",
                str(tmp_path),
            ]
        )
    assert error.value.code == 2
    assert "not allowed with argument" in capsys.readouterr().err


def test_range_calendar_uses_fixture_is_trade_flag() -> None:
    import pandas as pd

    calendar = pd.DataFrame(
        {"nature_date": ["20260807", "20260808", "20260810"], "is_trade": [1, 0, 1]}
    )
    assert _range_calendar_dates(calendar, "20260807", "20260810") == ["20260807", "20260810"]


def test_event_study_honors_payload_event_date_and_requested_range(capsys, tmp_path: Path) -> None:
    payload = {
        "event_date": "2026-01-01",
        "event_members": ["A"],
        "prices": {
            "A": {"2026-01-01": 100, "2026-01-02": 101, "2026-01-06": 106, "2026-01-07": 200}
        },
    }
    tmp_path.joinpath("event_study.json").write_text(json.dumps(payload), encoding="utf-8")
    code = main(
        [
            "event-study",
            "--start-date",
            "20260101",
            "--end-date",
            "20260106",
            "--offline",
            "--offline-fixture",
            str(tmp_path),
        ]
    )
    assert code == 0
    result = json.loads(capsys.readouterr().out)
    assert result["event_date"] == "2026-01-01"
    assert result["industry_return"]["5"] is None
