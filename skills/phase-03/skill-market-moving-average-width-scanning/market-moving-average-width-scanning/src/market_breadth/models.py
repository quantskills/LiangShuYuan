from dataclasses import dataclass
from enum import Enum


class _ImmutableDict(dict[str, str]):
    def __init__(self, values: dict[str, str]) -> None:
        dict.__init__(self, values)

    def _immutable(self, *args: object, **kwargs: object) -> None:
        raise TypeError("benchmark_names is immutable")

    __delitem__ = __setitem__ = clear = pop = popitem = setdefault = update = _immutable

    def __ior__(self, other: object) -> "_ImmutableDict":
        self._immutable(other)
        return self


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
    source_revision: str = "source-v1"
    benchmark_symbols: dict[str, str] | None = None
