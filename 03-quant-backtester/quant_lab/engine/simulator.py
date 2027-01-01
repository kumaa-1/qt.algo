"""Strictly causal event-driven bar simulator with pessimistic SL-first resolution."""

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
import math

import numpy as np
import pandas as pd

from quant_lab.config import CostConfig, StrategyConfig
from quant_lab.engine.cost_model import CostModel, ExitKind
from quant_lab.engine.data_loader import normalize_bars_df
from quant_lab.engine.macro_calendar import (
    VALID_MACRO_BLACKOUT_MODES,
    MacroBlackoutMode,
    should_macro_flatten,
)
from quant_lab.engine.sessions import (
    civil_from_days,
    get_us_eastern_offset,
    is_eod_flat_time,
    qt_day_date_str,
    qt_day_id_from_ts_ms,
)
from quant_lab.strategies.base import (
    Bar,
    SetupGrade,
    Side,
    SignalEvent,
    SignalSessionBlock,
    SkippedEvent,
    StrategyProtocol,
    TradeRecord,
)
from quant_lab.strategies.ny_amdx import NyAmdxStrategy
from quant_lab.validation.metrics import build_daily_returns_from_trades


def _is_weekend_flat_time(ts_ms: int) -> bool:
    """Return True from Friday 15:00 NY through Saturday 23:59 NY."""
    ts_sec = ts_ms // 1000
    offset = get_us_eastern_offset(ts_sec)
    ny_sec = ts_sec + offset * 3600
    ny_days = ny_sec // 86400
    ny_dow = (ny_days + 3) % 7  # Monday=0 .. Friday=4 .. Sunday=6
    ny_min_of_day = (ny_sec % 86400) // 60
    return (ny_dow == 4 and ny_min_of_day >= 900) or ny_dow == 5


def _bar_clock(
    ts_ms: int,
    *,
    early_close_eod: bool = True,
    normal_flat_min: int = 960,
) -> tuple[int, int, int, str, bool]:
    """Return (qt_day_id, ny_hour, ny_minute, ny_date, is_eod_flat) matching sessions.py."""
    ts_sec = ts_ms // 1000
    offset = get_us_eastern_offset(ts_sec)
    ny_sec = ts_sec + offset * 3600
    ny_days = ny_sec // 86400
    ny_sec_in_day = ny_sec % 86400
    ny_hour = ny_sec_in_day // 3600
    ny_minute = (ny_sec_in_day % 3600) // 60
    y, m, d = civil_from_days(ny_days)
    ny_date = f"{y:04d}-{m:02d}-{d:02d}"
    qt_day_id = (ny_sec + 21600) // 86400
    ny_min_of_day = ny_hour * 60 + ny_minute
    is_eod_flat = is_eod_flat_time(
        ny_date,
        ny_min_of_day,
        early_close_eod=early_close_eod,
        normal_flat_min=normal_flat_min,
    )
    return qt_day_id, ny_hour, ny_minute, ny_date, is_eod_flat


@dataclass(slots=True)
class _OpenPosition:
    trade_id: str
    side: Side
    grade: SetupGrade
    session_block: SignalSessionBlock
    trade_num_in_day: int
    entry_ts_ms: int
    qt_day_id: int
    entry_price: float
    initial_sl: float
    current_sl: float
    tp_price: float | None
    sl_points: float
    target_rr: float
    risk_usd: float
    initial_units: float
    remaining_units: float
    htf_reaction_kind: str
    target_kind: str
    entry_half_spread: float
    entry_slippage: float
    realized_pnl_usd: float = 0.0
    weighted_exit_price_sum: float = 0.0
    weighted_exit_cost_pts_sum: float = 0.0
    mae_pts: float = 0.0
    mfe_pts: float = 0.0
    moved_to_be: bool = False
    partial_taken: bool = False


@dataclass
class BacktestResult:
    """Complete output of a causal backtest simulation."""

    trades: list[TradeRecord]
    skipped: list[SkippedEvent]
    daily_returns: pd.Series
    equity_curve: pd.Series
    stats: dict[str, int | float]


class BacktestSimulator:
    """Causal bar simulator enforcing next-bar opens, SL-first ties, and EOD flats."""

    def __init__(
        self,
        strategy_cfg: StrategyConfig,
        cost_cfg: CostConfig,
        starting_balance: float = 100_000.0,
        strategy_factory: Callable[[], StrategyProtocol] | None = None,
        eod_flat_min_ny: int = 960,
        macro_blackout_mode: MacroBlackoutMode | None = None,
        management_mode: str | None = None,
        base_risk_pct: float | None = None,
        daily_loss_breaker_pct: float | None = None,
        early_close_eod: bool | None = None,
        allow_overnight: bool = False,
        weekend_flat: bool = False,
        local_clock_fn: Callable[[int], tuple[int, int, int, str, bool]] | None = None,
        spread_fn: Callable[[int, int], float] | None = None,
    ) -> None:
        if starting_balance <= 0.0:
            raise ValueError(f"starting_balance must be > 0, got {starting_balance}")
        self.strategy_cfg = strategy_cfg
        self.cost_cfg = cost_cfg
        self.starting_balance = float(starting_balance)
        self.cost_model = CostModel(cost_cfg, spread_fn=spread_fn)
        self.local_clock_fn = local_clock_fn
        self.strategy_factory = strategy_factory
        self.eod_flat_min_ny = int(eod_flat_min_ny)
        self.macro_blackout_mode: MacroBlackoutMode = (
            macro_blackout_mode
            if macro_blackout_mode is not None
            else strategy_cfg.macro_blackout_mode
        )
        if self.macro_blackout_mode not in VALID_MACRO_BLACKOUT_MODES:
            raise ValueError(f"Unsupported macro_blackout_mode: {self.macro_blackout_mode!r}")
        self.management_mode = (
            management_mode if management_mode is not None else strategy_cfg.management_mode
        )
        if self.management_mode not in {"set_and_forget", "be_1r", "be_1_5r", "partial_2r_be"}:
            raise ValueError(f"Unsupported management_mode: {self.management_mode!r}")
        self.base_risk_pct = (
            float(base_risk_pct) if base_risk_pct is not None else strategy_cfg.base_risk_pct
        )
        self.daily_loss_breaker_pct = (
            float(daily_loss_breaker_pct)
            if daily_loss_breaker_pct is not None
            else strategy_cfg.daily_loss_breaker_pct
        )
        self.early_close_eod = (
            bool(early_close_eod) if early_close_eod is not None else strategy_cfg.early_close_eod
        )
        self.allow_overnight = bool(allow_overnight)
        self.weekend_flat = bool(weekend_flat)

    def _swap_pts_for_close(self, pos: _OpenPosition, exit_ts_ms: int) -> float:
        if not self.allow_overnight or self.cost_cfg.swap_bps_per_night <= 0.0:
            return 0.0
        exit_day_id = (
            self.local_clock_fn(exit_ts_ms)[0]
            if self.local_clock_fn is not None
            else qt_day_id_from_ts_ms(exit_ts_ms)
        )
        nights_held = max(0, exit_day_id - int(pos.qt_day_id))
        return self.cost_model.swap_pts(pos.entry_price, nights_held)

    def _close_leg(
        self,
        pos: _OpenPosition,
        units: float,
        exit_price: float,
        exit_cost_pts: float,
        comm_rt_pts: float,
        swap_pts: float = 0.0,
    ) -> None:
        raw_pts = (
            exit_price - pos.entry_price if pos.side == "Long" else pos.entry_price - exit_price
        )
        pos.realized_pnl_usd += (raw_pts - comm_rt_pts - swap_pts) * units
        pos.weighted_exit_price_sum += exit_price * units
        pos.weighted_exit_cost_pts_sum += (exit_cost_pts + comm_rt_pts + swap_pts) * units
        pos.remaining_units -= units

    def _finalize_trade(
        self,
        pos: _OpenPosition,
        exit_ts_ms: int,
        exit_reason: ExitKind,
    ) -> TradeRecord:
        avg_exit_price = pos.weighted_exit_price_sum / pos.initial_units
        total_costs_pts = (
            pos.entry_half_spread
            + pos.entry_slippage
            + (pos.weighted_exit_cost_pts_sum / pos.initial_units)
        )
        realized_r = pos.realized_pnl_usd / pos.risk_usd if pos.risk_usd > 0.0 else 0.0
        return TradeRecord(
            trade_id=pos.trade_id,
            side=pos.side,
            grade=pos.grade,
            session_block=pos.session_block,
            trade_num_in_day=pos.trade_num_in_day,
            entry_ts_ms=pos.entry_ts_ms,
            exit_ts_ms=exit_ts_ms,
            qt_day_id=pos.qt_day_id,
            entry_price=pos.entry_price,
            exit_price=avg_exit_price,
            sl_price=pos.initial_sl,
            tp_price=pos.tp_price,
            sl_points=pos.sl_points,
            target_rr=pos.target_rr,
            risk_usd=pos.risk_usd,
            pnl_usd=pos.realized_pnl_usd,
            realized_r=realized_r,
            exit_reason=exit_reason,
            htf_reaction_kind=pos.htf_reaction_kind,
            target_kind=pos.target_kind,
            mae_pts=pos.mae_pts,
            mfe_pts=pos.mfe_pts,
            costs_pts=total_costs_pts,
        )

    def _flatten_at_market(
        self,
        pos: _OpenPosition,
        ref_price: float,
        spread_pts: float,
        exit_ts_ms: int,
        exit_reason: ExitKind = "EOD_FLAT",
    ) -> TradeRecord:
        half_spread = spread_pts * 0.5
        exit_slip = self.cost_model.exit_slippage_pts(exit_reason)
        comm_rt = self.cost_model.commission_rt_pts()
        exit_price = (
            ref_price - half_spread - exit_slip
            if pos.side == "Long"
            else ref_price + half_spread + exit_slip
        )
        swap_pts = self._swap_pts_for_close(pos, exit_ts_ms)
        self._close_leg(
            pos,
            pos.remaining_units,
            exit_price,
            half_spread + exit_slip,
            comm_rt,
            swap_pts=swap_pts,
        )
        return self._finalize_trade(pos, exit_ts_ms, exit_reason)

    def _build_daily_series(
        self,
        first_qt_day_id: int | None,
        last_qt_day_id: int | None,
        pnl_by_day: dict[int, float],
    ) -> tuple[pd.Series, pd.Series]:
        if first_qt_day_id is None or last_qt_day_id is None:
            empty = pd.Series(dtype="float64")
            return empty, empty

        start_str = qt_day_date_str(first_qt_day_id)
        end_str = qt_day_date_str(last_qt_day_id)
        pnl_by_date: dict[str, float] = defaultdict(float)
        for day_id, pnl in pnl_by_day.items():
            pnl_by_date[qt_day_date_str(day_id)] += pnl

        all_dates = set(pd.bdate_range(start_str, end_str).strftime("%Y-%m-%d").tolist())
        all_dates.update(pnl_by_date.keys())
        sorted_dates = sorted(all_dates)

        daily_pnl = pd.Series(
            [pnl_by_date.get(d, 0.0) for d in sorted_dates],
            index=sorted_dates,
            dtype="float64",
        )
        daily_returns = daily_pnl / self.starting_balance
        equity_curve = self.starting_balance + daily_pnl.cumsum()
        return daily_returns, equity_curve

    def _compute_max_dd_pct(self, equity_curve: pd.Series) -> float:
        if equity_curve.empty:
            return 0.0
        eq_vals = equity_curve.to_numpy(dtype=float)
        running_peak = np.maximum.accumulate(np.maximum(self.starting_balance, eq_vals))
        dd_pct = np.where(running_peak > 0.0, (running_peak - eq_vals) / running_peak * 100.0, 0.0)
        return float(dd_pct.max()) if dd_pct.size else 0.0

    def run(self, bars: pd.DataFrame) -> BacktestResult:
        """Run a strictly causal simulation over OHLCV bars."""
        strategy: StrategyProtocol = (
            self.strategy_factory()
            if self.strategy_factory is not None
            else NyAmdxStrategy(self.strategy_cfg)
        )
        strategy_stats_fn = getattr(strategy, "stats", None)
        trailing_stop_fn = getattr(strategy, "update_trailing_stop", None)
        normalized = normalize_bars_df(bars)
        trades: list[TradeRecord] = []
        skipped: list[SkippedEvent] = []

        if normalized.empty:
            daily_returns, equity_curve = self._build_daily_series(None, None, {})
            strategy_stats = strategy_stats_fn() if callable(strategy_stats_fn) else {}
            stats: dict[str, int | float] = {
                **strategy_stats,
                "total_trades": 0,
                "wins": 0,
                "losses": 0,
                "breakevens": 0,
                "win_rate": 0.0,
                "net_pnl": 0.0,
                "final_equity": self.starting_balance,
                "max_dd_pct": 0.0,
            }
            return BacktestResult(
                trades=trades,
                skipped=skipped,
                daily_returns=daily_returns,
                equity_curve=equity_curve,
                stats=stats,
            )

        breaker_threshold = (
            -(self.daily_loss_breaker_pct / 100.0) * self.starting_balance
            if self.daily_loss_breaker_pct > 0.0
            else None
        )
        comm_rt = self.cost_model.commission_rt_pts()
        sl_exit_slip = self.cost_model.exit_slippage_pts("SL")
        mgmt_mode = self.management_mode

        day_realized_pnl: dict[int, float] = defaultdict(float)
        halted_days: set[int] = set()
        open_pos: _OpenPosition | None = None
        pending_signal: SignalEvent | None = None
        prev_bar: Bar | None = None
        prev_qt_day_id: int | None = None
        prev_spread: float = 0.0
        first_qt_day_id: int | None = None
        last_qt_day_id: int | None = None
        trade_seq = 0

        def record_close(closed: TradeRecord) -> None:
            trades.append(closed)
            book_day = (
                qt_day_id_from_ts_ms(closed.exit_ts_ms)
                if self.allow_overnight
                else closed.qt_day_id
            )
            day_realized_pnl[book_day] += closed.pnl_usd
            if (
                breaker_threshold is not None
                and day_realized_pnl[book_day] <= breaker_threshold
            ):
                halted_days.add(book_day)

        rows = zip(
            normalized["ts_ms"].tolist(),
            normalized["open"].tolist(),
            normalized["high"].tolist(),
            normalized["low"].tolist(),
            normalized["close"].tolist(),
            normalized["volume"].tolist(),
        )

        for ts_ms, open_, high, low, close, volume in rows:
            bar = Bar(ts_ms=ts_ms, open=open_, high=high, low=low, close=close, volume=volume)
            if self.local_clock_fn is not None:
                qt_day_id, ny_hour, ny_minute, ny_date, is_eod_flat = self.local_clock_fn(
                    ts_ms
                )
                macro_flat = False
            else:
                qt_day_id, ny_hour, ny_minute, ny_date, is_eod_flat = _bar_clock(
                    ts_ms,
                    early_close_eod=self.early_close_eod,
                    normal_flat_min=self.eod_flat_min_ny,
                )
                ny_min_of_day = ny_hour * 60 + ny_minute
                macro_flat = should_macro_flatten(
                    self.macro_blackout_mode, ny_date, ny_min_of_day
                )
            spread = self.cost_model.spread_at(ny_hour, ny_minute)

            if first_qt_day_id is None:
                first_qt_day_id = qt_day_id
            last_qt_day_id = qt_day_id

            force_flat = (
                (
                    self.local_clock_fn is None
                    and self.weekend_flat
                    and _is_weekend_flat_time(bar.ts_ms)
                )
                if self.allow_overnight
                else is_eod_flat
            )

            # Causal rollover flatten: if an unexpected non-holiday feed gap crossed a day boundary,
            # flatten at the CURRENT bar open (never retroactively at prev_bar.close).
            if (
                not self.allow_overnight
                and prev_bar is not None
                and prev_qt_day_id is not None
                and qt_day_id != prev_qt_day_id
            ):
                if open_pos is not None and open_pos.qt_day_id != qt_day_id:
                    record_close(
                        self._flatten_at_market(open_pos, bar.open, spread, bar.ts_ms)
                    )
                    open_pos = None
                if pending_signal is not None and pending_signal.qt_day_id != qt_day_id:
                    pending_signal = None

            # Execute scheduled next-bar market entry (unless already inside EOD/weekend flat or macro flat)
            if pending_signal is not None:
                if force_flat or macro_flat or open_pos is not None or pending_signal.sl_points <= 0.0:
                    pending_signal = None
                else:
                    half_spread = spread * 0.5
                    entry_slip = self.cost_model.entry_slippage_pts()
                    entry_price = (
                        bar.open + half_spread + entry_slip
                        if pending_signal.side == "Long"
                        else bar.open - half_spread - entry_slip
                    )
                    actual_sl_pts = (
                        entry_price - pending_signal.sl_price
                        if pending_signal.side == "Long"
                        else pending_signal.sl_price - entry_price
                    )
                    if pending_signal.tp_price is not None:
                        actual_tp_pts = (
                            pending_signal.tp_price - entry_price
                            if pending_signal.side == "Long"
                            else entry_price - pending_signal.tp_price
                        )
                        tp_gap_invalid = actual_tp_pts <= 0.0
                        target_rr = actual_tp_pts / actual_sl_pts if actual_sl_pts > 0.0 else 0.0
                    else:
                        tp_gap_invalid = False
                        target_rr = 0.0
                    if actual_sl_pts <= 0.0 or tp_gap_invalid:
                        pending_signal = None
                    else:
                        risk_usd = (
                            self.starting_balance
                            * (self.base_risk_pct / 100.0)
                            * pending_signal.risk_mult
                        )
                        units = risk_usd / actual_sl_pts
                        trade_seq += 1
                        open_pos = _OpenPosition(
                            trade_id=f"SIM_{trade_seq:05d}",
                            side=pending_signal.side,
                            grade=pending_signal.grade,
                            session_block=pending_signal.session_block,
                            trade_num_in_day=pending_signal.trade_num_in_day,
                            entry_ts_ms=bar.ts_ms,
                            qt_day_id=qt_day_id if self.allow_overnight else pending_signal.qt_day_id,
                            entry_price=entry_price,
                            initial_sl=pending_signal.sl_price,
                            current_sl=pending_signal.sl_price,
                            tp_price=pending_signal.tp_price,
                            sl_points=actual_sl_pts,
                            target_rr=target_rr,
                            risk_usd=risk_usd,
                            initial_units=units,
                            remaining_units=units,
                            htf_reaction_kind=pending_signal.htf_reaction_kind,
                            target_kind=pending_signal.target_kind,
                            entry_half_spread=half_spread,
                            entry_slippage=entry_slip,
                        )
                        pending_signal = None

            # Hard 16:00 NY / 12:45 early-close / weekend flat, pre-news macro flat, or pessimistic SL-first resolution
            if open_pos is not None:
                if force_flat:
                    record_close(self._flatten_at_market(open_pos, bar.open, spread, bar.ts_ms))
                    open_pos = None
                elif macro_flat:
                    record_close(
                        self._flatten_at_market(
                            open_pos, bar.open, spread, bar.ts_ms, exit_reason="MACRO_FLAT"
                        )
                    )
                    open_pos = None
                else:
                    if open_pos.side == "Long":
                        adverse = max(0.0, open_pos.entry_price - bar.low)
                        favorable = max(0.0, bar.high - open_pos.entry_price)
                        sl_hit = bar.low <= open_pos.current_sl
                        tp_hit = (
                            open_pos.tp_price is not None and bar.high >= open_pos.tp_price
                        )
                    else:
                        adverse = max(0.0, bar.high - open_pos.entry_price)
                        favorable = max(0.0, open_pos.entry_price - bar.low)
                        sl_hit = bar.high >= open_pos.current_sl
                        tp_hit = (
                            open_pos.tp_price is not None and bar.low <= open_pos.tp_price
                        )

                    if sl_hit:
                        if open_pos.side == "Long":
                            sl_trigger = min(bar.open, open_pos.current_sl)
                            exit_price = sl_trigger - sl_exit_slip
                            clamped_adverse = max(0.0, open_pos.entry_price - exit_price)
                        else:
                            sl_trigger = max(bar.open, open_pos.current_sl)
                            exit_price = sl_trigger + sl_exit_slip
                            clamped_adverse = max(0.0, exit_price - open_pos.entry_price)
                        if clamped_adverse > open_pos.mae_pts:
                            open_pos.mae_pts = clamped_adverse
                        if favorable > open_pos.mfe_pts:
                            open_pos.mfe_pts = favorable
                        swap_pts = self._swap_pts_for_close(open_pos, bar.ts_ms)
                        self._close_leg(
                            open_pos,
                            open_pos.remaining_units,
                            exit_price,
                            sl_exit_slip,
                            comm_rt,
                            swap_pts=swap_pts,
                        )
                        record_close(self._finalize_trade(open_pos, bar.ts_ms, "SL"))
                        open_pos = None
                    elif tp_hit and open_pos.tp_price is not None:
                        if adverse > open_pos.mae_pts:
                            open_pos.mae_pts = adverse
                        if favorable > open_pos.mfe_pts:
                            open_pos.mfe_pts = favorable
                        swap_pts = self._swap_pts_for_close(open_pos, bar.ts_ms)
                        self._close_leg(
                            open_pos,
                            open_pos.remaining_units,
                            open_pos.tp_price,
                            0.0,
                            comm_rt,
                            swap_pts=swap_pts,
                        )
                        record_close(self._finalize_trade(open_pos, bar.ts_ms, "TP"))
                        open_pos = None
                    else:
                        if adverse > open_pos.mae_pts:
                            open_pos.mae_pts = adverse
                        if favorable > open_pos.mfe_pts:
                            open_pos.mfe_pts = favorable
                        if mgmt_mode == "be_1r":
                            if not open_pos.moved_to_be and favorable >= 1.0 * open_pos.sl_points:
                                open_pos.current_sl = open_pos.entry_price
                                open_pos.moved_to_be = True
                        elif mgmt_mode == "be_1_5r":
                            if not open_pos.moved_to_be and favorable >= 1.5 * open_pos.sl_points:
                                open_pos.current_sl = open_pos.entry_price
                                open_pos.moved_to_be = True
                        elif mgmt_mode == "partial_2r_be":
                            if not open_pos.partial_taken and favorable >= 2.0 * open_pos.sl_points:
                                partial_units = open_pos.remaining_units * 0.5
                                partial_price = (
                                    open_pos.entry_price + 2.0 * open_pos.sl_points
                                    if open_pos.side == "Long"
                                    else open_pos.entry_price - 2.0 * open_pos.sl_points
                                )
                                swap_pts = self._swap_pts_for_close(open_pos, bar.ts_ms)
                                self._close_leg(
                                    open_pos,
                                    partial_units,
                                    partial_price,
                                    0.0,
                                    comm_rt,
                                    swap_pts=swap_pts,
                                )
                                open_pos.current_sl = open_pos.entry_price
                                open_pos.partial_taken = True
                                open_pos.moved_to_be = True

            # Always feed the closed bar to the strategy so session/HTF trackers stay synchronized
            event = strategy.on_bar(
                bar,
                spread,
                has_open_position=open_pos is not None,
                daily_halted=qt_day_id in halted_days,
            )
            if isinstance(event, SignalEvent):
                pending_signal = event
            elif isinstance(event, SkippedEvent):
                skipped.append(event)

            # Causal next-bar trailing-stop hook on surviving overnight positions
            if self.allow_overnight and open_pos is not None and callable(trailing_stop_fn):
                new_sl = trailing_stop_fn(
                    bar,
                    open_pos.side,
                    open_pos.entry_price,
                    open_pos.current_sl,
                    open_pos.initial_sl,
                )
                if new_sl is not None and math.isfinite(new_sl):
                    if open_pos.side == "Long":
                        if new_sl > open_pos.current_sl and new_sl < bar.close:
                            open_pos.current_sl = float(new_sl)
                    else:
                        if new_sl < open_pos.current_sl and new_sl > bar.close:
                            open_pos.current_sl = float(new_sl)

            prev_bar = bar
            prev_qt_day_id = qt_day_id
            prev_spread = spread

        # Flatten any open position remaining on the final bar of the dataset
        if open_pos is not None and prev_bar is not None:
            record_close(
                self._flatten_at_market(open_pos, prev_bar.close, prev_spread, prev_bar.ts_ms)
            )
            open_pos = None

        if self.allow_overnight:
            start_str = qt_day_date_str(first_qt_day_id) if first_qt_day_id is not None else None
            end_str = qt_day_date_str(last_qt_day_id) if last_qt_day_id is not None else None
            daily_returns = build_daily_returns_from_trades(
                trades,
                self.starting_balance,
                start_date=start_str,
                end_date=end_str,
                book_on_exit_day=True,
            )
            equity_curve = self.starting_balance * (1.0 + daily_returns.cumsum())
        else:
            daily_returns, equity_curve = self._build_daily_series(
                first_qt_day_id, last_qt_day_id, day_realized_pnl
            )
        total_trades = len(trades)
        wins = sum(1 for t in trades if t.pnl_usd > 0.0)
        losses = sum(1 for t in trades if t.pnl_usd < 0.0)
        breakevens = total_trades - wins - losses
        net_pnl = float(sum(t.pnl_usd for t in trades))
        final_equity = float(equity_curve.iloc[-1]) if not equity_curve.empty else self.starting_balance

        strategy_stats = strategy_stats_fn() if callable(strategy_stats_fn) else {}
        stats = {
            **strategy_stats,
            "total_trades": total_trades,
            "wins": wins,
            "losses": losses,
            "breakevens": breakevens,
            "win_rate": wins / total_trades if total_trades else 0.0,
            "net_pnl": net_pnl,
            "final_equity": final_equity,
            "max_dd_pct": self._compute_max_dd_pct(equity_curve),
        }
        return BacktestResult(
            trades=trades,
            skipped=skipped,
            daily_returns=daily_returns,
            equity_curve=equity_curve,
            stats=stats,
        )
