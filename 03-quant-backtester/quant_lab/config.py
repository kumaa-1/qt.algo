"""Canonical strategy, transaction-cost, and prop-firm configuration dataclasses."""

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class StrategyConfig:
    timeframe_minutes: int = 15
    max_sl_points: float = 50.0
    min_sl_points: float = 5.0
    sl_buffer_pts: float = 1.0
    sl_cap_mode: Literal["fixed_pts", "pct_price", "pct_price_capped", "atr_h1", "atr_d1"] = (
        "fixed_pts"
    )
    sl_cap_pct: float = 0.002
    sl_cap_atr_mult: float = 1.5
    sl_cap_d1_atr_mult: float = 0.20
    scale_mode: Literal["fixed_pts", "daily_atr", "pct_price"] = "fixed_pts"
    sl_buffer_atr_mult: float = 0.005
    min_sl_atr_mult: float = 0.025
    min_h1_fvg_atr_mult: float = 0.010
    min_ltf_fvg_atr_mult: float = 0.005
    sl_buffer_pct: float = 0.0001
    min_sl_pct: float = 0.0004
    min_h1_fvg_pct: float = 0.00015
    min_ltf_fvg_pct: float = 0.000075
    htf_close_timing: Literal["next_bucket", "bar_close"] = "next_bucket"
    early_close_eod: bool = True
    min_rr: float = 3.0
    max_tp_rr: float = 0.0
    base_risk_pct: float = 0.5
    b_setup_risk_mult: float = 0.5
    max_trades_per_day: int = 2
    reaction_lookback_bars: int = 8
    manipulation_fvg_lookback_bars: int = 12
    min_h1_fvg_pts: float = 2.0
    min_ltf_fvg_pts: float = 1.0
    h1_fvg_max_age: int = 72
    h1_swing_max_age: int = 120
    h4_swing_max_age: int = 60
    fractal_k: int = 1
    fvg_mitigation_mode: Literal["close_through", "ce_50"] = "close_through"
    liquidity_consumption_mode: Literal["24h", "ny_only"] = "24h"
    trade_ny_am: bool = True
    trade_ny_pm: bool = True
    trade_b_setups: bool = True
    daily_loss_breaker_pct: float = 3.0
    management_mode: Literal["set_and_forget", "be_1r", "be_1_5r", "partial_2r_be"] = (
        "set_and_forget"
    )
    ny_am_entry_start_min: int = 450
    ny_pm_entry_end_min: int = 930
    macro_blackout_mode: Literal["none", "window_flat", "session_block", "full_day"] = "none"
    reaction_source_mode: Literal[
        "all", "no_swings", "sessions_h1fvg", "sessions_only", "core_qt"
    ] = "all"


@dataclass(frozen=True)
class CostConfig:
    spread_ny_am: float = 1.5
    spread_ny_open: float = 2.5
    spread_ny_pm: float = 1.2
    commission_rt_pts: float = 0.5
    slippage_per_side_pts: float = 0.5
    stress_multiplier: float = 1.0


@dataclass(frozen=True)
class PropConfig:
    starting_balance: float = 100_000.0
    daily_dd_pct: float = 4.0
    static_max_dd_pct: float = 8.0
    p1_target_pct: float = 8.0
    p2_target_pct: float = 5.0
    funded_trailing_dd_pct: float = 6.0
    funded_horizon_days: int = 126
    n_simulations: int = 10_000
    seed: int = 42
