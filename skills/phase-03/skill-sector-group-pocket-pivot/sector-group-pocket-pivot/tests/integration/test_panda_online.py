from __future__ import annotations

import os

import pytest
from sector_group_pocket_pivot.data_gateway import PandaDataGateway

pytestmark = pytest.mark.online


@pytest.mark.skipif(
    os.environ.get("RUN_PANDA_ONLINE") != "1"
    or not os.environ.get("PANDA_DATA_USERNAME")
    or not os.environ.get("PANDA_DATA_PASSWORD"),
    reason="set RUN_PANDA_ONLINE=1 and PandaData credentials to run",
)
def test_panda_trade_calendar_online() -> None:
    pytest.importorskip("panda_data")
    result = PandaDataGateway.from_environment().trade_calendar("20260101", "20260105")
    assert result is not None
