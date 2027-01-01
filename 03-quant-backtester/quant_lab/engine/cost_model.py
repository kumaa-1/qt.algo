"""Point-denominated NAS100 transaction-cost model and StrategyTune fill overlay."""

from collections.abc import Callable
from dataclasses import replace
from typing import Literal

from quant_lab.config import CostConfig
from quant_lab.engine.sessions import get_us_eastern_offset, qt_day_id_from_ts_ms
from quant_lab.strategies.base import TradeRecord

ExitKind = Literal["SL", "TP", "EOD_FLAT", "MACRO_FLAT"]


def _ny_hour_minute(ts_ms: int) -> tuple[int, int]:
    ts_sec = ts_ms // 1000
    offset = get_us_eastern_offset(ts_sec)
    ny_sec_in_day = (ts_sec + offset * 3600) % 86400
    return ny_sec_in_day // 3600, (ny_sec_in_day % 3600) // 60


class CostModel:
    """Dynamic NY-session spread, commission, and slippage model in index points."""

    def __init__(
        self,
        cfg: CostConfig,
        *,
        spread_fn: Callable[[int, int], float] | None = None,
    ) -> None:
        if cfg.stress_multiplier < 0.0:
            raise ValueError(f"stress_multiplier must be >= 0, got {cfg.stress_multiplier}")
        self.cfg = cfg
        self._spread_fn = spread_fn

    def _base_spread_at(self, ny_hour: int, ny_minute: int) -> float:
        if self._spread_fn is not None:
            return float(self._spread_fn(ny_hour, ny_minute))
        ny_min = ny_hour * 60 + ny_minute
        if 0 <= ny_min < 360 and self.cfg.spread_london is not None:  # 00:00 <= NY < 06:00
            return self.cfg.spread_london
        if 565 <= ny_min < 585:  # 09:25 <= NY < 09:45
            return self.cfg.spread_ny_open
        if 450 <= ny_min < 720:  # 07:30 <= NY < 12:00
            return self.cfg.spread_ny_am
        if 810 <= ny_min < 960:  # 13:30 <= NY < 16:00
            return self.cfg.spread_ny_pm
        return self.cfg.spread_ny_am

    def spread_at(self, ny_hour: int, ny_minute: int) -> float:
        """Return stressed bid/ask spread in index points for the given NY wall-clock time."""
        return self._base_spread_at(ny_hour, ny_minute) * self.cfg.stress_multiplier

    def entry_slippage_pts(self) -> float:
        """Return adverse market-entry slippage in index points."""
        return self.cfg.slippage_per_side_pts * self.cfg.stress_multiplier

    def exit_slippage_pts(self, exit_reason: ExitKind) -> float:
        """Return adverse exit slippage in points (0.0 for resting TP limit orders)."""
        if exit_reason == "TP":
            return 0.0
        return self.cfg.slippage_per_side_pts * self.cfg.stress_multiplier

    def commission_rt_pts(self) -> float:
        """Return round-trip commission equivalent in index points."""
        return self.cfg.commission_rt_pts * self.cfg.stress_multiplier

    def swap_pts(self, entry_price: float, nights_held: int) -> float:
        """Return conservative overnight financing cost in price units for held QT nights."""
        if self.cfg.swap_bps_per_night <= 0.0 or nights_held <= 0 or entry_price <= 0.0:
            return 0.0
        return (
            entry_price
            * (self.cfg.swap_bps_per_night / 10_000.0)
            * float(nights_held)
            * self.cfg.stress_multiplier
        )

    def apply_cost_overlay_to_trades(
        self,
        trades: list[TradeRecord],
        *,
        include_spread: bool = False,
    ) -> list[TradeRecord]:
        """Layer commission, slippage, and optional incremental spread onto imported fills.

        StrategyTune exports already include 1x recorded bid/ask spread, so
        ``include_spread=False`` is the default overlay. When ``include_spread=True``,
        an incremental ``max(0.0, stress_multiplier - 1.0)`` multiple of the session
        spread (half at entry, half at exit) is added so ``1.0x`` adds ``0.0x``,
        ``1.5x`` adds ``0.5x``, and ``2.0x`` adds ``1.0x`` extra spread.
        """
        spread_factor = max(0.0, self.cfg.stress_multiplier - 1.0)
        if self._spread_fn is not None and include_spread and spread_factor > 0.0:
            raise ValueError(
                "apply_cost_overlay_to_trades with spread_fn requires NY-clock fallback "
                "to be disabled; pass include_spread=False or omit spread_fn"
            )

        adjusted: list[TradeRecord] = []
        for trade in trades:
            exit_kind: ExitKind = (
                "TP"
                if trade.exit_reason == "TP"
                else "SL"
                if trade.exit_reason == "SL"
                else "EOD_FLAT"
            )
            extra_pts = (
                self.entry_slippage_pts()
                + self.exit_slippage_pts(exit_kind)
                + self.commission_rt_pts()
            )
            if self.cfg.swap_bps_per_night > 0.0:
                nights_held = max(
                    0, qt_day_id_from_ts_ms(trade.exit_ts_ms) - int(trade.qt_day_id)
                )
                extra_pts += self.swap_pts(trade.entry_price, nights_held)
            if include_spread and spread_factor > 0.0:
                en_h, en_m = _ny_hour_minute(trade.entry_ts_ms)
                ex_h, ex_m = _ny_hour_minute(trade.exit_ts_ms)
                base_rt_spread = 0.5 * (
                    self._base_spread_at(en_h, en_m) + self._base_spread_at(ex_h, ex_m)
                )
                extra_pts += base_rt_spread * spread_factor

            if trade.sl_points > 0.0 and trade.risk_usd > 0.0:
                units = trade.risk_usd / trade.sl_points
                cost_usd = extra_pts * units
                new_pnl_usd = trade.pnl_usd - cost_usd
                new_realized_r = new_pnl_usd / trade.risk_usd
            else:
                new_pnl_usd = trade.pnl_usd
                new_realized_r = trade.realized_r

            adjusted.append(
                replace(
                    trade,
                    costs_pts=trade.costs_pts + extra_pts,
                    pnl_usd=new_pnl_usd,
                    realized_r=new_realized_r,
                )
            )
        return adjusted
