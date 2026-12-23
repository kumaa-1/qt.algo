"""Sleeve B: QT-TDO-MR (Session-Sweep CISD Reclaim to True Open).

Strictly causal, pure price-action intraday mean-reversion strategy:
- Monitors completed QT session liquidity levels (PDH/PDL, ASIA, LONDON,
  NY_Q1, and NY_AM during NY PM) with immediate 1-shot consumption whenever
  a closed M15 bar wicks beyond a published level.
- Supports 1-bar rejection reclaims (`reclaim_window=1`) and 1-bar pending
  2-candle CISD reclaims (`reclaim_window=2`) across London (`02:00-05:30 NY`,
  optional via `session_scope="london_ny"`), NY AM (`09:00-12:00 NY`), and
  NY PM (`13:30-14:45 NY`) windows.
- Scales SL buffer and SL bounds 100% dimensionlessly off causal
  completed-QT-day `SessionTracker.daily_atr14()`.
- Supports fixed RR targets (`rr_1_5`, `rr_2_0`) or strict structural
  `tdo_or_rr` targets (TDO first, then nearest unconsumed opposing session
  level >= `min_rr`, capped at `max_tp_rr`, with ZERO fixed fallback).
- Enforces operational news-safe gating via `is_macro_entry_blocked` and
  threads all `QtTdoMrConfig` fields through `run_qt_tdo_mr_backtest`.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from quant_lab.config import CostConfig, QtTdoMrConfig, StrategyConfig
from quant_lab.engine.macro_calendar import VALID_MACRO_BLACKOUT_MODES, is_macro_entry_blocked
from quant_lab.engine.sessions import HTFLevel, SessionTracker, is_eod_flat_time
from quant_lab.engine.simulator import BacktestResult, BacktestSimulator
from quant_lab.strategies.base import (
    Bar,
    Side,
    SignalEvent,
    SignalSessionBlock,
    SkipReason,
    SkippedEvent,
)

_LONDON_START_MIN = 120  # 02:00 NY
_LONDON_END_MIN = 330  # 05:30 NY (last bar open 05:15)
_NY_AM_START_MIN = 540  # 09:00 NY
_NY_AM_END_MIN = 720  # 12:00 NY (last bar open 11:45)
_NY_PM_START_MIN = 810  # 13:30 NY
_NY_PM_END_MIN = 885  # 14:45 NY (last bar open 14:30)

_VALID_RECLAIM_WINDOWS = frozenset({1, 2})
_VALID_TDO_FILTERS = frozenset({"none", "discount_premium"})
_VALID_TARGET_MODES = frozenset({"rr_1_5", "rr_2_0", "tdo_or_rr"})
_VALID_SESSION_SCOPES = frozenset({"ny_only", "london_ny"})


@dataclass(slots=True)
class _PendingCisd:
    side: Side
    level_kind: str
    level_price: float
    sweep_bar_open: float
    sweep_bar_extreme: float
    sweep_bar_index: int


class QtTdoMrStrategy:
    """Strictly causal QT-TDO-MR session-sweep reclaim strategy on closed M15 bars."""

    def __init__(self, cfg: QtTdoMrConfig) -> None:
        if cfg.reclaim_window not in _VALID_RECLAIM_WINDOWS:
            raise ValueError(f"reclaim_window must be 1 or 2, got {cfg.reclaim_window!r}")
        if cfg.tdo_filter not in _VALID_TDO_FILTERS:
            raise ValueError(f"Unsupported tdo_filter: {cfg.tdo_filter!r}")
        if cfg.target_mode not in _VALID_TARGET_MODES:
            raise ValueError(f"Unsupported target_mode: {cfg.target_mode!r}")
        if cfg.session_scope not in _VALID_SESSION_SCOPES:
            raise ValueError(f"Unsupported session_scope: {cfg.session_scope!r}")
        if cfg.macro_blackout_mode not in VALID_MACRO_BLACKOUT_MODES:
            raise ValueError(f"Unsupported macro_blackout_mode: {cfg.macro_blackout_mode!r}")
        if cfg.sl_buffer_atr < 0.0:
            raise ValueError(f"sl_buffer_atr must be >= 0, got {cfg.sl_buffer_atr!r}")
        if cfg.min_sl_atr < 0.0 or cfg.max_sl_atr < cfg.min_sl_atr:
            raise ValueError(
                f"Invalid SL ATR bounds: min_sl_atr={cfg.min_sl_atr!r}, max_sl_atr={cfg.max_sl_atr!r}"
            )
        if cfg.min_rr <= 0.0 or cfg.max_tp_rr < cfg.min_rr:
            raise ValueError(
                f"Invalid RR bounds: min_rr={cfg.min_rr!r}, max_tp_rr={cfg.max_tp_rr!r}"
            )
        if cfg.max_trades_per_day < 1:
            raise ValueError(f"max_trades_per_day must be >= 1, got {cfg.max_trades_per_day!r}")

        self._cfg = cfg
        self._sessions = SessionTracker(early_close_eod=cfg.early_close_eod)

        self._bar_idx = -1
        self._cur_qt_day_id: int | None = None
        self._trades_today = 0
        self._london_trades_today = 0
        self._ny_trades_today = 0
        self._pending_cisd: _PendingCisd | None = None

        self._stats: dict[str, int] = {
            "signals": 0,
            "long_signals": 0,
            "short_signals": 0,
            "london_signals": 0,
            "ny_signals": 0,
            "reclaim_1b_signals": 0,
            "cisd_2b_signals": 0,
            "skipped_tdo_misaligned": 0,
            "skipped_sl_too_tight": 0,
            "skipped_sl_too_wide": 0,
            "skipped_rr_below_min": 0,
            "skipped_no_htf_target": 0,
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
        self._london_trades_today = 0
        self._ny_trades_today = 0
        self._pending_cisd = None

    def _classify_entry_session(self, ny_min_of_day: int) -> SignalSessionBlock | None:
        if (
            self._cfg.session_scope == "london_ny"
            and _LONDON_START_MIN <= ny_min_of_day < _LONDON_END_MIN
        ):
            return "LONDON"
        if _NY_AM_START_MIN <= ny_min_of_day < _NY_AM_END_MIN:
            return "NY_AM"
        if _NY_PM_START_MIN <= ny_min_of_day < _NY_PM_END_MIN:
            return "NY_PM"
        return None

    def _is_session_capped(self, sig_session: SignalSessionBlock) -> bool:
        if self._trades_today >= self._cfg.max_trades_per_day:
            return True
        if sig_session == "LONDON":
            return self._london_trades_today >= 1
        return self._ny_trades_today >= 1

    def _resolve_target(
        self,
        side: Side,
        expected_entry: float,
        sl_points: float,
        *,
        for_ny_pm: bool,
    ) -> tuple[float, float, str] | tuple[SkipReason, float | None]:
        mode = self._cfg.target_mode
        if mode == "rr_1_5":
            rr = 1.5
            tp = expected_entry + rr * sl_points if side == "Long" else expected_entry - rr * sl_points
            return tp, rr, "RR_1_5"
        if mode == "rr_2_0":
            rr = 2.0
            tp = expected_entry + rr * sl_points if side == "Long" else expected_entry - rr * sl_points
            return tp, rr, "RR_2_0"

        min_rr = self._cfg.min_rr
        max_tp_rr = self._cfg.max_tp_rr
        best_any_rr: float | None = None

        # 1. TDO has priority when in profit direction and >= min_rr (capped at max_tp_rr).
        tdo = self._sessions.tdo
        if tdo is not None:
            tdo_dist = tdo - expected_entry if side == "Long" else expected_entry - tdo
            if tdo_dist > 0.0:
                tdo_rr = tdo_dist / sl_points
                if tdo_rr >= min_rr:
                    target_rr = min(tdo_rr, max_tp_rr)
                    tp = (
                        expected_entry + target_rr * sl_points
                        if side == "Long"
                        else expected_entry - target_rr * sl_points
                    )
                    return tp, target_rr, "TDO"
                best_any_rr = tdo_rr

        # 2. Nearest unconsumed opposing completed session level >= min_rr (no fixed fallback).
        target_side = "HIGH" if side == "Long" else "LOW"
        best_lvl: HTFLevel | None = None
        best_lvl_rr: float | None = None
        for lvl in self._sessions.active_session_levels(for_ny_pm=for_ny_pm):
            if lvl.side != target_side or lvl.consumed:
                continue
            dist = (
                lvl.price - expected_entry if side == "Long" else expected_entry - lvl.price
            )
            if dist <= 0.0:
                continue
            rr = dist / sl_points
            if best_any_rr is None or rr > best_any_rr:
                best_any_rr = rr
            if rr >= min_rr and (best_lvl_rr is None or rr < best_lvl_rr):
                best_lvl = lvl
                best_lvl_rr = rr

        if best_lvl is not None and best_lvl_rr is not None:
            target_rr = min(best_lvl_rr, max_tp_rr)
            tp = (
                expected_entry + target_rr * sl_points
                if side == "Long"
                else expected_entry - target_rr * sl_points
            )
            return tp, target_rr, best_lvl.kind

        if best_any_rr is not None:
            return "RR_BELOW_MIN", best_any_rr
        return "NO_HTF_TARGET", None

    def _skip(
        self,
        *,
        bar: Bar,
        qt_day_id: int,
        side: Side,
        session_block: str,
        reason: SkipReason,
        stat_key: str,
        sl_points: float,
        best_rr: float | None = None,
    ) -> SkippedEvent:
        self._stats[stat_key] += 1
        return SkippedEvent(
            ts_ms=bar.ts_ms,
            qt_day_id=qt_day_id,
            side=side,
            session_block=session_block,
            reason=reason,
            sl_points=sl_points,
            best_rr=best_rr,
        )

    def on_bar(
        self,
        bar: Bar,
        expected_spread_pts: float,
        *,
        has_open_position: bool = False,
        daily_halted: bool = False,
    ) -> SignalEvent | SkippedEvent | None:
        """Process one closed M15 bar and return a signal, skip event, or None."""
        self._bar_idx += 1
        info = self._sessions.update(bar.ts_ms, bar.open, bar.high, bar.low, bar.close)
        ny_min_of_day = info.ny_hour * 60 + info.ny_minute

        if self._cur_qt_day_id is not None and info.qt_day_id != self._cur_qt_day_id:
            self._reset_day()
        self._cur_qt_day_id = info.qt_day_id

        # Pending CISD slots are valid for exactly one subsequent bar.
        pending_from_prev = self._pending_cisd
        self._pending_cisd = None

        # Consume every completed session level raided by this closed bar immediately.
        swept_highs: list[HTFLevel] = []
        swept_lows: list[HTFLevel] = []
        for lvl in self._sessions.active_session_levels(for_ny_pm=True):
            if lvl.side == "HIGH" and bar.high > lvl.price:
                lvl.consumed = True
                swept_highs.append(lvl)
            elif lvl.side == "LOW" and bar.low < lvl.price:
                lvl.consumed = True
                swept_lows.append(lvl)

        sig_session = self._classify_entry_session(ny_min_of_day)
        if sig_session is None:
            return None

        if is_eod_flat_time(
            info.ny_date,
            ny_min_of_day,
            early_close_eod=self._cfg.early_close_eod,
            normal_flat_min=self._cfg.eod_flat_min_ny,
        ):
            return None

        atr = self._sessions.daily_atr14()
        if atr is None or atr <= 0.0:
            return None

        # Determine primary swept side & level (most extreme on each side; whiplash follows body).
        top_high = max(swept_highs, key=lambda lvl: lvl.price) if swept_highs else None
        bot_low = min(swept_lows, key=lambda lvl: lvl.price) if swept_lows else None

        active_sweep: tuple[Side, HTFLevel] | None = None
        if top_high is not None and bot_low is not None:
            if bar.close < bar.open:
                active_sweep = ("Short", top_high)
            elif bar.close > bar.open:
                active_sweep = ("Long", bot_low)
        elif top_high is not None:
            active_sweep = ("Short", top_high)
        elif bot_low is not None:
            active_sweep = ("Long", bot_low)

        trigger: tuple[Side, float, str, bool] | None = None
        if active_sweep is not None:
            sw_side, sw_lvl = active_sweep
            if sw_side == "Short" and bar.close < sw_lvl.price and bar.close < bar.open:
                trigger = ("Short", bar.high, f"{sw_lvl.kind}_RECLAIM_1B", False)
            elif sw_side == "Long" and bar.close > sw_lvl.price and bar.close > bar.open:
                trigger = ("Long", bar.low, f"{sw_lvl.kind}_RECLAIM_1B", False)

        # If no immediate 1-bar reclaim fired, check any 1-bar pending 2-candle CISD from t-1.
        if (
            trigger is None
            and self._cfg.reclaim_window == 2
            and pending_from_prev is not None
            and pending_from_prev.sweep_bar_index + 1 == self._bar_idx
        ):
            if (
                pending_from_prev.side == "Short"
                and bar.close < pending_from_prev.level_price
                and bar.close < pending_from_prev.sweep_bar_open
            ):
                trigger = (
                    "Short",
                    max(pending_from_prev.sweep_bar_extreme, bar.high),
                    f"{pending_from_prev.level_kind}_CISD_2B",
                    True,
                )
            elif (
                pending_from_prev.side == "Long"
                and bar.close > pending_from_prev.level_price
                and bar.close > pending_from_prev.sweep_bar_open
            ):
                trigger = (
                    "Long",
                    min(pending_from_prev.sweep_bar_extreme, bar.low),
                    f"{pending_from_prev.level_kind}_CISD_2B",
                    True,
                )

        macro_blocked = is_macro_entry_blocked(
            self._cfg.macro_blackout_mode, info.ny_date, ny_min_of_day
        )

        # Arm a 1-bar pending CISD when an eligible sweep did not reclaim on this bar.
        if trigger is None:
            if (
                self._cfg.reclaim_window == 2
                and active_sweep is not None
                and not macro_blocked
                and not daily_halted
                and not has_open_position
                and not self._is_session_capped(sig_session)
            ):
                sw_side, sw_lvl = active_sweep
                self._pending_cisd = _PendingCisd(
                    side=sw_side,
                    level_kind=sw_lvl.kind,
                    level_price=sw_lvl.price,
                    sweep_bar_open=bar.open,
                    sweep_bar_extreme=bar.high if sw_side == "Short" else bar.low,
                    sweep_bar_index=self._bar_idx,
                )
            return None

        side, sweep_extreme, trigger_kind, is_cisd_2b = trigger
        expected_entry = (
            bar.close + 0.5 * expected_spread_pts
            if side == "Long"
            else bar.close - 0.5 * expected_spread_pts
        )
        sl_buf = self._cfg.sl_buffer_atr * atr
        sl_price = sweep_extreme - sl_buf if side == "Long" else sweep_extreme + sl_buf
        sl_points = expected_entry - sl_price if side == "Long" else sl_price - expected_entry

        if macro_blocked:
            return self._skip(
                bar=bar,
                qt_day_id=info.qt_day_id,
                side=side,
                session_block=sig_session,
                reason="MACRO_BLACKOUT",
                stat_key="skipped_macro_blackout",
                sl_points=sl_points,
            )

        if daily_halted:
            return self._skip(
                bar=bar,
                qt_day_id=info.qt_day_id,
                side=side,
                session_block=sig_session,
                reason="DAILY_BREAKER",
                stat_key="skipped_daily_breaker",
                sl_points=sl_points,
            )

        if self._is_session_capped(sig_session):
            return self._skip(
                bar=bar,
                qt_day_id=info.qt_day_id,
                side=side,
                session_block=sig_session,
                reason="DAILY_CAP",
                stat_key="skipped_daily_cap",
                sl_points=sl_points,
            )

        if has_open_position:
            return self._skip(
                bar=bar,
                qt_day_id=info.qt_day_id,
                side=side,
                session_block=sig_session,
                reason="BREAKOUT_CONSUMED",
                stat_key="skipped_breakout_consumed",
                sl_points=sl_points,
            )

        if self._cfg.tdo_filter == "discount_premium":
            tdo = self._sessions.tdo
            tdo_ok = tdo is not None and (
                expected_entry < tdo if side == "Long" else expected_entry > tdo
            )
            if not tdo_ok:
                return self._skip(
                    bar=bar,
                    qt_day_id=info.qt_day_id,
                    side=side,
                    session_block=sig_session,
                    reason="TDO_MISALIGNED",
                    stat_key="skipped_tdo_misaligned",
                    sl_points=sl_points,
                )

        if sl_points <= 0.0 or sl_points < self._cfg.min_sl_atr * atr:
            return self._skip(
                bar=bar,
                qt_day_id=info.qt_day_id,
                side=side,
                session_block=sig_session,
                reason="SL_TOO_TIGHT",
                stat_key="skipped_sl_too_tight",
                sl_points=sl_points,
            )

        if sl_points > self._cfg.max_sl_atr * atr:
            return self._skip(
                bar=bar,
                qt_day_id=info.qt_day_id,
                side=side,
                session_block=sig_session,
                reason="SL_TOO_WIDE",
                stat_key="skipped_sl_too_wide",
                sl_points=sl_points,
            )

        resolved = self._resolve_target(
            side,
            expected_entry,
            sl_points,
            for_ny_pm=(sig_session == "NY_PM"),
        )
        if len(resolved) == 2:
            skip_reason, best_rr = resolved
            stat_key = (
                "skipped_rr_below_min"
                if skip_reason == "RR_BELOW_MIN"
                else "skipped_no_htf_target"
            )
            return self._skip(
                bar=bar,
                qt_day_id=info.qt_day_id,
                side=side,
                session_block=sig_session,
                reason=skip_reason,
                stat_key=stat_key,
                sl_points=sl_points,
                best_rr=best_rr,
            )

        tp_price, target_rr, target_kind = resolved
        self._trades_today += 1
        if sig_session == "LONDON":
            self._london_trades_today += 1
            self._stats["london_signals"] += 1
        else:
            self._ny_trades_today += 1
            self._stats["ny_signals"] += 1
        self._stats["signals"] += 1
        if side == "Long":
            self._stats["long_signals"] += 1
        else:
            self._stats["short_signals"] += 1
        if is_cisd_2b:
            self._stats["cisd_2b_signals"] += 1
        else:
            self._stats["reclaim_1b_signals"] += 1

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
            htf_reaction_kind=trigger_kind,
            target_kind=target_kind,
            trade_num_in_day=self._trades_today,
        )


def run_qt_tdo_mr_backtest(
    bars: pd.DataFrame,
    cfg: QtTdoMrConfig,
    cost_cfg: CostConfig,
    *,
    starting_balance: float = 100_000.0,
) -> BacktestResult:
    """Run a causal BacktestSimulator for QT-TDO-MR with all QtTdoMrConfig fields wired."""
    sim = BacktestSimulator(
        strategy_cfg=StrategyConfig(
            early_close_eod=cfg.early_close_eod,
            macro_blackout_mode=cfg.macro_blackout_mode,
            base_risk_pct=cfg.base_risk_pct,
            max_trades_per_day=cfg.max_trades_per_day,
            min_rr=cfg.min_rr,
            max_tp_rr=cfg.max_tp_rr,
        ),
        cost_cfg=cost_cfg,
        starting_balance=starting_balance,
        strategy_factory=lambda: QtTdoMrStrategy(cfg),
        eod_flat_min_ny=cfg.eod_flat_min_ny,
        macro_blackout_mode=cfg.macro_blackout_mode,
        management_mode=cfg.management_mode,
        base_risk_pct=cfg.base_risk_pct,
        early_close_eod=cfg.early_close_eod,
    )
    return sim.run(bars)
