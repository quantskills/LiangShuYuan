"""Fixed event-date cohort event-study metrics."""

from collections.abc import Mapping
from dataclasses import dataclass
from math import isfinite

import pandas as pd


@dataclass(frozen=True)
class EventStudyContext:
    event_date: object
    event_members: tuple[str, ...]
    prices: pd.DataFrame | Mapping[str, Mapping[object, float]]
    all_a_prices: pd.DataFrame | Mapping[str, Mapping[object, float]] | None = None


@dataclass(frozen=True)
class EventStudyResult:
    event_date: str
    event_members: tuple[str, ...]
    horizons: tuple[int, ...]
    industry_return: dict[int, float | None]
    all_a_return: dict[int, float | None]
    excess_return: dict[int, float | None]
    win_rate: dict[int, float | None]
    maximum_adverse_excursion: dict[int, float | None]
    sample_size: dict[int, int]
    coverage: dict[int, float]

    @property
    def industry_returns(self) -> dict[int, float | None]:
        return self.industry_return

    @property
    def all_a_returns(self) -> dict[int, float | None]:
        return self.all_a_return


def _price_series(
    prices: pd.DataFrame | Mapping[str, Mapping[object, float]],
) -> dict[str, pd.Series]:
    if isinstance(prices, pd.DataFrame):
        required = {"date", "symbol", "adjusted_close"}
        if not required.issubset(prices.columns):
            raise ValueError("prices must contain date, symbol, adjusted_close")
        frame = prices.loc[:, ["date", "symbol", "adjusted_close"]].copy()
        frame["date"] = pd.to_datetime(frame["date"]).dt.normalize()
        frame["adjusted_close"] = pd.to_numeric(frame["adjusted_close"], errors="coerce")
        frame = frame.dropna(subset=["date", "symbol", "adjusted_close"])
        if frame.duplicated(["symbol", "date"]).any():
            raise ValueError("prices contains duplicate symbol/date rows")
        return {
            str(symbol): group.set_index("date")["adjusted_close"].sort_index()
            for symbol, group in frame.groupby("symbol", sort=False)
        }
    return {
        str(symbol): pd.Series(
            {pd.Timestamp(str(date)).normalize(): float(value) for date, value in series.items()}
        ).sort_index()
        for symbol, series in prices.items()
    }


def _metric(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def evaluate_event(
    context: EventStudyContext, horizons: tuple[int, ...] = (1, 5, 10, 20)
) -> EventStudyResult:
    """Evaluate fixed event-date members at observed endpoints only."""
    if not horizons or any(type(horizon) is not int or horizon <= 0 for horizon in horizons):
        raise ValueError("horizons must contain positive integers")
    normalized_horizons = tuple(dict.fromkeys(horizons))
    event_date = pd.Timestamp(str(context.event_date)).normalize()
    cohort = tuple(dict.fromkeys(context.event_members))
    member_prices = _price_series(context.prices)
    market_prices = (
        _price_series(context.all_a_prices) if context.all_a_prices is not None else None
    )
    observed_dates = sorted(
        {date for series in member_prices.values() for date in series.index if date > event_date}
        | (
            {
                date
                for series in market_prices.values()
                for date in series.index
                if date > event_date
            }
            if market_prices is not None
            else set()
        )
    )
    industry_return: dict[int, float | None] = {}
    all_a_return: dict[int, float | None] = {}
    excess_return: dict[int, float | None] = {}
    win_rate: dict[int, float | None] = {}
    maximum_adverse_excursion: dict[int, float | None] = {}
    sample_size: dict[int, int] = {}
    coverage: dict[int, float] = {}

    for horizon in normalized_horizons:
        member_returns: list[float] = []
        member_mae: list[float] = []
        for symbol in cohort:
            series = member_prices.get(symbol)
            if series is None or event_date not in series.index:
                continue
            event_price = float(series.loc[event_date])
            endpoint_date = observed_dates[horizon - 1] if horizon <= len(observed_dates) else None
            if endpoint_date is None:
                continue
            if endpoint_date not in series.index:
                continue
            endpoint = series.loc[endpoint_date]
            if not isfinite(event_price) or not isfinite(float(endpoint)) or event_price == 0:
                continue
            member_returns.append(float(endpoint) / event_price - 1.0)
            path = series.loc[(series.index > event_date) & (series.index <= endpoint_date)]
            member_mae.append(float((path / event_price - 1.0).min()))
        market_returns: list[float] = []
        endpoint_date = observed_dates[horizon - 1] if horizon <= len(observed_dates) else None
        if market_prices is not None and endpoint_date is not None:
            for series in market_prices.values():
                if event_date not in series.index or endpoint_date not in series.index:
                    continue
                event_price = float(series.loc[event_date])
                endpoint = float(series.loc[endpoint_date])
                if isfinite(event_price) and isfinite(endpoint) and event_price != 0:
                    market_returns.append(endpoint / event_price - 1.0)
        industry_return[horizon] = _metric(member_returns)
        all_a_return[horizon] = _metric(market_returns)
        industry_value = industry_return[horizon]
        market_value = all_a_return[horizon]
        excess_return[horizon] = (
            industry_value - market_value
            if industry_value is not None and market_value is not None
            else None
        )
        win_rate[horizon] = (
            sum(value > 0.0 for value in member_returns) / len(member_returns)
            if member_returns
            else None
        )
        maximum_adverse_excursion[horizon] = _metric(member_mae)
        sample_size[horizon] = len(member_returns)
        coverage[horizon] = len(member_returns) / len(cohort) if cohort else 0.0

    return EventStudyResult(
        event_date=event_date.date().isoformat(),
        event_members=cohort,
        horizons=normalized_horizons,
        industry_return=industry_return,
        all_a_return=all_a_return,
        excess_return=excess_return,
        win_rate=win_rate,
        maximum_adverse_excursion=maximum_adverse_excursion,
        sample_size=sample_size,
        coverage=coverage,
    )
