"""Sleeve A: QT-Q1X (NY Cash-Open Q1 Range Expansion).

Strictly causal, pure price-action intraday breakout strategy:
- Builds the NY cash-open Q1 accumulation box from 09:30 NY (`box_bars=1`)
  or 09:30 + 09:45 NY (`box_bars=2`).
- Scales box compression gates, SL buffer, and SL bounds 100% dimensionlessly
  off causal completed-QT-day `SessionTracker.daily_atr14()`.
- Immediately consumes the breakout direction on the first eligible-window
  close outside the box, even if that candidate is rejected by risk, TDO,
  position, breaker, or macro blackout filters.
- Enforces operational news-safe gating via `is_macro_entry_blocked` and
  threads all `QtQ1xConfig` fields through `run_qt_q1x_backtest`.
"""

from __future__ import annotations

import math

import pandas as pd

from quant_lab.config import CostConfig, QtQ1xConfig, StrategyConfig
from quant_lab.engine.macro_calendar import VALID_MACRO_BLACKOUT_MODES, is_macro_entry_blocked
from quant_lab.engine.sessions import SessionTracker, is_eod_flat_time
from quant_lab.engine.simulator import BacktestResult, BacktestSimulator
from quant_lab.strategies.base import (
    Bar,
    Side,
    SignalEvent,
    SignalSessionBlock,
    SkippedEvent,
)

_BOX_OPEN_START_MIN = 570  # 09:30 NY
_BAR_MINUTES = 15
_VALID_BOX_BARS = frozenset({1, 2})
_VALID_TDO_FILTERS = frozenset({"none", "with_tdo"})
_VALID_SL_ANCHORS = frozenset({"box_opposite", "box_mid"})
_VALID_EXIT_MODES = frozenset({"rr_1_5", "rr_2_0", "time_eod"})


class QtQ1xStrategy:
    """Strictly causal QT-Q1X opening-range breakout strategy on closed M15 bars."""

    def __init__(self, cfg: QtQ1xConfig) -> None:
        if cfg.box_bars not in _VALID_BOX_BARS:
            raise ValueError(f"box_bars must be 1 or 2, got {cfg.box_bars!r}")
        if cfg.tdo_filter not in _VALID_TDO_FILTERS:
            raise ValueError(f"Unsupported tdo_filter: {cfg.tdo_filter!r}")
        if cfg.sl_anchor not in _VALID_SL_ANCHORS:
            raise ValueError(f"Unsupported sl_anchor: {cfg.sl_anchor!r}")
        if cfg.exit_mode not in _VALID_EXIT_MODES:
            raise ValueError(f"Unsupported exit_mode: {cfg.exit_mode!r}")
        if cfg.macro_blackout_mode not in VALID_MACRO_BLACKOUT_MODES:
            raise ValueError(f"Unsupported macro_blackout_mode: {cfg.macro_blackout_mode!r}")
        if cfg.min_box_atr < 0.0 or cfg.max_box_atr < cfg.min_box_atr:
            raise ValueError(
                f"Invalid box ATR bounds: min_box_atr={cfg.min_box_atr!r}, max_box_atr={cfg.max_box_atr!r}"
            )
        if cfg.sl_buffer_atr < 0.0:
            raise ValueError(f"sl_buffer_atr must be >= 0, got {cfg.sl_buffer_atr!r}")
        if cfg.min_sl_atr < 0.0 or cfg.max_sl_atr < cfg.min_sl_atr:
            raise ValueError(
                f"Invalid SL ATR bounds: min_sl_atr={cfg.min_sl_atr!r}, max_sl_atr={cfg.max_sl_atr!r}"
            )
        if cfg.max_trades_per_day < 1:
            raise ValueError(f"max_trades_per_day must be >= 1, got {cfg.max_trades_per_day!r}")
        if cfg.target_rr_override is not None:
            if not math.isfinite(cfg.target_rr_override) or cfg.target_rr_override <= 0.0:
                raise ValueError(
                    f"target_rr_override must be finite and > 0, got {cfg.target_rr_override!r}"
                )

        entry_start_min = _BOX_OPEN_START_MIN + _BAR_MINUTES * cfg.box_bars
        if cfg.entry_end_min_ny <= entry_start_min:
            raise ValueError(
                f"entry_end_min_ny ({cfg.entry_end_min_ny}) must be > entry_start_min ({entry_start_min})"
            )

        self._cfg = cfg
        self._entry_start_min = entry_start_min
        self._sessions = SessionTracker(early_close_eod=cfg.early_close_eod)

        self._cur_qt_day_id: int | None = None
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
            "skipped_tdo_misaligned": 0,
            "skipped_sl_too_tight": 0,
            "skipped_sl_too_wide": 0,
            "skipped_macro_blackout": 0,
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

    def _finalize_box(
        self,
        *,
        ts_ms: int,
        qt_day_id: int,
        session_block: str,
    ) -> SkippedEvent | None:
        self._box_finalized = True
        if (
            self._box_bar_count != self._cfg.box_bars
            or self._box_high is None
            or self._box_low is None
        ):
            self._box_valid = False
            return None

        atr = self._sessions.daily_atr14()
        if atr is None or atr <= 0.0:
            self._box_valid = False
            return None

        q1_range = self._box_high - self._box_low
        ratio = q1_range / atr
        if ratio < self._cfg.min_box_atr or ratio > self._cfg.max_box_atr:
            self._box_valid = False
            self._stats["skipped_box_out_of_range"] += 1
            return SkippedEvent(
                ts_ms=ts_ms,
                qt_day_id=qt_day_id,
                side="Long",
                session_block=session_block,
                reason="BOX_OUT_OF_RANGE",
                sl_points=0.0,
            )

        self._box_mid = 0.5 * (self._box_high + self._box_low)
        self._box_atr = atr
        self._box_valid = True
        return None

    def _resolve_target(
        self,
        side: Side,
        expected_entry: float,
        sl_points: float,
    ) -> tuple[float | None, float, str]:
        if self._cfg.target_rr_override is not None:
            rr = float(self._cfg.target_rr_override)
            tp = expected_entry + rr * sl_points if side == "Long" else expected_entry - rr * sl_points
            return tp, rr, f"RR_{rr:.2f}"
        mode = self._cfg.exit_mode
        if mode == "rr_1_5":
            rr = 1.5
            tp = expected_entry + rr * sl_points if side == "Long" else expected_entry - rr * sl_points
            return tp, rr, "RR_1_5"
        if mode == "rr_2_0":
            rr = 2.0
            tp = expected_entry + rr * sl_points if side == "Long" else expected_entry - rr * sl_points
            return tp, rr, "RR_2_0"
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
        info = self._sessions.update(bar.ts_ms, bar.open, bar.high, bar.low, bar.close)
        ny_min_of_day = info.ny_hour * 60 + info.ny_minute

        if self._cur_qt_day_id is not None and info.qt_day_id != self._cur_qt_day_id:
            self._reset_day()
        self._cur_qt_day_id = info.qt_day_id

        # 1. Accumulate causal Q1 box bars (09:30, and 09:45 when box_bars == 2)
        if _BOX_OPEN_START_MIN <= ny_min_of_day < self._entry_start_min:
            if (
                (ny_min_of_day - _BOX_OPEN_START_MIN) % _BAR_MINUTES == 0
                and ny_min_of_day not in self._seen_box_mins
            ):
                self._seen_box_mins.add(ny_min_of_day)
                self._box_bar_count += 1
                self._box_high = bar.high if self._box_high is None else max(self._box_high, bar.high)
                self._box_low = bar.low if self._box_low is None else min(self._box_low, bar.low)
            return None

        # QT days roll over at 18:00 NY (1080); evening Asia bars precede the next day's Q1 box.
        if ny_min_of_day >= 1080 or ny_min_of_day < self._entry_start_min:
            return None

        if ny_min_of_day >= self._cfg.entry_end_min_ny:
            if not self._box_finalized:
                self._box_finalized = True
                self._box_valid = False
            return None

        # 2. Finalize box once on the first eligible entry-window bar
        if not self._box_finalized:
            box_skip = self._finalize_box(
                ts_ms=bar.ts_ms,
                qt_day_id=info.qt_day_id,
                session_block=info.session_block,
            )
            if box_skip is not None:
                return box_skip

        if not self._box_valid or self._box_high is None or self._box_low is None:
            return None

        eod_flat = is_eod_flat_time(
            info.ny_date,
            ny_min_of_day,
            early_close_eod=self._cfg.early_close_eod,
            normal_flat_min=self._cfg.eod_flat_min_ny,
        )
        if eod_flat:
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

        # 4. Compute expected entry, dimensionless SL anchor + buffer, and risk filters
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

        if is_macro_entry_blocked(self._cfg.macro_blackout_mode, info.ny_date, ny_min_of_day):
            self._stats["skipped_macro_blackout"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=info.qt_day_id,
                side=side,
                session_block=info.session_block,
                reason="MACRO_BLACKOUT",
                sl_points=sl_points,
            )

        if daily_halted:
            self._stats["skipped_daily_breaker"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=info.qt_day_id,
                side=side,
                session_block=info.session_block,
                reason="DAILY_BREAKER",
                sl_points=sl_points,
            )

        if self._trades_today >= self._cfg.max_trades_per_day:
            self._stats["skipped_daily_cap"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=info.qt_day_id,
                side=side,
                session_block=info.session_block,
                reason="DAILY_CAP",
                sl_points=sl_points,
            )

        if has_open_position:
            self._stats["skipped_breakout_consumed"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=info.qt_day_id,
                side=side,
                session_block=info.session_block,
                reason="BREAKOUT_CONSUMED",
                sl_points=sl_points,
            )

        if self._cfg.tdo_filter == "with_tdo":
            tdo = self._sessions.tdo
            tdo_ok = tdo is not None and (
                bar.close > tdo if side == "Long" else bar.close < tdo
            )
            if not tdo_ok:
                self._stats["skipped_tdo_misaligned"] += 1
                return SkippedEvent(
                    ts_ms=bar.ts_ms,
                    qt_day_id=info.qt_day_id,
                    side=side,
                    session_block=info.session_block,
                    reason="TDO_MISALIGNED",
                    sl_points=sl_points,
                )

        if sl_points <= 0.0 or sl_points < self._cfg.min_sl_atr * self._box_atr:
            self._stats["skipped_sl_too_tight"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=info.qt_day_id,
                side=side,
                session_block=info.session_block,
                reason="SL_TOO_TIGHT",
                sl_points=sl_points,
            )

        if sl_points > self._cfg.max_sl_atr * self._box_atr:
            self._stats["skipped_sl_too_wide"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=info.qt_day_id,
                side=side,
                session_block=info.session_block,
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

        sig_session: SignalSessionBlock = "NY_PM" if info.session_block == "NY_PM" else "NY_AM"
        return SignalEvent(
            ts_ms=bar.ts_ms,
            qt_day_id=info.qt_day_id,
            side=side,
            grade="A+",
            risk_mult=1.0,
            session_block=sig_session,
            quarter_90m=info.quarter_90m,
            expected_entry_price=expected_entry,
            sl_price=sl_price,
            tp_price=tp_price,
            sl_points=sl_points,
            target_rr=target_rr,
            htf_reaction_kind=f"Q1_BOX_{self._cfg.box_bars}",
            target_kind=target_kind,
            trade_num_in_day=self._trades_today,
        )


def run_qt_q1x_backtest(
    bars: pd.DataFrame,
    cfg: QtQ1xConfig,
    cost_cfg: CostConfig,
    *,
    starting_balance: float = 100_000.0,
) -> BacktestResult:
    """Run a causal BacktestSimulator for QT-Q1X with all QtQ1xConfig fields wired."""
    sim = BacktestSimulator(
        strategy_cfg=StrategyConfig(
            early_close_eod=cfg.early_close_eod,
            macro_blackout_mode=cfg.macro_blackout_mode,
            base_risk_pct=cfg.base_risk_pct,
            max_trades_per_day=cfg.max_trades_per_day,
        ),
        cost_cfg=cost_cfg,
        starting_balance=starting_balance,
        strategy_factory=lambda: QtQ1xStrategy(cfg),
        eod_flat_min_ny=cfg.eod_flat_min_ny,
        macro_blackout_mode=cfg.macro_blackout_mode,
        management_mode=cfg.management_mode,
        base_risk_pct=cfg.base_risk_pct,
        early_close_eod=cfg.early_close_eod,
    )
    return sim.run(bars)
