"""QT-FX-Swing v3: pure price-action multi-day breakout and trend strategy.

Strictly causal, zero lagging indicators, zero static pip/price constants:
- Tracks completed NY quarterly trading days (18:00 NY rollover) and discards
  short stub days (fewer than ``min_completed_day_bars`` H1 bars, notably the
  Sunday 17:00 NY 1-bar FX open stub) before committing ranges or updating
  Wilder ``Daily ATR(14)``.
- Tracks the True Week Open (``TWO``) on QT week rollover (Sunday 18:00 NY)
  and the True Day Open (``TDO``) on the first bar with ``ny_min < 1080``.
- Triggers N-completed-day high/low breakout closes scaled dimensionlessly off
  causal completed-QT-day Wilder ``Daily ATR(14)`` (``sl_atr_mult``,
  ``max_chase_atr``, ``trail_buf_atr``, ``trail_atr_mult``).
- Exposes a causal next-bar ``update_trailing_stop`` hook supporting
  ``trail_2d_hl``, ``trail_3d_hl``, and ``trail_atr_1_5`` (Chandelier), plus
  fixed-RR targets via ``rr_3_0`` or ``target_rr_override``.
"""

from __future__ import annotations

from collections import deque
import math

import pandas as pd

from quant_lab.config import CostConfig, QtFxSwingConfig, StrategyConfig
from quant_lab.engine.macro_calendar import VALID_MACRO_BLACKOUT_MODES, is_macro_entry_blocked
from quant_lab.engine.sessions import (
    civil_from_days,
    get_us_eastern_offset,
    qt_day_id_from_ts_ms,
    qt_week_id_from_qt_day,
)
from quant_lab.engine.simulator import BacktestResult, BacktestSimulator
from quant_lab.strategies.base import (
    Bar,
    Side,
    SignalEvent,
    SignalSessionBlock,
    SkippedEvent,
)

_VALID_OPEN_FILTERS = frozenset({"none", "with_two", "with_tdo"})
_VALID_EXIT_MODES = frozenset({"trail_2d_hl", "trail_3d_hl", "trail_atr_1_5", "rr_3_0"})
_VALID_ENTRY_SESSIONS = frozenset({"london_ny", "all_24h"})
_ATR_PERIOD = 14


def _is_positive_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _is_positive_finite(value: float) -> bool:
    return not isinstance(value, bool) and math.isfinite(value) and value > 0.0


def _is_nonneg_finite(value: float) -> bool:
    return not isinstance(value, bool) and math.isfinite(value) and value >= 0.0


class QtFxSwingStrategy:
    """Strictly causal QT-FX-Swing v3 multi-day breakout strategy on closed H1 bars."""

    def __init__(self, cfg: QtFxSwingConfig) -> None:
        if not _is_positive_int(cfg.lookback_days):
            raise ValueError(f"lookback_days must be int >= 1, got {cfg.lookback_days!r}")
        if cfg.open_filter not in _VALID_OPEN_FILTERS:
            raise ValueError(f"Unsupported open_filter: {cfg.open_filter!r}")
        if cfg.exit_mode not in _VALID_EXIT_MODES:
            raise ValueError(f"Unsupported exit_mode: {cfg.exit_mode!r}")
        if cfg.entry_session_filter not in _VALID_ENTRY_SESSIONS:
            raise ValueError(f"Unsupported entry_session_filter: {cfg.entry_session_filter!r}")
        if not _is_positive_int(cfg.min_completed_day_bars):
            raise ValueError(
                f"min_completed_day_bars must be int >= 1, got {cfg.min_completed_day_bars!r}"
            )
        if not _is_positive_int(cfg.max_trades_per_day):
            raise ValueError(f"max_trades_per_day must be int >= 1, got {cfg.max_trades_per_day!r}")
        if cfg.macro_blackout_mode not in VALID_MACRO_BLACKOUT_MODES:
            raise ValueError(f"Unsupported macro_blackout_mode: {cfg.macro_blackout_mode!r}")
        if not _is_positive_finite(cfg.sl_atr_mult):
            raise ValueError(f"sl_atr_mult must be finite > 0, got {cfg.sl_atr_mult!r}")
        if not _is_positive_finite(cfg.max_chase_atr):
            raise ValueError(f"max_chase_atr must be finite > 0, got {cfg.max_chase_atr!r}")
        if not _is_positive_finite(cfg.trail_atr_mult):
            raise ValueError(f"trail_atr_mult must be finite > 0, got {cfg.trail_atr_mult!r}")
        if not _is_positive_finite(cfg.base_risk_pct):
            raise ValueError(f"base_risk_pct must be finite > 0, got {cfg.base_risk_pct!r}")
        if not _is_nonneg_finite(cfg.trail_buf_atr):
            raise ValueError(f"trail_buf_atr must be finite >= 0, got {cfg.trail_buf_atr!r}")
        if cfg.target_rr_override is not None and not _is_positive_finite(cfg.target_rr_override):
            raise ValueError(
                f"target_rr_override must be finite > 0, got {cfg.target_rr_override!r}"
            )

        self._cfg = cfg
        self._cur_qt_day_id: int | None = None
        self._cur_qt_week_id: int | None = None

        self._completed_days: deque[tuple[float, float, float]] = deque()
        self._cur_day_high: float | None = None
        self._cur_day_low: float | None = None
        self._cur_day_close: float | None = None
        self._cur_day_bar_count = 0

        self._prev_day_close: float | None = None
        self._d1_tr_count = 0
        self._d1_tr_seed_sum = 0.0
        self._atr14_d1: float | None = None

        self._two: float | None = None
        self._tdo: float | None = None
        self._trades_today = 0

        self._pos_max_high: float | None = None
        self._pos_min_low: float | None = None

        self._stats: dict[str, int] = {
            "signals": 0,
            "long_signals": 0,
            "short_signals": 0,
            "discarded_stub_days": 0,
            "skipped_macro_blackout": 0,
            "skipped_daily_breaker": 0,
            "skipped_daily_cap": 0,
            "skipped_tdo_misaligned": 0,
            "skipped_chase_guard": 0,
        }

    def stats(self) -> dict[str, int]:
        """Return a shallow copy of cumulative signal, stub, and skip counters."""
        return dict(self._stats)

    def daily_atr14(self) -> float | None:
        """Return strictly causal completed-QT-day Wilder Daily ATR(14) (mean during 1..13d warmup)."""
        if self._atr14_d1 is not None:
            return self._atr14_d1
        if self._d1_tr_count > 0:
            return self._d1_tr_seed_sum / float(self._d1_tr_count)
        return None

    def _roll_day(self) -> None:
        if (
            self._cur_day_bar_count >= self._cfg.min_completed_day_bars
            and self._cur_day_high is not None
            and self._cur_day_low is not None
            and self._cur_day_close is not None
        ):
            self._completed_days.append(
                (self._cur_day_high, self._cur_day_low, self._cur_day_close)
            )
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
        elif self._cur_day_bar_count > 0:
            self._stats["discarded_stub_days"] += 1

        self._cur_day_high = None
        self._cur_day_low = None
        self._cur_day_close = None
        self._cur_day_bar_count = 0
        self._tdo = None
        self._trades_today = 0

    def _resolve_target(
        self,
        side: Side,
        expected_entry: float,
        sl_points: float,
    ) -> tuple[float | None, float, str]:
        if self._cfg.target_rr_override is not None:
            rr = float(self._cfg.target_rr_override)
            tp = (
                expected_entry + rr * sl_points
                if side == "Long"
                else expected_entry - rr * sl_points
            )
            return tp, rr, f"RR_{rr:.2f}"
        if self._cfg.exit_mode == "rr_3_0":
            rr = 3.0
            tp = (
                expected_entry + rr * sl_points
                if side == "Long"
                else expected_entry - rr * sl_points
            )
            return tp, rr, "RR_3_0"
        return None, 0.0, self._cfg.exit_mode.upper()

    def on_bar(
        self,
        bar: Bar,
        expected_spread_pts: float,
        *,
        has_open_position: bool = False,
        daily_halted: bool = False,
    ) -> SignalEvent | SkippedEvent | None:
        """Process one closed H1 bar and return a signal, skip event, or None."""
        ts_sec = bar.ts_ms // 1000
        offset = get_us_eastern_offset(ts_sec)
        ny_sec = ts_sec + offset * 3600
        ny_days = ny_sec // 86400
        ny_dow = (ny_days + 3) % 7  # Mon=0 .. Fri=4 .. Sat=5 .. Sun=6
        ny_min = (ny_sec % 86400) // 60
        y, m, d = civil_from_days(ny_days)
        ny_date = f"{y:04d}-{m:02d}-{d:02d}"
        qt_day_id = qt_day_id_from_ts_ms(bar.ts_ms)
        qt_week_id = qt_week_id_from_qt_day(qt_day_id)

        if self._cur_qt_day_id is not None and qt_day_id != self._cur_qt_day_id:
            self._roll_day()
        self._cur_qt_day_id = qt_day_id

        if self._cur_qt_week_id is None or qt_week_id != self._cur_qt_week_id:
            self._two = bar.open
            self._cur_qt_week_id = qt_week_id

        if ny_min < 1080 and self._tdo is None:
            self._tdo = bar.open

        if self._cur_day_high is None or bar.high > self._cur_day_high:
            self._cur_day_high = bar.high
        if self._cur_day_low is None or bar.low < self._cur_day_low:
            self._cur_day_low = bar.low
        self._cur_day_close = bar.close
        self._cur_day_bar_count += 1

        if not has_open_position:
            self._pos_max_high = None
            self._pos_min_low = None
        else:
            return None

        if len(self._completed_days) < self._cfg.lookback_days:
            return None
        atr = self._atr14_d1
        if atr is None or atr <= 0.0:
            return None

        # Always block daily FX rollover (16:00-19:00 NY), Friday >= 14:00 NY, and Saturday.
        if (960 <= ny_min < 1140) or (ny_dow == 4 and ny_min >= 840) or ny_dow == 5:
            return None
        if self._cfg.entry_session_filter == "london_ny" and not (120 <= ny_min < 900):
            return None

        lookback = list(self._completed_days)[-self._cfg.lookback_days :]
        level_high = max(day[0] for day in lookback)
        level_low = min(day[1] for day in lookback)

        if bar.close > level_high:
            side: Side = "Long"
            chase_dist = bar.close - level_high
        elif bar.close < level_low:
            side = "Short"
            chase_dist = level_low - bar.close
        else:
            return None

        session_block: SignalSessionBlock = (
            "LONDON" if ny_min < 360 else "NY_AM" if ny_min < 720 else "NY_PM"
        )
        sl_points = self._cfg.sl_atr_mult * atr

        if is_macro_entry_blocked(self._cfg.macro_blackout_mode, ny_date, ny_min):
            self._stats["skipped_macro_blackout"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=qt_day_id,
                side=side,
                session_block=session_block,
                reason="MACRO_BLACKOUT",
                sl_points=sl_points,
            )

        if daily_halted:
            self._stats["skipped_daily_breaker"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=qt_day_id,
                side=side,
                session_block=session_block,
                reason="DAILY_BREAKER",
                sl_points=sl_points,
            )

        if self._trades_today >= self._cfg.max_trades_per_day:
            self._stats["skipped_daily_cap"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=qt_day_id,
                side=side,
                session_block=session_block,
                reason="DAILY_CAP",
                sl_points=sl_points,
            )

        if self._cfg.open_filter == "with_two":
            open_ok = self._two is not None and (
                bar.close > self._two if side == "Long" else bar.close < self._two
            )
            if not open_ok:
                self._stats["skipped_tdo_misaligned"] += 1
                return SkippedEvent(
                    ts_ms=bar.ts_ms,
                    qt_day_id=qt_day_id,
                    side=side,
                    session_block=session_block,
                    reason="TDO_MISALIGNED",
                    sl_points=sl_points,
                )
        elif self._cfg.open_filter == "with_tdo":
            open_ok = self._tdo is not None and (
                bar.close > self._tdo if side == "Long" else bar.close < self._tdo
            )
            if not open_ok:
                self._stats["skipped_tdo_misaligned"] += 1
                return SkippedEvent(
                    ts_ms=bar.ts_ms,
                    qt_day_id=qt_day_id,
                    side=side,
                    session_block=session_block,
                    reason="TDO_MISALIGNED",
                    sl_points=sl_points,
                )

        if chase_dist > self._cfg.max_chase_atr * atr:
            self._stats["skipped_chase_guard"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=qt_day_id,
                side=side,
                session_block=session_block,
                reason="BOX_OUT_OF_RANGE",
                sl_points=sl_points,
            )

        expected_entry = (
            bar.close + 0.5 * expected_spread_pts
            if side == "Long"
            else bar.close - 0.5 * expected_spread_pts
        )
        sl_price = (
            expected_entry - sl_points if side == "Long" else expected_entry + sl_points
        )
        tp_price, target_rr, target_kind = self._resolve_target(side, expected_entry, sl_points)
        quarter_90m = (((ny_sec + 21600) % 21600) // 5400) + 1

        self._trades_today += 1
        self._stats["signals"] += 1
        if side == "Long":
            self._stats["long_signals"] += 1
        else:
            self._stats["short_signals"] += 1

        return SignalEvent(
            ts_ms=bar.ts_ms,
            qt_day_id=qt_day_id,
            side=side,
            grade="A+",
            risk_mult=1.0,
            session_block=session_block,
            quarter_90m=quarter_90m,
            expected_entry_price=expected_entry,
            sl_price=sl_price,
            tp_price=tp_price,
            sl_points=sl_points,
            target_rr=target_rr,
            htf_reaction_kind=f"SWING_{self._cfg.lookback_days}D",
            target_kind=target_kind,
            trade_num_in_day=self._trades_today,
        )

    def update_trailing_stop(
        self,
        bar: Bar,
        pos_side: Side,
        entry_price: float,
        current_sl: float,
        initial_sl: float,
    ) -> float | None:
        """Compute strictly monotonic, non-crossing next-bar trailing stop candidate."""
        del initial_sl
        if self._cfg.target_rr_override is not None or self._cfg.exit_mode == "rr_3_0":
            return None
        atr = self._atr14_d1
        if atr is None or atr <= 0.0:
            return None

        if self._cfg.exit_mode in ("trail_2d_hl", "trail_3d_hl"):
            n_days = 2 if self._cfg.exit_mode == "trail_2d_hl" else 3
            if len(self._completed_days) < n_days:
                return None
            window = list(self._completed_days)[-n_days:]
            buf = self._cfg.trail_buf_atr * atr
            if pos_side == "Long":
                cand_sl = min(day[1] for day in window) - buf
                return cand_sl if cand_sl > current_sl and cand_sl < bar.close else None
            cand_sl = max(day[0] for day in window) + buf
            return cand_sl if cand_sl < current_sl and cand_sl > bar.close else None

        # Chandelier trailing stop ("trail_atr_1_5")
        if pos_side == "Long":
            base = entry_price if self._pos_max_high is None else self._pos_max_high
            self._pos_max_high = max(base, bar.high)
            cand_sl = self._pos_max_high - self._cfg.trail_atr_mult * atr
            return cand_sl if cand_sl > current_sl and cand_sl < bar.close else None

        base = entry_price if self._pos_min_low is None else self._pos_min_low
        self._pos_min_low = min(base, bar.low)
        cand_sl = self._pos_min_low + self._cfg.trail_atr_mult * atr
        return cand_sl if cand_sl < current_sl and cand_sl > bar.close else None


def run_qt_fx_swing_backtest(
    bars: pd.DataFrame,
    cfg: QtFxSwingConfig,
    cost_cfg: CostConfig,
    *,
    starting_balance: float = 100_000.0,
) -> BacktestResult:
    """Run a causal multi-day BacktestSimulator for QT-FX-Swing v3."""
    sim = BacktestSimulator(
        strategy_cfg=StrategyConfig(
            macro_blackout_mode=cfg.macro_blackout_mode,
            base_risk_pct=cfg.base_risk_pct,
            max_trades_per_day=cfg.max_trades_per_day,
            management_mode="set_and_forget",
            daily_loss_breaker_pct=3.0,
        ),
        cost_cfg=cost_cfg,
        starting_balance=starting_balance,
        strategy_factory=lambda: QtFxSwingStrategy(cfg),
        macro_blackout_mode=cfg.macro_blackout_mode,
        management_mode="set_and_forget",
        base_risk_pct=cfg.base_risk_pct,
        daily_loss_breaker_pct=3.0,
        allow_overnight=True,
        weekend_flat=cfg.weekend_flat,
    )
    return sim.run(bars)
