"""Causal H1/H4 bar aggregator, H1 FVG pool, fractal swing pools, and H1 ATR(14)."""

from dataclasses import dataclass
from typing import Literal

from quant_lab.config import StrategyConfig
from quant_lab.engine.sessions import HTFLevel, get_us_eastern_offset


@dataclass(slots=True)
class _Bar:
    open: float
    high: float
    low: float
    close: float


def _detect_swings(
    bars: list[_Bar],
    k: int,
    high_kind: Literal["H1_SWING_H", "H4_SWING_H"],
    low_kind: Literal["H1_SWING_L", "H4_SWING_L"],
    commit_ts_ms: int,
) -> list[HTFLevel]:
    if len(bars) < 2 * k + 1:
        return []
    idx = len(bars) - 1 - k
    pivot = bars[idx]
    left = bars[idx - k : idx]
    right = bars[idx + 1 : idx + k + 1]

    found: list[HTFLevel] = []
    if all(pivot.high > b.high for b in left) and all(pivot.high > b.high for b in right):
        found.append(
            HTFLevel(
                level_id=f"{high_kind}_{idx}",
                kind=high_kind,
                side="HIGH",
                low=pivot.high,
                high=pivot.high,
                created_ts_ms=commit_ts_ms,
            )
        )
    if all(pivot.low < b.low for b in left) and all(pivot.low < b.low for b in right):
        found.append(
            HTFLevel(
                level_id=f"{low_kind}_{idx}",
                kind=low_kind,
                side="LOW",
                low=pivot.low,
                high=pivot.low,
                created_ts_ms=commit_ts_ms,
            )
        )
    return found


class HTFAggregator:
    """Strictly causal H1 and H4 aggregator with zero look-ahead."""

    def __init__(self, cfg: StrategyConfig) -> None:
        if cfg.fractal_k < 1:
            raise ValueError(f"fractal_k must be >= 1, got {cfg.fractal_k}")
        if cfg.fvg_mitigation_mode not in ("close_through", "ce_50"):
            raise ValueError(f"Unsupported fvg_mitigation_mode: {cfg.fvg_mitigation_mode!r}")
        if cfg.htf_close_timing not in ("next_bucket", "bar_close"):
            raise ValueError(f"Unsupported htf_close_timing: {cfg.htf_close_timing!r}")

        self._cfg = cfg
        self._bar_sec = max(60, int(cfg.timeframe_minutes) * 60)
        self._last_ts_ms: int | None = None

        self._h1_bucket: int | None = None
        self._cur_h1: _Bar | None = None
        self._h1_bars: list[_Bar] = []
        self._h1_fvgs: list[HTFLevel] = []
        self._h1_swings: list[HTFLevel] = []

        self._h4_bucket: int | None = None
        self._cur_h4: _Bar | None = None
        self._h4_bars: list[_Bar] = []
        self._h4_swings: list[HTFLevel] = []

        self._prev_h1_close: float | None = None
        self._tr_count: int = 0
        self._tr_seed_sum: float = 0.0
        self._atr14_h1: float | None = None

    def update(
        self,
        ts_ms: int,
        open_: float,
        high: float,
        low: float,
        close: float,
        *,
        min_h1_fvg_pts: float | None = None,
    ) -> None:
        if self._last_ts_ms is not None and ts_ms < self._last_ts_ms:
            raise ValueError(f"Timestamps must be non-decreasing: {ts_ms} < {self._last_ts_ms}")
        self._last_ts_ms = ts_ms

        eff_min_h1_fvg = (
            float(min_h1_fvg_pts) if min_h1_fvg_pts is not None else float(self._cfg.min_h1_fvg_pts)
        )
        bar_close_mode = self._cfg.htf_close_timing == "bar_close"
        ts_sec = ts_ms // 1000
        h1_bucket = ts_sec // 3600
        if self._h1_bucket is None or self._cur_h1 is None:
            self._h1_bucket = h1_bucket
            self._cur_h1 = _Bar(open_, high, low, close)
        elif h1_bucket != self._h1_bucket:
            closed_h1 = self._cur_h1
            self._h1_bucket = h1_bucket
            self._cur_h1 = _Bar(open_, high, low, close)
            self._on_h1_close(closed_h1, ts_ms, eff_min_h1_fvg)
        else:
            if high > self._cur_h1.high:
                self._cur_h1.high = high
            if low < self._cur_h1.low:
                self._cur_h1.low = low
            self._cur_h1.close = close

        if bar_close_mode and self._cur_h1 is not None and (ts_sec % 3600) + self._bar_sec >= 3600:
            closed_h1 = self._cur_h1
            self._h1_bucket = None
            self._cur_h1 = None
            self._on_h1_close(closed_h1, ts_ms + self._bar_sec * 1000, eff_min_h1_fvg)

        shifted_sec = ts_sec + get_us_eastern_offset(ts_sec) * 3600 + 21600
        h4_bucket = shifted_sec // 14400
        if self._h4_bucket is None or self._cur_h4 is None:
            self._h4_bucket = h4_bucket
            self._cur_h4 = _Bar(open_, high, low, close)
        elif h4_bucket != self._h4_bucket:
            closed_h4 = self._cur_h4
            self._h4_bucket = h4_bucket
            self._cur_h4 = _Bar(open_, high, low, close)
            self._on_h4_close(closed_h4, ts_ms)
        else:
            if high > self._cur_h4.high:
                self._cur_h4.high = high
            if low < self._cur_h4.low:
                self._cur_h4.low = low
            self._cur_h4.close = close

        if (
            bar_close_mode
            and self._cur_h4 is not None
            and (shifted_sec % 14400) + self._bar_sec >= 14400
        ):
            closed_h4 = self._cur_h4
            self._h4_bucket = None
            self._cur_h4 = None
            self._on_h4_close(closed_h4, ts_ms + self._bar_sec * 1000)

    def _is_fvg_mitigated(self, fvg: HTFLevel, bar: _Bar) -> bool:
        if fvg.mitigated:
            return True
        if self._cfg.fvg_mitigation_mode == "close_through":
            if fvg.side == "BULL_ZONE":
                return bar.close < fvg.low
            return bar.close > fvg.high
        ce = (fvg.low + fvg.high) * 0.5
        if fvg.side == "BULL_ZONE":
            return bar.low <= ce
        return bar.high >= ce

    def _update_atr14_h1(self, bar: _Bar) -> None:
        if self._prev_h1_close is None:
            tr = bar.high - bar.low
        else:
            tr = max(
                bar.high - bar.low,
                abs(bar.high - self._prev_h1_close),
                abs(bar.low - self._prev_h1_close),
            )
        self._prev_h1_close = bar.close
        self._tr_count += 1
        if self._tr_count < 14:
            self._tr_seed_sum += tr
        elif self._tr_count == 14:
            self._tr_seed_sum += tr
            self._atr14_h1 = self._tr_seed_sum / 14.0
        else:
            assert self._atr14_h1 is not None
            self._atr14_h1 = (self._atr14_h1 * 13.0 + tr) / 14.0

    def _on_h1_close(self, bar: _Bar, commit_ts_ms: int, min_h1_fvg_pts: float) -> None:
        self._h1_bars.append(bar)

        next_fvgs: list[HTFLevel] = []
        for fvg in self._h1_fvgs:
            fvg.age_bars += 1
            if fvg.age_bars > self._cfg.h1_fvg_max_age:
                continue
            if self._is_fvg_mitigated(fvg, bar):
                fvg.mitigated = True
                continue
            next_fvgs.append(fvg)
        self._h1_fvgs = next_fvgs

        next_swings: list[HTFLevel] = []
        for swing in self._h1_swings:
            swing.age_bars += 1
            if swing.age_bars > self._cfg.h1_swing_max_age or swing.consumed:
                continue
            next_swings.append(swing)
        self._h1_swings = next_swings

        if len(self._h1_bars) >= 3:
            b3 = self._h1_bars[-3]
            b1 = self._h1_bars[-1]
            idx = len(self._h1_bars) - 1
            if b3.high < b1.low and (b1.low - b3.high) >= min_h1_fvg_pts:
                self._h1_fvgs.append(
                    HTFLevel(
                        level_id=f"H1_FVG_BULL_{idx}",
                        kind="H1_FVG_BULL",
                        side="BULL_ZONE",
                        low=b3.high,
                        high=b1.low,
                        created_ts_ms=commit_ts_ms,
                    )
                )
            if b3.low > b1.high and (b3.low - b1.high) >= min_h1_fvg_pts:
                self._h1_fvgs.append(
                    HTFLevel(
                        level_id=f"H1_FVG_BEAR_{idx}",
                        kind="H1_FVG_BEAR",
                        side="BEAR_ZONE",
                        low=b1.high,
                        high=b3.low,
                        created_ts_ms=commit_ts_ms,
                    )
                )

        self._h1_swings.extend(
            _detect_swings(
                self._h1_bars,
                self._cfg.fractal_k,
                "H1_SWING_H",
                "H1_SWING_L",
                commit_ts_ms,
            )
        )
        self._update_atr14_h1(bar)

    def _on_h4_close(self, bar: _Bar, commit_ts_ms: int) -> None:
        self._h4_bars.append(bar)

        next_swings: list[HTFLevel] = []
        for swing in self._h4_swings:
            swing.age_bars += 1
            if swing.age_bars > self._cfg.h4_swing_max_age or swing.consumed:
                continue
            next_swings.append(swing)
        self._h4_swings = next_swings

        # Explicit spec rule: H4 detects fractal swings only, never H4 FVGs.
        self._h4_swings.extend(
            _detect_swings(
                self._h4_bars,
                self._cfg.fractal_k,
                "H4_SWING_H",
                "H4_SWING_L",
                commit_ts_ms,
            )
        )

    def active_h1_fvgs(self) -> list[HTFLevel]:
        """Return active, unmitigated mutable H1 FVG levels."""
        return [lvl for lvl in self._h1_fvgs if not lvl.mitigated]

    def active_swings(self) -> list[HTFLevel]:
        """Return active, non-consumed mutable H1 and H4 fractal swing levels."""
        return [
            *[lvl for lvl in self._h1_swings if not lvl.consumed],
            *[lvl for lvl in self._h4_swings if not lvl.consumed],
        ]

    def atr14_h1(self) -> float | None:
        """Return Wilder ATR(14) over closed H1 bars, or None until 14 bars close."""
        return self._atr14_h1

    def h1_bars_count(self) -> int:
        """Return count of closed H1 bars committed so far."""
        return len(self._h1_bars)

    def h4_bars_count(self) -> int:
        """Return count of closed H4 bars committed so far."""
        return len(self._h4_bars)
