"""Deterministic unit tests for the QT-FX-Swing v3 Stage 1 Python IS harness."""

from dataclasses import asdict, fields, replace
import math
from pathlib import Path
import sys

import pandas as pd
import pytest

_PKG_ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS_DIR = _PKG_ROOT / "scripts"
for _p in (str(_PKG_ROOT), str(_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import run_qt_fx_swing_v3 as stage1  # noqa: E402
from quant_lab.config import QtFxSwingConfig  # noqa: E402
from quant_lab.engine.sessions import date_to_utc_ms, qt_day_id_from_ts_ms  # noqa: E402
from quant_lab.strategies.base import TradeRecord  # noqa: E402
from quant_lab.validation.registry import ExperimentRegistry  # noqa: E402


def _diff_fields(a: object, b: object) -> dict[str, tuple[object, object]]:
    assert type(a) is type(b)
    diffs: dict[str, tuple[object, object]] = {}
    for f in fields(a):
        va = getattr(a, f.name)
        vb = getattr(b, f.name)
        if va != vb:
            diffs[f.name] = (va, vb)
    return diffs


def _make_trade(
    trade_id: str,
    entry_date: str,
    exit_date: str,
    pnl_usd: float,
    realized_r: float,
    *,
    entry_price: float = 1.1000,
    sl_points: float = 0.0050,
) -> TradeRecord:
    entry_ts_ms = date_to_utc_ms(entry_date) + 14 * 3600 * 1000
    exit_ts_ms = date_to_utc_ms(exit_date) + 15 * 3600 * 1000
    return TradeRecord(
        trade_id=trade_id,
        side="Long",
        grade="A+",
        session_block="NY_AM",
        trade_num_in_day=1,
        entry_ts_ms=entry_ts_ms,
        exit_ts_ms=exit_ts_ms,
        qt_day_id=qt_day_id_from_ts_ms(entry_ts_ms),
        entry_price=entry_price,
        exit_price=entry_price + sl_points if pnl_usd >= 0 else entry_price - sl_points,
        sl_price=entry_price - sl_points,
        tp_price=None,
        sl_points=sl_points,
        target_rr=0.0,
        risk_usd=250.0,
        pnl_usd=pnl_usd,
        realized_r=realized_r,
        exit_reason="SL",
        htf_reaction_kind="SWING_5D",
        target_kind="TRAIL_2D_HL",
        mae_pts=0.0020,
        mfe_pts=0.0060,
        costs_pts=0.0002,
    )


def _passing_rule0_inputs() -> tuple[dict[str, object], dict[str, object], dict[str, float], dict[str, float]]:
    basket_1x: dict[str, object] = {"profit_factor": 1.25, "total_trades": 150}
    basket_2x: dict[str, object] = {"profit_factor": 1.15}
    yearly_pnl = {"2020": 100.0, "2021": -10.0, "2022": 200.0, "2023": 50.0}
    pair_1x_pfs = {"USDJPY": 1.40, "EURUSD": 1.10, "GBPUSD": 0.90}
    return basket_1x, basket_2x, yearly_pnl, pair_1x_pfs


def test_fx_base_configs_exact_and_single_factor() -> None:
    configs = stage1.build_fx_base_configs()
    assert len(configs) == 8
    assert [tag for tag, _ in configs] == [
        "fx_00_anchor",
        "fx_01_lb3",
        "fx_02_lb10",
        "fx_03_with_two",
        "fx_04_trail3d",
        "fx_05_trail_atr",
        "fx_06_rr30",
        "fx_07_wknd_flat",
    ]
    anchor = configs[0][1]
    assert anchor == QtFxSwingConfig(
        lookback_days=5,
        open_filter="none",
        sl_atr_mult=0.75,
        exit_mode="trail_2d_hl",
        weekend_flat=False,
    )
    expected_diffs = {
        "fx_01_lb3": {"lookback_days": (5, 3)},
        "fx_02_lb10": {"lookback_days": (5, 10)},
        "fx_03_with_two": {"open_filter": ("none", "with_two")},
        "fx_04_trail3d": {"exit_mode": ("trail_2d_hl", "trail_3d_hl")},
        "fx_05_trail_atr": {"exit_mode": ("trail_2d_hl", "trail_atr_1_5")},
        "fx_06_rr30": {"exit_mode": ("trail_2d_hl", "rr_3_0")},
        "fx_07_wknd_flat": {"weekend_flat": (False, True)},
    }
    for tag, cfg in configs[1:]:
        assert _diff_fields(anchor, cfg) == expected_diffs[tag]


def test_synthesize_fx_winner_combines_strictly_positive_independent_dims() -> None:
    base = stage1.build_fx_base_configs()
    anchor_tag, anchor_cfg = base[0]
    sharpes = {
        "fx_01_lb3": 0.45,
        "fx_02_lb10": 0.62,  # best lookback_days
        "fx_03_with_two": 0.20,  # ties anchor -> NOT strictly greater
        "fx_04_trail3d": 0.50,  # exact tie with fx_05 -> tag sort picks fx_04_trail3d
        "fx_05_trail_atr": 0.50,
        "fx_06_rr30": 0.10,
        "fx_07_wknd_flat": 0.35,  # wins weekend_flat
    }
    ablation_rows = [
        {"tag": tag, "cfg": cfg, "sharpe_annual": sharpes[tag]}
        for tag, cfg in base[1:]
    ]
    synth = stage1.synthesize_fx_winner(anchor_tag, anchor_cfg, 0.20, ablation_rows)
    assert len(synth) == 1
    assert len(base) + len(synth) <= 9
    synth_tag, synth_cfg = synth[0]
    assert synth_tag == "fx_08_synth1"
    assert synth_cfg.lookback_days == 10
    assert synth_cfg.open_filter == "none"
    assert synth_cfg.exit_mode == "trail_3d_hl"
    assert synth_cfg.weekend_flat is True
    assert synth_cfg.sl_atr_mult == anchor_cfg.sl_atr_mult

    # Deterministic repeat check & uniqueness against all base configs
    assert synth == stage1.synthesize_fx_winner(anchor_tag, anchor_cfg, 0.20, list(reversed(ablation_rows)))
    all_sigs = {tuple(sorted(asdict(cfg).items())) for _, cfg in base + synth}
    assert len(all_sigs) == len(base) + len(synth)


def test_synthesize_fx_winner_blocks_negative_anchor_less_negative_and_single_dim() -> None:
    base = stage1.build_fx_base_configs()
    anchor_tag, anchor_cfg = base[0]

    # Case 1: anchor negative, ablations merely "less negative" (sr <= 0.0) -> []
    less_neg_sharpes = {
        "fx_01_lb3": -0.20,
        "fx_02_lb10": -0.10,
        "fx_03_with_two": 0.0,  # zero is NOT strictly > 0.0
        "fx_04_trail3d": -0.30,
        "fx_05_trail_atr": -0.05,
        "fx_06_rr30": -0.40,
        "fx_07_wknd_flat": -0.01,
    }
    rows_neg = [
        {"tag": tag, "cfg": cfg, "sharpe_annual": less_neg_sharpes[tag]}
        for tag, cfg in base[1:]
    ]
    assert stage1.synthesize_fx_winner(anchor_tag, anchor_cfg, -0.80, rows_neg) == []

    # Case 2: only 1 dimension strictly beats anchor and > 0.0 (even with 2 levels in same dim) -> []
    one_dim_sharpes = {
        "fx_01_lb3": 0.30,
        "fx_02_lb10": 0.45,
        "fx_03_with_two": 0.05,
        "fx_04_trail3d": 0.10,
        "fx_05_trail_atr": -0.20,
        "fx_06_rr30": 0.00,
        "fx_07_wknd_flat": 0.09,
    }
    rows_one = [
        {"tag": tag, "cfg": cfg, "sharpe_annual": one_dim_sharpes[tag]}
        for tag, cfg in base[1:]
    ]
    assert stage1.synthesize_fx_winner(anchor_tag, anchor_cfg, 0.10, rows_one) == []

    # Case 3: non-finite anchor or ablation rejected cleanly
    assert stage1.synthesize_fx_winner(anchor_tag, anchor_cfg, math.nan, rows_one) == []
    bad_rows = [dict(r) for r in rows_one]
    bad_rows[0]["sharpe_annual"] = math.inf
    bad_rows[2]["sharpe_annual"] = math.nan
    assert stage1.synthesize_fx_winner(anchor_tag, anchor_cfg, 0.10, bad_rows) == []

    # Case 4: multi-field mutation raises ValueError
    multi_rows = list(rows_one)
    multi_rows[0] = {
        "tag": "fx_bad_multi",
        "cfg": replace(anchor_cfg, lookback_days=3, weekend_flat=True),
        "sharpe_annual": 2.0,
    }
    with pytest.raises(ValueError, match="exactly 1 field"):
        stage1.synthesize_fx_winner(anchor_tag, anchor_cfg, 0.10, multi_rows)


def test_evaluate_cross_pair_rule0_exact_boundary_and_every_failure() -> None:
    b1, b2, yearly, pairs = _passing_rule0_inputs()
    res = stage1.evaluate_cross_pair_rule0(b1, b2, yearly, pairs)
    assert res["pass"] is True
    assert res["failed_reasons"] == []

    # Infinite PF still passes when all other criteria pass
    res_inf = stage1.evaluate_cross_pair_rule0(
        {"profit_factor": math.inf, "total_trades": 150},
        {"profit_factor": math.inf},
        yearly,
        {"USDJPY": math.inf, "EURUSD": 1.10, "GBPUSD": 0.90},
    )
    assert res_inf["pass"] is True

    cases: list[tuple[str, dict[str, object], dict[str, object], dict[str, float], dict[str, float]]] = [
        (
            "basket_pf_1x",
            {"profit_factor": 1.2499, "total_trades": 150},
            b2,
            yearly,
            pairs,
        ),
        (
            "basket_pf_2x",
            b1,
            {"profit_factor": 1.1499},
            yearly,
            pairs,
        ),
        (
            "pos_years",
            b1,
            b2,
            {"2020": 100.0, "2021": 0.0, "2022": -5.0, "2023": 200.0},
            pairs,
        ),
        (
            "total_trades",
            {"profit_factor": 1.25, "total_trades": 149},
            b2,
            yearly,
            pairs,
        ),
        (
            "profitable_pairs_ge_1_10",
            b1,
            b2,
            yearly,
            {"USDJPY": 1.40, "EURUSD": 1.0999, "GBPUSD": 0.95},
        ),
        (
            "min_pair_pf_1x",
            b1,
            b2,
            yearly,
            {"USDJPY": 1.40, "EURUSD": 1.15, "GBPUSD": 0.8999},
        ),
        (
            "basket_pf_1x",
            {"profit_factor": math.nan, "total_trades": 150},
            b2,
            yearly,
            pairs,
        ),
    ]
    for expected_key, c_b1, c_b2, c_yr, c_pairs in cases:
        out = stage1.evaluate_cross_pair_rule0(c_b1, c_b2, c_yr, c_pairs)
        assert out["pass"] is False, f"Expected failure for {expected_key}"
        assert out["checks"][expected_key] is False
        assert any(expected_key in r for r in out["failed_reasons"])


def test_slice_bars_is_strictly_excludes_2024_and_raises_on_empty() -> None:
    timestamps = [
        date_to_utc_ms("2019-11-01") + 10 * 3600 * 1000,
        date_to_utc_ms("2020-01-02") + 14 * 3600 * 1000,
        date_to_utc_ms("2023-12-29") + 21 * 3600 * 1000,
        date_to_utc_ms("2024-01-01"),
        date_to_utc_ms("2024-06-15") + 14 * 3600 * 1000,
        date_to_utc_ms("2025-01-02") + 14 * 3600 * 1000,
    ]
    df = pd.DataFrame(
        {
            "ts_ms": timestamps,
            "open": [1.10] * len(timestamps),
            "high": [1.11] * len(timestamps),
            "low": [1.09] * len(timestamps),
            "close": [1.105] * len(timestamps),
            "volume": [10.0] * len(timestamps),
        }
    )
    sliced = stage1.slice_bars_is(df)
    cutoff = date_to_utc_ms("2024-01-01")
    assert len(sliced) == 3
    assert int(sliced["ts_ms"].max()) < cutoff
    assert int(sliced["ts_ms"].min()) == timestamps[0]

    only_2024 = df.loc[df["ts_ms"] >= cutoff].copy()
    with pytest.raises(RuntimeError, match="empty"):
        stage1.slice_bars_is(only_2024)


def test_exit_day_filtering_and_yearly_attribution() -> None:
    # Trade crossing from 2019 -> 2020 and from 2023 -> 2024 must be excluded;
    # trade crossing from 2020-12-31 -> 2021-01-04 must book strictly in 2021!
    trades = [
        _make_trade("pre", "2019-12-30", "2020-01-02", 500.0, 2.0),
        _make_trade("cross", "2020-12-31", "2021-01-04", 250.0, 1.0),
        _make_trade("t20", "2020-03-10", "2020-03-12", -100.0, -0.4),
        _make_trade("t22", "2022-07-08", "2022-07-11", 0.0, 0.0),
        _make_trade("t23", "2023-11-15", "2023-11-17", 300.0, 1.2),
        _make_trade("post", "2023-12-29", "2024-01-02", 999.0, 4.0),
    ]
    filtered = stage1.filter_is_trades(trades)
    assert [t.trade_id for t in filtered] == ["cross", "t20", "t22", "t23"]

    yearly, pos_years, max_year_r_share, passes_g7 = stage1.build_yearly_attribution_exit_day(filtered)
    assert list(yearly.keys()) == ["2020", "2021", "2022", "2023"]
    assert yearly["2020"]["net_pnl_usd"] == pytest.approx(-100.0)
    assert yearly["2021"]["net_pnl_usd"] == pytest.approx(250.0)
    assert yearly["2022"]["net_pnl_usd"] == pytest.approx(0.0)
    assert yearly["2023"]["net_pnl_usd"] == pytest.approx(300.0)
    assert pos_years == 2
    assert max_year_r_share == pytest.approx(1.2 / 1.8)
    assert passes_g7 is False


def test_v1_and_v2_registries_are_protected() -> None:
    v1_path = _PKG_ROOT / "reports" / "experiment_registry.jsonl"
    v2_path = _PKG_ROOT / "reports" / "experiment_registry_v2.jsonl"
    with pytest.raises(ValueError, match="v1"):
        stage1.assert_not_v1_or_v2_registry(v1_path)
    with pytest.raises(ValueError, match="v2"):
        stage1.assert_not_v1_or_v2_registry(v2_path)
    # v3 path is permitted
    stage1.assert_not_v1_or_v2_registry(_PKG_ROOT / "reports" / "experiment_registry_v3.jsonl")


def test_log_selection_excludes_deflated_sharpe_ratio_and_is_idempotent(tmp_path: Path) -> None:
    registry = ExperimentRegistry(tmp_path / "experiment_registry_v3.jsonl")
    entry = {
        "tag": "fx_00_anchor",
        "params": {"lookback_days": 5, "open_filter": "none", "exit_mode": "trail_2d_hl", "weekend_flat": False},
        "pairs": {
            "USDJPY": {"pf_1x": 1.35, "pf_2x": 1.25, "total_trades": 80, "avg_nights_held": 2.5, "total_swap_usd": 120.0},
            "EURUSD": {"pf_1x": 1.15, "pf_2x": 1.05, "total_trades": 75, "avg_nights_held": 2.1, "total_swap_usd": 95.0},
            "GBPUSD": {"pf_1x": 0.95, "pf_2x": 0.88, "total_trades": 70, "avg_nights_held": 2.0, "total_swap_usd": 88.0},
        },
        "basket": {
            "total_trades": 225,
            "stress2x_pf": 1.18,
            "pos_years": 3,
            "avg_nights_held": 2.2,
            "total_swap_usd": 303.0,
            "total_swap_r": 1.212,
            "total_swap_usd_2x": 606.0,
            "total_swap_r_2x": 2.424,
            "max_pairwise_corr": 0.31,
        },
        "rule0_pass": False,
        "_basket_metrics_1x": {
            "total_trades": 225,
            "sharpe_annual": 0.812,
            "profit_factor": 1.28,
            "deflated_sharpe_ratio": 0.941,
            "by_grade": {},
            "by_session": {},
            "by_trade_num": {},
        },
    }
    logged = stage1._log_selection_if_missing(
        registry=registry, entry=entry, script_hash="0123456789abcdef"
    )
    assert logged is True
    assert (
        stage1._log_selection_if_missing(
            registry=registry, entry=entry, script_hash="0123456789abcdef"
        )
        is False
    )
    rows = registry.load_all()
    assert len(rows) == 1
    metrics = rows[0]["metrics"]
    assert "deflated_sharpe_ratio" not in metrics
    assert metrics["dsr_single_trial"] == pytest.approx(0.941)
    assert metrics["sharpe_annual"] == pytest.approx(0.812)
    assert metrics["usdjpy_pf_1x"] == pytest.approx(1.35)
    assert metrics["eurusd_pf_1x"] == pytest.approx(1.15)
    assert metrics["gbpusd_pf_1x"] == pytest.approx(0.95)
    assert registry.oos_run_count() == 0
