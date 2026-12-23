"""Canonical market bar, signal, skip, and trade record dataclasses."""

from dataclasses import dataclass
from typing import Literal, Protocol

Side = Literal["Long", "Short"]
SetupGrade = Literal["A+", "B"]
TradeGrade = Literal["A+", "B", "MANUAL"]
SignalSessionBlock = Literal["LONDON", "NY_AM", "NY_PM"]
TradeSessionBlock = Literal["LONDON", "NY_AM", "NY_PM", "OTHER"]
SkipReason = Literal[
    "SL_TOO_WIDE",
    "SL_TOO_TIGHT",
    "RR_BELOW_MIN",
    "NO_HTF_TARGET",
    "DAILY_CAP",
    "DAILY_BREAKER",
    "B_DISABLED",
    "MACRO_BLACKOUT",
    "BOX_OUT_OF_RANGE",
    "TDO_MISALIGNED",
    "BREAKOUT_CONSUMED",
]
ExitReason = Literal["TP", "SL", "EOD_FLAT", "MACRO_FLAT", "MANUAL", "OTHER"]


@dataclass(frozen=True)
class Bar:
    """Single OHLCV bar aligned by its UTC open timestamp in milliseconds."""

    ts_ms: int
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


@dataclass(frozen=True)
class SignalEvent:
    """Causal entry signal emitted on bar close."""

    ts_ms: int
    qt_day_id: int
    side: Side
    grade: SetupGrade
    risk_mult: float
    session_block: SignalSessionBlock
    quarter_90m: int
    expected_entry_price: float
    sl_price: float
    tp_price: float | None
    sl_points: float
    target_rr: float
    htf_reaction_kind: str
    target_kind: str
    trade_num_in_day: int


@dataclass(frozen=True)
class SkippedEvent:
    """Diagnostic record for a setup candidate rejected by risk/session filters."""

    ts_ms: int
    qt_day_id: int
    side: Side
    session_block: str
    reason: SkipReason
    sl_points: float
    best_rr: float | None = None


@dataclass
class TradeRecord:
    """Canonical unified round-trip trade schema shared across engine and importers."""

    trade_id: str
    side: Side
    grade: TradeGrade
    session_block: TradeSessionBlock
    trade_num_in_day: int
    entry_ts_ms: int
    exit_ts_ms: int
    qt_day_id: int
    entry_price: float
    exit_price: float
    sl_price: float
    tp_price: float | None
    sl_points: float
    target_rr: float
    risk_usd: float
    pnl_usd: float
    realized_r: float
    exit_reason: ExitReason
    htf_reaction_kind: str = ""
    target_kind: str = ""
    mae_pts: float = 0.0
    mfe_pts: float = 0.0
    costs_pts: float = 0.0


class StrategyProtocol(Protocol):
    """Protocol implemented by strategies consumed by the backtesting engine."""

    def on_bar(
        self,
        bar: Bar,
        expected_spread_pts: float,
        *,
        has_open_position: bool = False,
        daily_halted: bool = False,
    ) -> SignalEvent | SkippedEvent | None: ...
