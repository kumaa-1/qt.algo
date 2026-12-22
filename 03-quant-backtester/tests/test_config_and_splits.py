from dataclasses import FrozenInstanceError

import pytest

from quant_lab.config import CostConfig, PropConfig, StrategyConfig
from quant_lab.validation.data_splits import (
    OOSLockError,
    assert_range_allowed,
    get_split_range,
)


def test_default_configs_match_spec() -> None:
    s = StrategyConfig()
    assert s.timeframe_minutes == 15
    assert s.max_sl_points == 50.0
    assert s.min_sl_points == 5.0
    assert s.sl_buffer_pts == 1.0
    assert s.sl_cap_mode == "fixed_pts"
    assert s.sl_cap_pct == 0.002
    assert s.sl_cap_atr_mult == 1.5
    assert s.min_rr == 3.0
    assert s.max_tp_rr == 0.0
    assert s.base_risk_pct == 0.5
    assert s.b_setup_risk_mult == 0.5
    assert s.max_trades_per_day == 2
    assert s.reaction_lookback_bars == 8
    assert s.manipulation_fvg_lookback_bars == 12
    assert s.min_h1_fvg_pts == 2.0
    assert s.min_ltf_fvg_pts == 1.0
    assert s.h1_fvg_max_age == 72
    assert s.h1_swing_max_age == 120
    assert s.h4_swing_max_age == 60
    assert s.fractal_k == 1
    assert s.fvg_mitigation_mode == "close_through"
    assert s.liquidity_consumption_mode == "24h"
    assert s.trade_ny_am is True
    assert s.trade_ny_pm is True
    assert s.trade_b_setups is True
    assert s.daily_loss_breaker_pct == 3.0
    assert s.management_mode == "set_and_forget"
    assert s.ny_am_entry_start_min == 450
    assert s.ny_pm_entry_end_min == 930
    assert s.macro_blackout_mode == "none"
    assert s.reaction_source_mode == "all"

    c = CostConfig()
    assert c.spread_ny_am == 1.5
    assert c.spread_ny_open == 2.5
    assert c.spread_ny_pm == 1.2
    assert c.commission_rt_pts == 0.5
    assert c.slippage_per_side_pts == 0.5
    assert c.stress_multiplier == 1.0

    p = PropConfig()
    assert p.starting_balance == 100_000.0
    assert p.daily_dd_pct == 4.0
    assert p.static_max_dd_pct == 8.0
    assert p.p1_target_pct == 8.0
    assert p.p2_target_pct == 5.0
    assert p.funded_trailing_dd_pct == 6.0
    assert p.funded_horizon_days == 126
    assert p.n_simulations == 10_000
    assert p.seed == 42

    with pytest.raises(FrozenInstanceError):
        s.max_sl_points = 40.0  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        c.stress_multiplier = 2.0  # type: ignore[misc]
    with pytest.raises(FrozenInstanceError):
        p.seed = 7  # type: ignore[misc]


def test_oos_lock_blocks_2025_2026_without_unlock_token() -> None:
    assert get_split_range("IS") == ("2020-01-01", "2023-12-31")
    assert get_split_range("WF") == ("2024-01-01", "2024-12-31")
    assert get_split_range("OOS") == ("2025-01-01", "2026-12-20")

    assert assert_range_allowed("2020-01-01", "2023-12-31") == "IS"
    assert assert_range_allowed("2024-01-01", "2024-12-31") == "WF"
    assert assert_range_allowed("2023-06-01", "2024-06-01") == "WF"

    with pytest.raises(OOSLockError):
        assert_range_allowed("2025-01-01", "2025-06-30")
    with pytest.raises(OOSLockError):
        assert_range_allowed("2024-06-01", "2025-01-01")
    with pytest.raises(OOSLockError):
        assert_range_allowed("2024-06-01", "2025-02-01")

    assert (
        assert_range_allowed(
            "2025-01-01",
            "2026-12-20",
            allow_oos=True,
            unlock_reason="final_approved_freeze",
        )
        == "OOS"
    )


def test_split_validation_edge_cases() -> None:
    with pytest.raises(ValueError, match="start"):
        assert_range_allowed("2023-12-31", "2023-01-01")

    with pytest.raises(ValueError, match="start"):
        assert_range_allowed("2026-01-01", "2025-01-01")

    with pytest.raises(ValueError, match="ISO"):
        assert_range_allowed("20230101", "2023-12-31")

    with pytest.raises(ValueError, match="ISO"):
        assert_range_allowed("2023-02-30", "2023-03-01")

    with pytest.raises(OOSLockError):
        assert_range_allowed("2025-01-01", "2025-12-31", allow_oos=True, unlock_reason=None)

    with pytest.raises(OOSLockError):
        assert_range_allowed("2025-01-01", "2025-12-31", allow_oos=True, unlock_reason="")

    with pytest.raises(OOSLockError):
        assert_range_allowed("2025-01-01", "2025-12-31", allow_oos=True, unlock_reason="   \t\n ")

    with pytest.raises(OOSLockError):
        assert_range_allowed(
            "2025-01-01",
            "2025-12-31",
            allow_oos=False,
            unlock_reason="final_approved_freeze",
        )

    with pytest.raises(OOSLockError):
        assert_range_allowed(
            "2025-01-01",
            "2025-12-31",
            allow_oos=1,  # type: ignore[arg-type]
            unlock_reason="final_approved_freeze",
        )

    with pytest.raises(ValueError, match="Unknown split"):
        get_split_range("INVALID")  # type: ignore[arg-type]
