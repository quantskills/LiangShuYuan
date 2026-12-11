from __future__ import annotations

import hashlib
from pathlib import Path


ROOT = Path(__file__).parents[2]


def test_golden_output_matches_distributed_hash() -> None:
    golden = ROOT / "tests" / "golden" / "market_state.json"
    expected = (ROOT / "tests" / "golden" / "market_state.json.sha256").read_text().strip()
    actual = hashlib.sha256(golden.read_bytes()).hexdigest()
    assert actual == expected
