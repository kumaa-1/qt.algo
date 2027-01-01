"""Tests for Non-US Cash-Open Expansion v4 Stage 1 N_v4=12 IS screen & Rule 0 gate."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys

import pandas as pd
import pytest

_PKG_ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS_DIR = _PKG_ROOT / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from quant_lab.engine.sessions import date_to_utc_ms  # noqa: E402
from quant_lab.strategies.base import TradeRecord  # noqa: E402

IMMUTABLE_SHA256 = {
    _PKG_ROOT / "reports" / "experiment_registry.jsonl": (
        "BA71CC399F1BBD21B65CC532A780C7906B83A1944DA9192B99B08EEE56155A9D"
    ),
    _PKG_ROOT / "reports" / "experiment_registry_v2.jsonl": (
        "093E3287843D6FC728ACF8880E06AF697C62B03B0607EABDC108699E9E8E6E2B"
    ),
    _PKG_ROOT / "reports" / "experiment_registry_v3.jsonl": (
        "13CE5D53B35B87D5C28978AC572EB281A7150699DA41049E3B94179B84724F30"
    ),
    _PKG_ROOT / "data" / "processed" / "bars_15m.parquet": (
        "349634BDB074819E1691EF388953410FA7BE88C97D9307CFECB3E818BF50999C"
    ),
    _PKG_ROOT / "data" / "processed" / "bars_15m_sp500.parquet": (
        "308DA683180A78AA5C8CF0501A400E44F73E334FEED039CC8521274F685D2A18"
    ),
}

EXPECTED_TRIAL_MATRIX = [
    ("v4_01", 2, 0.06, 0.35, "box_opposite", "none", "rr_2_0"),
    ("v4_02", 2, 0.06, 0.35, "box_opposite", "with_ldo", "rr_2_0"),
    ("v4_03", 2, 0.06, 0.35, "box_opposite", "with_prev_close", "rr_2_0"),
    ("v4_04", 2, 0.06, 0.35, "box_opposite", "none", "time_eod"),
    ("v4_05", 2, 0.06, 0.35, "box_opposite", "with_ldo", "time_eod"),
    ("v4_06", 2, 0.06, 0.35, "box_opposite", "with_prev_close", "time_eod"),
    ("v4_07", 2, 0.06, 0.35, "box_opposite", "with_ldo", "rr_3_0"),
    ("v4_08", 2, 0.06, 0.35, "box_mid", "with_ldo", "rr_2_0"),
    ("v4_09", 1, 0.04, 0.28, "box_opposite", "none", "rr_2_0"),
    ("v4_10", 1, 0.04, 0.28, "box_opposite", "with_ldo", "rr_2_0"),
    ("v4_11", 1, 0.04, 0.28, "box_opposite", "with_prev_close", "time_eod"),
    ("v4_12", 2, 0.06, 0.25, "box_opposite", "with_ldo", "time_eod"),
]


def _sha256_upper(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest().upper()


def _make_dummy_trade(day_id: int, realized_r: float) -> TradeRecord:
    ts_ms = day_id * 86_400_000 + 9 * 3_600_000
    risk_usd = 250.0
    return TradeRecord(
        trade_id=f"T_{day_id}",
        side="Long",
        grade="A+",
        session_block="NY_AM",
        trade_num_in_day=1,
        entry_ts_ms=ts_ms,
        exit_ts_ms=ts_ms + 3_600_000,
        qt_day_id=day_id,
        entry_price=100.0,
        exit_price=100.0 + realized_r,
        sl_price=99.0,
        tp_price=102.0,
        sl_points=1.0,
        target_rr=2.0,
        risk_usd=risk_usd,
        pnl_usd=realized_r * risk_usd,
        realized_r=realized_r,
        exit_reason="TP" if realized_r > 0 else "SL",
        htf_reaction_kind="TEST",
        target_kind="RR_2_0",
        mae_pts=0.0,
        mfe_pts=max(0.0, realized_r),
        costs_pts=0.0,
    )


def _contains_key_recursive(obj: object, target_key: str) -> bool:
    if isinstance(obj, dict):
        if target_key in obj:
            return True
        return any(_contains_key_recursive(v, target_key) for v in obj.values())
    if isinstance(obj, list):
        return any(_contains_key_recursive(v, target_key) for v in obj)
    return False


def test_trial_matrix_exact_12() -> None:
    import run_nonus_cash_open_v4 as mod

    matrix = mod.build_v4_trial_matrix()
    assert len(matrix) == 12
    got = [
        (
            t["trial_id"],
            t["box_bars"],
            t["min_box_atr"],
            t["max_box_atr"],
            t["sl_anchor"],
            t["filter_mode"],
            t["exit_mode"],
        )
        for t in matrix
    ]
    assert got == EXPECTED_TRIAL_MATRIX
    for t in matrix:
        cfg = mod.make_symbol_config(t, "STOXX50")
        assert cfg.sl_buffer_atr == pytest.approx(0.005)
        assert cfg.min_sl_atr == pytest.approx(0.03)
        assert cfg.max_sl_atr == pytest.approx(0.30)
        assert cfg.base_risk_pct == pytest.approx(0.25)
        assert cfg.max_trades_per_day == 1
        assert cfg.min_completed_day_bars == 4


def test_market_rule0_boundaries_and_edge_cases() -> None:
    import run_nonus_cash_open_v4 as mod

    passing = mod.evaluate_market_rule0(
        pf_1x=1.20,
        pf_2x=1.05,
        trades=120,
        yearly_r={2020: 1.0, 2021: 2.0, 2022: 3.0, 2023: -0.5},
    )
    assert passing["pass"] is True
    assert passing["pos_years"] == 3
    assert passing["max_year_r_share"] == pytest.approx(3.0 / 5.5)

    fail_pf1x = mod.evaluate_market_rule0(
        pf_1x=1.199,
        pf_2x=1.05,
        trades=120,
        yearly_r={2020: 1.0, 2021: 2.0, 2022: 3.0, 2023: 1.0},
    )
    assert fail_pf1x["pass"] is False

    fail_pf2x = mod.evaluate_market_rule0(
        pf_1x=1.25,
        pf_2x=1.049,
        trades=150,
        yearly_r={2020: 1.0, 2021: 2.0, 2022: 3.0, 2023: 1.0},
    )
    assert fail_pf2x["pass"] is False

    fail_trades = mod.evaluate_market_rule0(
        pf_1x=1.50,
        pf_2x=1.30,
        trades=119,
        yearly_r={2020: 1.0, 2021: 2.0, 2022: 3.0, 2023: 1.0},
    )
    assert fail_trades["pass"] is False

    fail_pos_years = mod.evaluate_market_rule0(
        pf_1x=1.50,
        pf_2x=1.30,
        trades=150,
        yearly_r={2020: 5.0, 2021: 5.0, 2022: -0.1, 2023: -0.1},
    )
    assert fail_pos_years["pass"] is False
    assert fail_pos_years["pos_years"] == 2

    fail_share = mod.evaluate_market_rule0(
        pf_1x=1.50,
        pf_2x=1.30,
        trades=150,
        yearly_r={2020: 0.5, 2021: 0.5, 2022: 0.5, 2023: 2.5},
    )
    assert fail_share["pass"] is False
    assert fail_share["max_year_r_share"] == pytest.approx(2.5 / 4.0)

    fail_nonpos_total = mod.evaluate_market_rule0(
        pf_1x=1.00,
        pf_2x=0.90,
        trades=200,
        yearly_r={2020: 1.0, 2021: 1.0, 2022: 1.0, 2023: -5.0},
    )
    assert fail_nonpos_total["pass"] is False
    assert fail_nonpos_total["max_year_r_share"] == pytest.approx(1.0)


def test_portfolio_promotion_and_tie_break_order() -> None:
    import run_nonus_cash_open_v4 as mod

    promo_pass = mod.evaluate_portfolio_promotion(
        markets_passing_rule0=2,
        cpcv_pbo=0.30,
        null_drift_p_expectancy=0.05,
        overnight_hold_count=0,
        inactivity_30d_breach_pct=0.05,
    )
    assert promo_pass["pass"] is True

    assert (
        mod.evaluate_portfolio_promotion(
            markets_passing_rule0=1,
            cpcv_pbo=0.10,
            null_drift_p_expectancy=0.01,
            overnight_hold_count=0,
            inactivity_30d_breach_pct=0.0,
        )["pass"]
        is False
    )
    assert (
        mod.evaluate_portfolio_promotion(
            markets_passing_rule0=2,
            cpcv_pbo=0.301,
            null_drift_p_expectancy=0.01,
            overnight_hold_count=0,
            inactivity_30d_breach_pct=0.0,
        )["pass"]
        is False
    )
    assert (
        mod.evaluate_portfolio_promotion(
            markets_passing_rule0=3,
            cpcv_pbo=0.10,
            null_drift_p_expectancy=0.051,
            overnight_hold_count=0,
            inactivity_30d_breach_pct=0.0,
        )["pass"]
        is False
    )
    assert (
        mod.evaluate_portfolio_promotion(
            markets_passing_rule0=3,
            cpcv_pbo=0.10,
            null_drift_p_expectancy=0.01,
            overnight_hold_count=1,
            inactivity_30d_breach_pct=0.0,
        )["pass"]
        is False
    )
    assert (
        mod.evaluate_portfolio_promotion(
            markets_passing_rule0=3,
            cpcv_pbo=0.10,
            null_drift_p_expectancy=0.01,
            overnight_hold_count=0,
            inactivity_30d_breach_pct=0.051,
        )["pass"]
        is False
    )

    entries = [
        {
            "trial_id": "a",
            "markets_passing_rule0": 1,
            "basket_2x": {"profit_factor": 2.0},
            "basket_1x": {"sharpe_annual": 2.0},
        },
        {
            "trial_id": "b",
            "markets_passing_rule0": 2,
            "basket_2x": {"profit_factor": 1.10},
            "basket_1x": {"sharpe_annual": 3.0},
        },
        {
            "trial_id": "c",
            "markets_passing_rule0": 2,
            "basket_2x": {"profit_factor": 1.25},
            "basket_1x": {"sharpe_annual": 1.2},
        },
        {
            "trial_id": "d",
            "markets_passing_rule0": 2,
            "basket_2x": {"profit_factor": 1.25},
            "basket_1x": {"sharpe_annual": 1.5},
        },
    ]
    ranked = sorted(entries, key=mod.ranking_sort_key)
    assert [e["trial_id"] for e in ranked] == ["d", "c", "b", "a"]


def test_is_cutoff_seal_rejects_2024_bars() -> None:
    import run_nonus_cash_open_v4 as mod

    cutoff_ms = date_to_utc_ms("2024-01-01")
    leaky = pd.DataFrame(
        {
            "ts_ms": [cutoff_ms - 900_000, cutoff_ms],
            "open": [1.0, 1.0],
            "high": [2.0, 2.0],
            "low": [0.5, 0.5],
            "close": [1.5, 1.5],
            "volume": [10.0, 10.0],
        }
    )
    with pytest.raises(ValueError, match="2024-01-01"):
        mod.assert_is_seal(leaky, symbol="STOXX50")


def test_refuses_immutable_v1_v2_v3_registries() -> None:
    import run_nonus_cash_open_v4 as mod

    for name in (
        "experiment_registry.jsonl",
        "experiment_registry_v2.jsonl",
        "experiment_registry_v3.jsonl",
    ):
        with pytest.raises(ValueError, match="immutable|archived|Refusing"):
            mod.assert_not_legacy_registry(_PKG_ROOT / "reports" / name)


def test_rolling_30d_inactivity_breach_pct() -> None:
    import run_nonus_cash_open_v4 as mod

    # Empty trades -> 100% breach
    empty = mod.compute_rolling_30d_inactivity([], start_date="2020-01-01", end_date="2020-03-31")
    assert empty["breach_pct"] == pytest.approx(1.0)
    assert empty["empty_windows"] == empty["total_windows"]
    assert empty["total_windows"] > 0

    # Trade every 20 days -> 0% breach
    start_day = date_to_utc_ms("2020-01-01") // 86_400_000
    end_day = date_to_utc_ms("2020-03-31") // 86_400_000
    trades = [_make_dummy_trade(d, 1.0) for d in range(start_day, end_day + 1, 20)]
    dense = mod.compute_rolling_30d_inactivity(trades, start_date="2020-01-01", end_date="2020-03-31")
    assert dense["breach_pct"] == pytest.approx(0.0)
    assert dense["empty_windows"] == 0


def test_generated_stage1_artifacts_and_immutability() -> None:
    reg_path = _PKG_ROOT / "reports" / "experiment_registry_v4.jsonl"
    json_path = _PKG_ROOT / "reports" / "nonus_cash_open_v4_stage1_is.json"
    md_path = _PKG_ROOT / "reports" / "nonus_cash_open_v4_stage1_is.md"

    assert reg_path.exists()
    assert json_path.exists()
    assert md_path.exists()

    # Strict RFC 8259 JSON parsing (reject NaN / Infinity)
    def _reject_const(tok: str) -> None:
        raise ValueError(f"Non-RFC8259 constant found: {tok}")

    raw_json = json_path.read_text(encoding="utf-8")
    payload = json.loads(raw_json, parse_constant=_reject_const)
    assert payload["currency"] == "USD"
    assert payload["n_v4_trials"] == 12
    assert len(payload["trials"]) == 12
    assert payload["oos_run_count"] == 0
    assert payload["overnight_hold_count_total"] == 0

    # Registry hygiene: exactly 12 selection rows, 0 OOS, ZERO deflated_sharpe_ratio keys
    lines = [ln for ln in reg_path.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert len(lines) == 12
    selection_count = 0
    oos_count = 0
    for ln in lines:
        row = json.loads(ln, parse_constant=_reject_const)
        assert not _contains_key_recursive(row, "deflated_sharpe_ratio")
        assert row["is_oos"] is False
        assert row["split"] == "IS"
        if row["run_type"] == "selection":
            selection_count += 1
        if row["split"] == "OOS":
            oos_count += 1
    assert selection_count == 12
    assert oos_count == 0

    # Check immutable SHA-256 hashes of v1/v2/v3 registries and US parquets
    for path, expected_hash in IMMUTABLE_SHA256.items():
        assert _sha256_upper(path) == expected_hash, f"Hash mismatch for {path}"
