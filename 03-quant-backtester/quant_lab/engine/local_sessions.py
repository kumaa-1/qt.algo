"""Exchange-local clocks, spread schedules, and causal Daily ATR(14)/LDO/PDC tracker."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from quant_lab.engine.sessions import civil_from_days

LocalSymbol = Literal["STOXX50", "FTSE100", "NK225"]

_ATR_PERIOD = 14

# Curated 2020-2026 London Stock Exchange early-close dates (Christmas Eve & NYE weekdays,
# including observed IC Markets Friday early closes when Dec 24/31 fall on weekends).
LSE_HALF_DAYS: frozenset[str] = frozenset(
    {
        "2020-12-24",
        "2020-12-31",
        "2021-12-24",
        "2021-12-31",
        "2022-12-23",
        "2022-12-30",
        "2023-12-22",
        "2023-12-29",
        "2024-12-24",
        "2024-12-31",
        "2025-12-24",
        "2025-12-31",
        "2026-12-24",
        "2026-12-31",
    }
)


def _is_eu_uk_summer_dst(ts_sec: int) -> bool:
    """Return True during EU/UK summer DST (last Sun Mar 01:00 UTC .. last Sun Oct 01:00 UTC)."""
    days = ts_sec // 86400
    utc_hour = (ts_sec % 86400) // 3600
    dow = (days + 4) % 7  # 0=Sun, 1=Mon, ..., 6=Sat

    _, m, d = civil_from_days(days)
    if m < 3 or m > 10:
        return False
    if 3 < m < 10:
        return True

    # March and October both have 31 days.
    last_sun = 31 - (dow + 31 - d) % 7
    if m == 3:
        if d < last_sun:
            return False
        if d > last_sun:
            return True
        return utc_hour >= 1

    if d < last_sun:
        return True
    if d > last_sun:
        return False
    return utc_hour < 1


def get_eu_cet_offset(ts_sec: int) -> int:
    """Return Central European UTC offset (+1 CET or +2 CEST)."""
    return 2 if _is_eu_uk_summer_dst(ts_sec) else 1


def get_uk_gmt_offset(ts_sec: int) -> int:
    """Return UK London UTC offset (0 GMT or +1 BST)."""
    return 1 if _is_eu_uk_summer_dst(ts_sec) else 0


def get_jst_offset(ts_sec: int) -> int:
    """Return Japan Standard Time UTC offset (+9 JST, no DST)."""
    del ts_sec
    return 9


def _offset_fn_for_symbol(symbol: LocalSymbol) -> Callable[[int], int]:
    if symbol == "STOXX50":
        return get_eu_cet_offset
    if symbol == "FTSE100":
        return get_uk_gmt_offset
    if symbol == "NK225":
        return get_jst_offset
    raise ValueError(f"Unsupported local symbol: {symbol!r}")


@dataclass(frozen=True)
class LocalSessionSpec:
    """Exchange-local cash-session timings, half-day rules, and stub threshold."""

    symbol: LocalSymbol
    cash_open_min: int
    entry_end_min: int
    eod_flat_min: int
    open_spread_window_min: int = 30
    half_days: frozenset[str] = frozenset()
    half_day_flat_min: int | None = None
    min_completed_day_bars: int = 4


LOCAL_SESSION_SPECS: dict[LocalSymbol, LocalSessionSpec] = {
    "STOXX50": LocalSessionSpec(
        symbol="STOXX50",
        cash_open_min=540,
        entry_end_min=750,
        eod_flat_min=1020,
        half_days=frozenset(),
        half_day_flat_min=None,
        min_completed_day_bars=4,
    ),
    "FTSE100": LocalSessionSpec(
        symbol="FTSE100",
        cash_open_min=480,
        entry_end_min=690,
        eod_flat_min=960,
        half_days=LSE_HALF_DAYS,
        half_day_flat_min=735,
        min_completed_day_bars=4,
    ),
    "NK225": LocalSessionSpec(
        symbol="NK225",
        cash_open_min=540,
        entry_end_min=675,
        eod_flat_min=885,
        half_days=frozenset(),
        half_day_flat_min=None,
        min_completed_day_bars=4,
    ),
}


@dataclass(frozen=True)
class LocalSessionInfo:
    """Immutable exchange-local session classification for a single bar timestamp."""

    local_day_id: int
    local_date: str
    local_hour: int
    local_minute: int
    local_min_of_day: int
    is_eod_flat: bool


def make_local_clock_fn(
    spec: LocalSessionSpec,
) -> Callable[[int], tuple[int, int, int, str, bool]]:
    """Build a causal clock function returning (local_day_id, hh, mm, local_date, is_eod_flat)."""
    offset_fn = _offset_fn_for_symbol(spec.symbol)
    half_days = spec.half_days
    half_day_flat_min = spec.half_day_flat_min
    eod_flat_min = spec.eod_flat_min

    def _clock(ts_ms: int) -> tuple[int, int, int, str, bool]:
        ts_sec = ts_ms // 1000
        offset = offset_fn(ts_sec)
        local_sec = ts_sec + offset * 3600
        local_day_id = local_sec // 86400
        local_sec_in_day = local_sec % 86400
        local_hour = local_sec_in_day // 3600
        local_minute = (local_sec_in_day % 3600) // 60
        y, m, d = civil_from_days(local_day_id)
        local_date = f"{y:04d}-{m:02d}-{d:02d}"
        local_min_of_day = local_hour * 60 + local_minute
        flat_min = (
            half_day_flat_min
            if half_day_flat_min is not None and local_date in half_days
            else eod_flat_min
        )
        is_eod_flat = local_min_of_day >= flat_min
        return local_day_id, local_hour, local_minute, local_date, is_eod_flat

    return _clock


def make_local_spread_fn(
    spec: LocalSessionSpec,
    open_spread: float,
    session_spread: float,
    stress_multiplier: float = 1.0,
) -> Callable[[int, int], float]:
    """Build a spread function returning stressed spread on [open, open+window) and outside."""
    if stress_multiplier < 0.0:
        raise ValueError(f"stress_multiplier must be >= 0, got {stress_multiplier}")
    if open_spread < 0.0 or session_spread < 0.0:
        raise ValueError("open_spread and session_spread must be >= 0")

    open_start = spec.cash_open_min
    open_end = spec.cash_open_min + spec.open_spread_window_min
    stressed_open = open_spread * stress_multiplier
    stressed_session = session_spread * stress_multiplier

    def _spread_fn(local_hour: int, local_minute: int) -> float:
        local_min = local_hour * 60 + local_minute
        if open_start <= local_min < open_end:
            return stressed_open
        return stressed_session

    return _spread_fn


class LocalSessionTracker:
    """Causal tracker for exchange-local days, LDO, pre-flat PDC, and Wilder Daily ATR(14)."""

    def __init__(self, spec: LocalSessionSpec) -> None:
        if spec.min_completed_day_bars < 1:
            raise ValueError(
                f"min_completed_day_bars must be >= 1, got {spec.min_completed_day_bars}"
            )
        self._spec = spec
        self._clock_fn = make_local_clock_fn(spec)

        self._cur_local_day_id: int | None = None
        self._ldo: float | None = None
        self._pdc: float | None = None

        self._cur_day_high: float | None = None
        self._cur_day_low: float | None = None
        self._cur_day_close: float | None = None
        self._cur_day_pre_flat_close: float | None = None
        self._cur_day_bar_count: int = 0

        self._prev_day_close: float | None = None
        self._d1_tr_count: int = 0
        self._d1_tr_seed_sum: float = 0.0
        self._atr14_d1: float | None = None

    def _roll_day(self) -> None:
        if (
            self._cur_day_bar_count >= self._spec.min_completed_day_bars
            and self._cur_day_high is not None
            and self._cur_day_low is not None
            and self._cur_day_close is not None
        ):
            if self._cur_day_pre_flat_close is not None:
                self._pdc = self._cur_day_pre_flat_close

            if self._prev_day_close is None:
                tr = self._cur_day_high - self._cur_day_low
            else:
                tr = max(
                    self._cur_day_high - self._cur_day_low,
                    abs(self._cur_day_high - self._prev_day_close),
                    abs(self._cur_day_low - self._prev_day_close),
                )
            self._prev_day_close = self._cur_day_close
            self._d1_tr_count += 1
            if self._d1_tr_count < _ATR_PERIOD:
                self._d1_tr_seed_sum += tr
            elif self._d1_tr_count == _ATR_PERIOD:
                self._d1_tr_seed_sum += tr
                self._atr14_d1 = self._d1_tr_seed_sum / float(_ATR_PERIOD)
            else:
                assert self._atr14_d1 is not None
                self._atr14_d1 = (self._atr14_d1 * float(_ATR_PERIOD - 1) + tr) / float(
                    _ATR_PERIOD
                )

        self._ldo = None
        self._cur_day_high = None
        self._cur_day_low = None
        self._cur_day_close = None
        self._cur_day_pre_flat_close = None
        self._cur_day_bar_count = 0

    def update(
        self,
        ts_ms: int,
        open: float,
        high: float,
        low: float,
        close: float,
    ) -> LocalSessionInfo:
        """Advance local clock and accumulate OHLC/LDO/pre-flat close for the bar."""
        local_day_id, local_hour, local_minute, local_date, is_eod_flat = self._clock_fn(
            ts_ms
        )
        local_min_of_day = local_hour * 60 + local_minute

        if self._cur_local_day_id is not None and local_day_id != self._cur_local_day_id:
            self._roll_day()
        self._cur_local_day_id = local_day_id

        if self._ldo is None:
            self._ldo = open

        self._cur_day_bar_count += 1
        if self._cur_day_high is None or high > self._cur_day_high:
            self._cur_day_high = high
        if self._cur_day_low is None or low < self._cur_day_low:
            self._cur_day_low = low
        self._cur_day_close = close
        if not is_eod_flat:
            self._cur_day_pre_flat_close = close

        return LocalSessionInfo(
            local_day_id=local_day_id,
            local_date=local_date,
            local_hour=local_hour,
            local_minute=local_minute,
            local_min_of_day=local_min_of_day,
            is_eod_flat=is_eod_flat,
        )

    def daily_atr14(self) -> float | None:
        """Return strictly causal completed-day Wilder Daily ATR(14) (mean during 1..13d warmup)."""
        if self._atr14_d1 is not None:
            return self._atr14_d1
        if self._d1_tr_count > 0:
            return self._d1_tr_seed_sum / float(self._d1_tr_count)
        return None

    def ldo(self) -> float | None:
        """Return first bar open of the current exchange-local calendar day (00:00 rollover)."""
        return self._ldo

    def pdc(self) -> float | None:
        """Return last pre-flat close of the most recent valid completed local day."""
        return self._pdc
