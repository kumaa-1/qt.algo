"""Sleeve D: Non-US Cash Open v4 (STOXX50, FTSE100, NK225).

Strictly causal, exchange-local opening-range breakout strategy:
- Builds the cash-open range box on exchange-local M15 bars (`09:00 CET` for
  STOXX50, `08:00 GMT` for FTSE100, `09:00 JST` for NK225) with `box_bars` in {1, 2}.
- Scales box compression gates, SL buffer, and SL bounds 100% dimensionlessly
  off causal completed-local-day `LocalSessionTracker.daily_atr14()`.
- Enforces immediate one-shot per-direction breakout consumption on the first
  closed bar outside the box, even if rejected by position, breaker, cap,
  LDO/PDC context filter, or SL bounds.
- Threads `local_clock_fn` and `make_local_spread_fn(..., stress_multiplier=1.0)`
  into `BacktestSimulator` so `cost_cfg.stress_multiplier` is applied once.
"""

from __future__ import annotations

from dataclasses import replace
import math

import pandas as pd

from quant_lab.config import CostConfig, NonUsCashOpenConfig, StrategyConfig
from quant_lab.engine.local_sessions import (
    LOCAL_SESSION_SPECS,
    LocalSessionSpec,
    LocalSessionTracker,
    make_local_clock_fn,
    make_local_spread_fn,
)
from quant_lab.engine.simulator import BacktestResult, BacktestSimulator
from quant_lab.strategies.base import (
    Bar,
    Side,
    SignalEvent,
    SignalSessionBlock,
    SkippedEvent,
)

_BAR_MINUTES = 15
_SESSION_BLOCK: SignalSessionBlock = "NY_AM"
_VALID_BOX_BARS = frozenset({1, 2})
_VALID_SL_ANCHORS = frozenset({"box_opposite", "box_mid"})
_VALID_FILTER_MODES = frozenset({"none", "with_ldo", "with_prev_close"})
_VALID_EXIT_MODES = frozenset({"rr_2_0", "rr_3_0", "time_eod"})


def _resolve_and_validate(cfg: NonUsCashOpenConfig) -> tuple[LocalSessionSpec, int]:
    """Validate NonUsCashOpenConfig and return resolved LocalSessionSpec + entry_start_min."""
    if cfg.symbol not in LOCAL_SESSION_SPECS:
        raise ValueError(f"Unsupported symbol for NonUsCashOpenStrategy: {cfg.symbol!r}")
    if cfg.box_bars not in _VALID_BOX_BARS:
        raise ValueError(f"box_bars must be 1 or 2, got {cfg.box_bars!r}")
    if cfg.sl_anchor not in _VALID_SL_ANCHORS:
        raise ValueError(f"Unsupported sl_anchor: {cfg.sl_anchor!r}")
    if cfg.filter_mode not in _VALID_FILTER_MODES:
        raise ValueError(f"Unsupported filter_mode: {cfg.filter_mode!r}")
    if cfg.exit_mode not in _VALID_EXIT_MODES:
        raise ValueError(f"Unsupported exit_mode: {cfg.exit_mode!r}")
    if not math.isfinite(cfg.min_box_atr) or not math.isfinite(cfg.max_box_atr):
        raise ValueError("min_box_atr and max_box_atr must be finite")
    if cfg.min_box_atr < 0.0 or cfg.max_box_atr < cfg.min_box_atr:
        raise ValueError(
            f"Invalid box ATR bounds: min_box_atr={cfg.min_box_atr!r}, max_box_atr={cfg.max_box_atr!r}"
        )
    if not math.isfinite(cfg.sl_buffer_atr) or cfg.sl_buffer_atr < 0.0:
        raise ValueError(f"sl_buffer_atr must be finite and >= 0, got {cfg.sl_buffer_atr!r}")
    if not math.isfinite(cfg.min_sl_atr) or not math.isfinite(cfg.max_sl_atr):
        raise ValueError("min_sl_atr and max_sl_atr must be finite")
    if cfg.min_sl_atr < 0.0 or cfg.max_sl_atr < cfg.min_sl_atr:
        raise ValueError(
            f"Invalid SL ATR bounds: min_sl_atr={cfg.min_sl_atr!r}, max_sl_atr={cfg.max_sl_atr!r}"
        )
    if not math.isfinite(cfg.base_risk_pct) or cfg.base_risk_pct <= 0.0:
        raise ValueError(f"base_risk_pct must be finite and > 0, got {cfg.base_risk_pct!r}")
    if cfg.max_trades_per_day < 1:
        raise ValueError(f"max_trades_per_day must be >= 1, got {cfg.max_trades_per_day!r}")
    if cfg.min_completed_day_bars < 1:
        raise ValueError(
            f"min_completed_day_bars must be >= 1, got {cfg.min_completed_day_bars!r}"
        )

    spec = LOCAL_SESSION_SPECS[cfg.symbol]
    if cfg.min_completed_day_bars != spec.min_completed_day_bars:
        spec = replace(spec, min_completed_day_bars=cfg.min_completed_day_bars)

    entry_start_min = spec.cash_open_min + _BAR_MINUTES * cfg.box_bars
    if spec.entry_end_min <= entry_start_min:
        raise ValueError(
            f"entry_end_min ({spec.entry_end_min}) must be > entry_start_min ({entry_start_min})"
        )
    return spec, entry_start_min


class NonUsCashOpenStrategy:
    """Strictly causal Non-US cash-open range breakout strategy on closed M15 bars."""

    def __init__(self, cfg: NonUsCashOpenConfig) -> None:
        spec, entry_start_min = _resolve_and_validate(cfg)
        self._cfg = cfg
        self._spec = spec
        self._entry_start_min = entry_start_min
        self._tracker = LocalSessionTracker(spec)

        self._cur_local_day_id: int | None = None
        self._trades_today = 0
        self._box_bar_count = 0
        self._seen_box_mins: set[int] = set()
        self._box_high: float | None = None
        self._box_low: float | None = None
        self._box_mid = 0.0
        self._box_atr = 0.0
        self._box_finalized = False
        self._box_valid = False
        self._long_consumed = False
        self._short_consumed = False

        self._stats: dict[str, int] = {
            "signals": 0,
            "long_signals": 0,
            "short_signals": 0,
            "skipped_box_out_of_range": 0,
            "skipped_filter_misaligned": 0,
            "skipped_sl_too_tight": 0,
            "skipped_sl_too_wide": 0,
            "skipped_daily_breaker": 0,
            "skipped_daily_cap": 0,
            "skipped_breakout_consumed": 0,
        }

    def stats(self) -> dict[str, int]:
        """Return a shallow copy of cumulative signal and skip counters."""
        return dict(self._stats)

    def _reset_day(self) -> None:
        self._trades_today = 0
        self._box_bar_count = 0
        self._seen_box_mins.clear()
        self._box_high = None
        self._box_low = None
        self._box_mid = 0.0
        self._box_atr = 0.0
        self._box_finalized = False
        self._box_valid = False
        self._long_consumed = False
        self._short_consumed = False

    def _finalize_box(self, *, ts_ms: int, local_day_id: int) -> SkippedEvent | None:
        self._box_finalized = True
        if (
            self._box_bar_count != self._cfg.box_bars
            or self._box_high is None
            or self._box_low is None
        ):
            self._box_valid = False
            return None

        atr = self._tracker.daily_atr14()
        if atr is None or atr <= 0.0:
            self._box_valid = False
            return None

        box_range = self._box_high - self._box_low
        ratio = box_range / atr
        if ratio < self._cfg.min_box_atr or ratio > self._cfg.max_box_atr:
            self._box_valid = False
            self._stats["skipped_box_out_of_range"] += 1
            return SkippedEvent(
                ts_ms=ts_ms,
                qt_day_id=local_day_id,
                side="Long",
                session_block=_SESSION_BLOCK,
                reason="BOX_OUT_OF_RANGE",
                sl_points=0.0,
            )

        self._box_mid = 0.5 * (self._box_high + self._box_low)
        self._box_atr = atr
        self._box_valid = True
        return None

    def _passes_context_filter(self, side: Side, close: float) -> bool:
        mode = self._cfg.filter_mode
        if mode == "none":
            return True
        if mode == "with_ldo":
            ref = self._tracker.ldo()
        elif mode == "with_prev_close":
            ref = self._tracker.pdc()
        else:
            raise ValueError(f"Unsupported filter_mode: {mode!r}")
        if ref is None:
            return False
        return close > ref if side == "Long" else close < ref

    def _resolve_target(
        self,
        side: Side,
        expected_entry: float,
        sl_points: float,
    ) -> tuple[float | None, float, str]:
        mode = self._cfg.exit_mode
        if mode == "rr_2_0":
            rr = 2.0
            tp = expected_entry + rr * sl_points if side == "Long" else expected_entry - rr * sl_points
            return tp, rr, "RR_2_0"
        if mode == "rr_3_0":
            rr = 3.0
            tp = expected_entry + rr * sl_points if side == "Long" else expected_entry - rr * sl_points
            return tp, rr, "RR_3_0"
        return None, 0.0, "TIME_EOD"

    def on_bar(
        self,
        bar: Bar,
        expected_spread_pts: float,
        *,
        has_open_position: bool = False,
        daily_halted: bool = False,
    ) -> SignalEvent | SkippedEvent | None:
        """Process one closed M15 bar and return a signal, skip event, or None."""
        info = self._tracker.update(bar.ts_ms, bar.open, bar.high, bar.low, bar.close)
        local_min = info.local_min_of_day

        if self._cur_local_day_id is not None and info.local_day_id != self._cur_local_day_id:
            self._reset_day()
        self._cur_local_day_id = info.local_day_id

        # 1. Accumulate causal opening-range box bars at local cash open
        if self._spec.cash_open_min <= local_min < self._entry_start_min:
            if (
                (local_min - self._spec.cash_open_min) % _BAR_MINUTES == 0
                and local_min not in self._seen_box_mins
            ):
                self._seen_box_mins.add(local_min)
                self._box_bar_count += 1
                self._box_high = bar.high if self._box_high is None else max(self._box_high, bar.high)
                self._box_low = bar.low if self._box_low is None else min(self._box_low, bar.low)
            return None

        if local_min < self._entry_start_min:
            return None

        if local_min >= self._spec.entry_end_min:
            if not self._box_finalized:
                self._box_finalized = True
                self._box_valid = False
            return None

        # 2. Finalize box once on the first eligible entry-window bar
        if not self._box_finalized:
            box_skip = self._finalize_box(ts_ms=bar.ts_ms, local_day_id=info.local_day_id)
            if box_skip is not None:
                return box_skip

        if not self._box_valid or self._box_high is None or self._box_low is None:
            return None

        if info.is_eod_flat:
            return None

        # 3. Directional breakout trigger with immediate one-shot consumption per side
        side: Side | None = None
        if not self._long_consumed and bar.close > self._box_high:
            side = "Long"
            self._long_consumed = True
        elif not self._short_consumed and bar.close < self._box_low:
            side = "Short"
            self._short_consumed = True

        if side is None:
            return None

        # 4. Dimensionless SL anchor + buffer and expected entry with half-spread
        expected_entry = (
            bar.close + 0.5 * expected_spread_pts
            if side == "Long"
            else bar.close - 0.5 * expected_spread_pts
        )
        anchor = (
            self._box_mid
            if self._cfg.sl_anchor == "box_mid"
            else (self._box_low if side == "Long" else self._box_high)
        )
        sl_buf = self._cfg.sl_buffer_atr * self._box_atr
        sl_price = anchor - sl_buf if side == "Long" else anchor + sl_buf
        sl_points = expected_entry - sl_price if side == "Long" else sl_price - expected_entry

        if daily_halted:
            self._stats["skipped_daily_breaker"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=info.local_day_id,
                side=side,
                session_block=_SESSION_BLOCK,
                reason="DAILY_BREAKER",
                sl_points=sl_points,
            )

        if self._trades_today >= self._cfg.max_trades_per_day:
            self._stats["skipped_daily_cap"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=info.local_day_id,
                side=side,
                session_block=_SESSION_BLOCK,
                reason="DAILY_CAP",
                sl_points=sl_points,
            )

        if has_open_position:
            self._stats["skipped_breakout_consumed"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=info.local_day_id,
                side=side,
                session_block=_SESSION_BLOCK,
                reason="BREAKOUT_CONSUMED",
                sl_points=sl_points,
            )

        if not self._passes_context_filter(side, bar.close):
            self._stats["skipped_filter_misaligned"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=info.local_day_id,
                side=side,
                session_block=_SESSION_BLOCK,
                reason="TDO_MISALIGNED",
                sl_points=sl_points,
            )

        if sl_points <= 0.0 or sl_points < self._cfg.min_sl_atr * self._box_atr:
            self._stats["skipped_sl_too_tight"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=info.local_day_id,
                side=side,
                session_block=_SESSION_BLOCK,
                reason="SL_TOO_TIGHT",
                sl_points=sl_points,
            )

        if sl_points > self._cfg.max_sl_atr * self._box_atr:
            self._stats["skipped_sl_too_wide"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=info.local_day_id,
                side=side,
                session_block=_SESSION_BLOCK,
                reason="SL_TOO_WIDE",
                sl_points=sl_points,
            )

        tp_price, target_rr, target_kind = self._resolve_target(side, expected_entry, sl_points)
        self._trades_today += 1
        self._stats["signals"] += 1
        if side == "Long":
            self._stats["long_signals"] += 1
        else:
            self._stats["short_signals"] += 1

        return SignalEvent(
            ts_ms=bar.ts_ms,
            qt_day_id=info.local_day_id,
            side=side,
            grade="A+",
            risk_mult=1.0,
            session_block=_SESSION_BLOCK,
            quarter_90m=1,
            expected_entry_price=expected_entry,
            sl_price=sl_price,
            tp_price=tp_price,
            sl_points=sl_points,
            target_rr=target_rr,
            htf_reaction_kind=f"{self._cfg.symbol}_BOX_{self._cfg.box_bars}",
            target_kind=target_kind,
            trade_num_in_day=self._trades_today,
        )


def run_nonus_cash_open_backtest(
    bars: pd.DataFrame,
    cfg: NonUsCashOpenConfig,
    cost_cfg: CostConfig,
    *,
    starting_balance: float = 100_000.0,
) -> BacktestResult:
    """Run a causal BacktestSimulator for Non-US Cash Open v4 with local clock & spreads."""
    spec, _ = _resolve_and_validate(cfg)
    sim = BacktestSimulator(
        strategy_cfg=StrategyConfig(
            early_close_eod=False,
            macro_blackout_mode="none",
            base_risk_pct=cfg.base_risk_pct,
            max_trades_per_day=cfg.max_trades_per_day,
            daily_loss_breaker_pct=3.0,
            management_mode="set_and_forget",
        ),
        cost_cfg=cost_cfg,
        starting_balance=starting_balance,
        strategy_factory=lambda: NonUsCashOpenStrategy(cfg),
        management_mode="set_and_forget",
        base_risk_pct=cfg.base_risk_pct,
        daily_loss_breaker_pct=3.0,
        early_close_eod=False,
        allow_overnight=False,
        weekend_flat=False,
        local_clock_fn=make_local_clock_fn(spec),
        spread_fn=make_local_spread_fn(
            spec,
            cost_cfg.spread_ny_open,
            cost_cfg.spread_ny_am,
            stress_multiplier=1.0,
        ),
    )
    return sim.run(bars)
