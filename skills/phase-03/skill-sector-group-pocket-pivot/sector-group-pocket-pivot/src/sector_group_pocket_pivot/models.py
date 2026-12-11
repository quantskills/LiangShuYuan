from dataclasses import dataclass, field
from enum import Enum


class SignalType(str, Enum):
    BREAKOUT = "BREAKOUT"
    MA_RECLAIM = "MA_RECLAIM"
    IN_BASE = "IN_BASE"
    TREND_CONTINUATION = "TREND_CONTINUATION"


class FailureReason(str, Enum):
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    INELIGIBLE_SECURITY = "INELIGIBLE_SECURITY"
    CORPORATE_ACTION_MISMATCH = "CORPORATE_ACTION_MISMATCH"
    ONE_PRICE_LIMIT = "ONE_PRICE_LIMIT"
    NO_VALID_BASE = "NO_VALID_BASE"
    INSUFFICIENT_DOWN_DAYS = "INSUFFICIENT_DOWN_DAYS"
    WEAK_PRICE_ACTION = "WEAK_PRICE_ACTION"
    VOLUME_NOT_EXCEED_DOWN_DAY = "VOLUME_NOT_EXCEED_DOWN_DAY"
    LOW_VOLUME_RATIO = "LOW_VOLUME_RATIO"
    LOW_CLOSE_LOCATION = "LOW_CLOSE_LOCATION"
    OVER_EXTENDED = "OVER_EXTENDED"
    LOW_LIQUIDITY = "LOW_LIQUIDITY"


class SectorState(str, Enum):
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    DAILY_GROUP_RESONANCE = "DAILY_GROUP_RESONANCE"
    THREE_DAY_DIFFUSION = "THREE_DAY_DIFFUSION"
    NO_SIGNAL = "NO_SIGNAL"
    LEADER_ISOLATED = "LEADER_ISOLATED"
    ISOLATED_PIVOT = "ISOLATED_PIVOT"
    GROUP_EMERGENCE = "GROUP_EMERGENCE"


@dataclass(frozen=True)
class BaseResult:
    window: int | None
    base_high: float
    base_low: float
    base_range: float
    contraction_conditions: int
    normalized_slope: float
    valid: bool = False
    end_date: object | None = None
    diagnostics: dict[str, object] = field(default_factory=dict)
    validity_reasons: tuple[str, ...] = ()

    @property
    def length(self) -> int | None:
        return self.window


@dataclass(frozen=True)
class PivotContext:
    """Immutable inputs for one stock's signal-day pivot decision.

    The dataframe itself is intentionally not copied: callers may keep the
    canonical panel as their source of truth, while this frozen envelope
    prevents the decision's selected row/base/rules from being reassigned.
    """

    panel: object
    analysis_index: object
    base: BaseResult | None
    rules: object
    symbol: str = ""
    eligible: bool = True
    data_sufficient: bool = True
    corporate_action_valid: bool = True
    failure_priority: tuple[FailureReason, ...] | None = None

    @property
    def analysis_row(self) -> object:
        panel = self.panel
        if self.analysis_index in panel.index:
            return panel.loc[self.analysis_index]
        return panel.iloc[int(self.analysis_index)]

    @property
    def historical_rows(self) -> object:
        panel = self.panel
        position = panel.index.get_loc(self.analysis_index)
        return panel.iloc[: int(position)]

    @property
    def selected_base(self) -> BaseResult | None:
        return self.base

    @property
    def historical_indicator_rows(self) -> object:
        return self.historical_rows


@dataclass(frozen=True)
class QualityComponents:
    volume_strength: float
    close_quality: float
    base_contraction: float
    position_quality: float
    liquidity_quality: float
    total: float
    grade: str

    @property
    def display_total(self) -> float:
        return round(self.total, 2)


@dataclass(frozen=True)
class PivotResult:
    symbol: str
    analysis_date: str
    signal_type: SignalType | None = None
    primary_failure_reason: FailureReason | None = None
    all_failure_reasons: tuple[FailureReason, ...] = ()
    quality: QualityComponents | None = None
    base: BaseResult | None = None
    eligible: bool = False
    is_strict: bool = False
    volume_to_max_down_volume: float = float("nan")
    max_down_volume: float = float("nan")


@dataclass(frozen=True)
class SectorResult:
    industry_code: str
    industry_name: str
    analysis_date: str
    state: SectorState
    eligible_members: int
    signals: int
    coverage: float
    sector_rate: float
    market_rate: float
    fisher_pvalue: float | None = None
    median_quality: float | None = None
    strength_score: float | None = None
    rate_multiple: float | None = None
    rate_multiple_infinite: bool = False
    group_zscore: float | None = None
    three_day_sector_unique: int = 0
    three_day_outside_unique: int = 0
    three_day_coverage: float | None = None
    new_1: int = 0
    new_2: int = 0
    new_3: int = 0
    liquidity_leader_proxy: bool = False

    @property
    def sector_code(self) -> str:
        return self.industry_code

    @property
    def pocket_pivot_count(self) -> int:
        return self.signals
