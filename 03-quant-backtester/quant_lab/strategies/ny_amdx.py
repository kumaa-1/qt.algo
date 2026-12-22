"""Canonical NY AMDX + Quarterly Theory strategy state machine.

Maintains 1:1 causal state-transition parity with the StrategyTune reference
implementation (`02-strategytune-algo/strategies/ny_amdx_strategy/index.ts`),
including Ruling 5 alignments:
- Two-sided interval overlap for H1 FVG taps
- `NY_MIDDAY` inclusion of `NY_AM_H`/`NY_AM_L` for `24h` liquidity consumption
- `ny_only` consumption mode excluding `NY_Q1` from both consumption and reaction
- Earliest-reaction SL wick anchor and `reaction_kind` with latest-reaction refresh
- Innermost un-inverted opposing LTF FVG lookup before `markInvertedFvgs`
- Directional leg consumption on every iFVG trigger (filled or skipped)
- Clearing both directional legs upon emitting a `SignalEvent`
"""

from collections import deque
from dataclasses import dataclass
from typing import Literal

from quant_lab.config import StrategyConfig
from quant_lab.engine.htf import HTFAggregator
from quant_lab.engine.sessions import HTFLevel, SessionTracker
from quant_lab.strategies.base import (
    Bar,
    SetupGrade,
    Side,
    SignalEvent,
    SignalSessionBlock,
    SkippedEvent,
)

_LTF_BAR_HISTORY = 5
_LTF_FVG_MAX_KEEP = 30


@dataclass(slots=True)
class _LtfFvg:
    direction: Literal["BULL", "BEAR"]
    low: float
    high: float
    completed_bar_idx: int
    inverted: bool = False


@dataclass(slots=True)
class _LegState:
    active: bool = False
    earliest_reaction_bar_idx: int = -1
    latest_reaction_bar_idx: int = -1
    extreme_wick: float = float("nan")
    reaction_kind: str = ""
    qt_day_id: int = -1

    def reset(self) -> None:
        self.active = False
        self.earliest_reaction_bar_idx = -1
        self.latest_reaction_bar_idx = -1
        self.extreme_wick = float("nan")
        self.reaction_kind = ""
        self.qt_day_id = -1


class NyAmdxStrategy:
    """Strictly causal NY AMDX strategy consuming closed LTF bars."""

    def __init__(self, cfg: StrategyConfig) -> None:
        if cfg.liquidity_consumption_mode not in ("24h", "ny_only"):
            raise ValueError(
                f"Unsupported liquidity_consumption_mode: {cfg.liquidity_consumption_mode!r}"
            )
        if cfg.sl_cap_mode not in ("fixed_pts", "pct_price", "atr_h1"):
            raise ValueError(f"Unsupported sl_cap_mode: {cfg.sl_cap_mode!r}")

        self._cfg = cfg
        self._sessions = SessionTracker()
        self._htf = HTFAggregator(cfg)

        self._bar_idx = -1
        self._cur_qt_day_id: int | None = None
        self._trades_today = 0

        self._recent_ltf_bars: deque[Bar] = deque(maxlen=_LTF_BAR_HISTORY)
        self._ltf_fvgs: deque[_LtfFvg] = deque(maxlen=_LTF_FVG_MAX_KEEP)
        self._long_leg = _LegState()
        self._short_leg = _LegState()

        self._stats: dict[str, int] = {
            "aplus_signals": 0,
            "b_signals": 0,
            "skipped_sl_too_wide": 0,
            "skipped_sl_too_tight": 0,
            "skipped_rr_below_min": 0,
            "skipped_no_target": 0,
            "skipped_daily_cap": 0,
            "skipped_daily_breaker": 0,
            "skipped_b_disabled": 0,
        }

    def stats(self) -> dict[str, int]:
        """Return a shallow copy of cumulative strategy signal and skip counters."""
        return dict(self._stats)

    def _find_innermost_inversion(
        self,
        direction: Literal["BULL", "BEAR"],
        leg: _LegState,
        close_price: float,
        lookback: int,
    ) -> _LtfFvg | None:
        for fvg in reversed(self._ltf_fvgs):
            if fvg.direction != direction or fvg.inverted:
                continue
            if fvg.completed_bar_idx >= self._bar_idx:
                continue
            if fvg.completed_bar_idx < leg.earliest_reaction_bar_idx - 2:
                continue
            if self._bar_idx - fvg.completed_bar_idx > lookback:
                continue
            if direction == "BEAR" and close_price > fvg.high:
                return fvg
            if direction == "BULL" and close_price < fvg.low:
                return fvg
        return None

    def _mark_inverted_fvgs(self, close_price: float) -> None:
        for fvg in self._ltf_fvgs:
            if fvg.inverted or fvg.completed_bar_idx >= self._bar_idx:
                continue
            if fvg.direction == "BEAR" and close_price > fvg.high:
                fvg.inverted = True
            elif fvg.direction == "BULL" and close_price < fvg.low:
                fvg.inverted = True

    def _resolve_sl_cap(self, expected_entry: float) -> float:
        mode = self._cfg.sl_cap_mode
        if mode == "pct_price":
            return expected_entry * self._cfg.sl_cap_pct
        if mode == "atr_h1":
            atr = self._htf.atr14_h1()
            base = atr if atr is not None else self._cfg.max_sl_points
            return base * self._cfg.sl_cap_atr_mult
        return self._cfg.max_sl_points

    def _collect_targets(
        self,
        side: Side,
        expected_entry: float,
        pool: list[HTFLevel],
    ) -> list[tuple[float, str]]:
        targets: list[tuple[float, str]] = []
        if side == "Long":
            for lvl in pool:
                if lvl.side == "HIGH" and not lvl.consumed and lvl.high > expected_entry:
                    targets.append((lvl.high, lvl.kind))
                elif lvl.side == "BEAR_ZONE" and not lvl.mitigated and lvl.low > expected_entry:
                    targets.append((lvl.low, lvl.kind))
        else:
            for lvl in pool:
                if lvl.side == "LOW" and not lvl.consumed and lvl.low < expected_entry:
                    targets.append((lvl.low, lvl.kind))
                elif lvl.side == "BULL_ZONE" and not lvl.mitigated and lvl.high < expected_entry:
                    targets.append((lvl.high, lvl.kind))
        targets.sort(key=lambda item: abs(item[0] - expected_entry))
        return targets

    def _update_ltf_fvgs(self, bar: Bar) -> None:
        self._recent_ltf_bars.append(bar)
        if len(self._recent_ltf_bars) < 3:
            return
        b3 = self._recent_ltf_bars[-3]
        b1 = self._recent_ltf_bars[-1]
        if b3.low > b1.high and (b3.low - b1.high) >= self._cfg.min_ltf_fvg_pts:
            self._ltf_fvgs.append(
                _LtfFvg(
                    direction="BEAR",
                    low=b1.high,
                    high=b3.low,
                    completed_bar_idx=self._bar_idx,
                )
            )
        if b3.high < b1.low and (b1.low - b3.high) >= self._cfg.min_ltf_fvg_pts:
            self._ltf_fvgs.append(
                _LtfFvg(
                    direction="BULL",
                    low=b3.high,
                    high=b1.low,
                    completed_bar_idx=self._bar_idx,
                )
            )

    def on_bar(
        self,
        bar: Bar,
        expected_spread_pts: float,
        *,
        has_open_position: bool = False,
        daily_halted: bool = False,
    ) -> SignalEvent | SkippedEvent | None:
        """Process one closed LTF bar and return a signal, skip event, or None."""
        self._bar_idx += 1

        # 1. Always update session and HTF trackers on every closed bar
        info = self._sessions.update(bar.ts_ms, bar.open, bar.high, bar.low, bar.close)
        self._htf.update(bar.ts_ms, bar.open, bar.high, bar.low, bar.close)

        if self._cur_qt_day_id is not None and info.qt_day_id != self._cur_qt_day_id:
            self._trades_today = 0
            self._long_leg.reset()
            self._short_leg.reset()
        self._cur_qt_day_id = info.qt_day_id

        # 2. Expire stale directional legs and extend active manipulation wicks
        reaction_lookback = self._cfg.reaction_lookback_bars
        if self._long_leg.active:
            if self._bar_idx - self._long_leg.latest_reaction_bar_idx > reaction_lookback:
                self._long_leg.reset()
            elif bar.low < self._long_leg.extreme_wick:
                self._long_leg.extreme_wick = bar.low
        if self._short_leg.active:
            if self._bar_idx - self._short_leg.latest_reaction_bar_idx > reaction_lookback:
                self._short_leg.reset()
            elif bar.high > self._short_leg.extreme_wick:
                self._short_leg.extreme_wick = bar.high

        # 3. Rule 2 & Ruling 5: HTF reaction detection & liquidity consumption
        pool: list[HTFLevel] = [
            *self._sessions.active_session_levels(
                for_ny_pm=info.session_block in ("NY_MIDDAY", "NY_PM")
            ),
            *self._htf.active_swings(),
            *self._htf.active_h1_fvgs(),
        ]

        in_ny_session = info.session_block in ("NY_AM", "NY_PM")
        is_24h = self._cfg.liquidity_consumption_mode == "24h"
        in_reaction_window = (
            (in_ny_session or info.session_block == "NY_Q1") if is_24h else in_ny_session
        )
        consume_allowed = is_24h or in_ny_session

        bull_kind: str | None = None
        bear_kind: str | None = None
        for lvl in pool:
            if lvl.side == "LOW":
                if bar.low < lvl.low:
                    if consume_allowed:
                        lvl.consumed = True
                    if in_reaction_window and bull_kind is None:
                        bull_kind = lvl.kind
            elif lvl.side == "HIGH":
                if bar.high > lvl.high:
                    if consume_allowed:
                        lvl.consumed = True
                    if in_reaction_window and bear_kind is None:
                        bear_kind = lvl.kind
            elif lvl.side == "BULL_ZONE":
                if (
                    in_reaction_window
                    and bar.low <= lvl.high
                    and bar.high >= lvl.low
                    and bull_kind is None
                ):
                    bull_kind = lvl.kind
            elif lvl.side == "BEAR_ZONE":
                if (
                    in_reaction_window
                    and bar.high >= lvl.low
                    and bar.low <= lvl.high
                    and bear_kind is None
                ):
                    bear_kind = lvl.kind

        if bull_kind is not None:
            if not self._long_leg.active:
                self._long_leg.active = True
                self._long_leg.earliest_reaction_bar_idx = self._bar_idx
                self._long_leg.latest_reaction_bar_idx = self._bar_idx
                self._long_leg.extreme_wick = bar.low
                self._long_leg.reaction_kind = bull_kind
                self._long_leg.qt_day_id = info.qt_day_id
            else:
                self._long_leg.latest_reaction_bar_idx = self._bar_idx
                if bar.low < self._long_leg.extreme_wick:
                    self._long_leg.extreme_wick = bar.low

        if bear_kind is not None:
            if not self._short_leg.active:
                self._short_leg.active = True
                self._short_leg.earliest_reaction_bar_idx = self._bar_idx
                self._short_leg.latest_reaction_bar_idx = self._bar_idx
                self._short_leg.extreme_wick = bar.high
                self._short_leg.reaction_kind = bear_kind
                self._short_leg.qt_day_id = info.qt_day_id
            else:
                self._short_leg.latest_reaction_bar_idx = self._bar_idx
                if bar.high > self._short_leg.extreme_wick:
                    self._short_leg.extreme_wick = bar.high

        # 4. Rule 1 window check & Rule 4 innermost opposing iFVG trigger
        event: SignalEvent | SkippedEvent | None = None
        in_entry_window = (info.session_block == "NY_AM" and self._cfg.trade_ny_am) or (
            info.session_block == "NY_PM" and self._cfg.trade_ny_pm
        )

        if in_entry_window and not has_open_position:
            fvg_lookback = self._cfg.manipulation_fvg_lookback_bars
            long_inv = (
                self._find_innermost_inversion("BEAR", self._long_leg, bar.close, fvg_lookback)
                if self._long_leg.active
                else None
            )
            short_inv = (
                self._find_innermost_inversion("BULL", self._short_leg, bar.close, fvg_lookback)
                if self._short_leg.active
                else None
            )

            chosen_side: Side | None = None
            if long_inv is not None and short_inv is not None:
                chosen_side = (
                    "Short"
                    if self._short_leg.latest_reaction_bar_idx
                    > self._long_leg.latest_reaction_bar_idx
                    else "Long"
                )
            elif long_inv is not None:
                chosen_side = "Long"
            elif short_inv is not None:
                chosen_side = "Short"

            if chosen_side is not None:
                leg = self._long_leg if chosen_side == "Long" else self._short_leg
                extreme_wick = leg.extreme_wick
                reaction_kind = leg.reaction_kind
                # Consume directional leg on any iFVG trigger (filled or skipped)
                leg.reset()

                event = self._evaluate_candidate(
                    bar=bar,
                    expected_spread_pts=expected_spread_pts,
                    chosen_side=chosen_side,
                    extreme_wick=extreme_wick,
                    reaction_kind=reaction_kind,
                    qt_day_id=info.qt_day_id,
                    session_block=info.session_block,
                    quarter_90m=info.quarter_90m,
                    daily_halted=daily_halted,
                    pool=pool,
                )

        # 5. Mark LTF FVGs inverted even outside entry windows or while in position
        self._mark_inverted_fvgs(bar.close)

        # 6. Record closed bar and detect new 3-bar LTF FVGs
        self._update_ltf_fvgs(bar)

        return event

    def _evaluate_candidate(
        self,
        *,
        bar: Bar,
        expected_spread_pts: float,
        chosen_side: Side,
        extreme_wick: float,
        reaction_kind: str,
        qt_day_id: int,
        session_block: str,
        quarter_90m: int,
        daily_halted: bool,
        pool: list[HTFLevel],
    ) -> SignalEvent | SkippedEvent:
        expected_entry = (
            bar.close + expected_spread_pts * 0.5
            if chosen_side == "Long"
            else bar.close - expected_spread_pts * 0.5
        )
        sl_price = (
            extreme_wick - self._cfg.sl_buffer_pts
            if chosen_side == "Long"
            else extreme_wick + self._cfg.sl_buffer_pts
        )
        sl_points = (
            expected_entry - sl_price if chosen_side == "Long" else sl_price - expected_entry
        )
        sl_cap = self._resolve_sl_cap(expected_entry)

        if daily_halted:
            self._stats["skipped_daily_breaker"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=qt_day_id,
                side=chosen_side,
                session_block=session_block,
                reason="DAILY_BREAKER",
                sl_points=sl_points,
            )
        if self._trades_today >= self._cfg.max_trades_per_day:
            self._stats["skipped_daily_cap"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=qt_day_id,
                side=chosen_side,
                session_block=session_block,
                reason="DAILY_CAP",
                sl_points=sl_points,
            )
        if sl_points < self._cfg.min_sl_points:
            self._stats["skipped_sl_too_tight"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=qt_day_id,
                side=chosen_side,
                session_block=session_block,
                reason="SL_TOO_TIGHT",
                sl_points=sl_points,
            )
        if sl_points > sl_cap:
            self._stats["skipped_sl_too_wide"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=qt_day_id,
                side=chosen_side,
                session_block=session_block,
                reason="SL_TOO_WIDE",
                sl_points=sl_points,
            )

        targets = self._collect_targets(chosen_side, expected_entry, pool)
        if not targets:
            self._stats["skipped_no_target"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=qt_day_id,
                side=chosen_side,
                session_block=session_block,
                reason="NO_HTF_TARGET",
                sl_points=sl_points,
            )

        tp_price: float | None = None
        target_kind = ""
        target_rr = 0.0
        best_rr = 0.0
        for price, kind in targets:
            rr = abs(price - expected_entry) / sl_points
            if rr > best_rr:
                best_rr = rr
            if rr >= self._cfg.min_rr:
                tp_price = price
                target_kind = kind
                target_rr = rr
                break

        if tp_price is None:
            self._stats["skipped_rr_below_min"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=qt_day_id,
                side=chosen_side,
                session_block=session_block,
                reason="RR_BELOW_MIN",
                sl_points=sl_points,
                best_rr=best_rr,
            )

        tdo = self._sessions.tdo
        tdo_pass = tdo is not None and (
            expected_entry < tdo if chosen_side == "Long" else expected_entry > tdo
        )
        if not tdo_pass and not self._cfg.trade_b_setups:
            self._stats["skipped_b_disabled"] += 1
            return SkippedEvent(
                ts_ms=bar.ts_ms,
                qt_day_id=qt_day_id,
                side=chosen_side,
                session_block=session_block,
                reason="B_DISABLED",
                sl_points=sl_points,
                best_rr=target_rr,
            )

        grade: SetupGrade = "A+" if tdo_pass else "B"
        risk_mult = 1.0 if tdo_pass else self._cfg.b_setup_risk_mult
        self._trades_today += 1
        self._long_leg.reset()
        self._short_leg.reset()

        if grade == "A+":
            self._stats["aplus_signals"] += 1
        else:
            self._stats["b_signals"] += 1

        sig_session: SignalSessionBlock = "NY_PM" if session_block == "NY_PM" else "NY_AM"
        return SignalEvent(
            ts_ms=bar.ts_ms,
            qt_day_id=qt_day_id,
            side=chosen_side,
            grade=grade,
            risk_mult=risk_mult,
            session_block=sig_session,
            quarter_90m=quarter_90m,
            expected_entry_price=expected_entry,
            sl_price=sl_price,
            tp_price=tp_price,
            sl_points=sl_points,
            target_rr=target_rr,
            htf_reaction_kind=reaction_kind,
            target_kind=target_kind,
            trade_num_in_day=self._trades_today,
        )
