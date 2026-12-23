"""Deterministic unit tests for the QT-Dual v2 Stage 1 Python IS harness."""

from dataclasses import asdict, fields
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

import run_qt_dual_v2 as stage1  # noqa: E402
from quant_lab.config import QtQ1xConfig, QtTdoMrConfig  # noqa: E402
from quant_lab.engine.sessions import date_to_utc_ms  # noqa: E402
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


def _make_passing_index_metrics() -> dict[str, object]:
    return {
        "pf_1x": 1.25,
        "pf_2x": 1.10,
        "total_trades": 200,
        "pos_years": 3,
        "news_violations": 0,
    }


def _make_trade(trade_id: str, qt_date: str, pnl_usd: float, realized_r: float) -> TradeRecord:
    ts_ms = date_to_utc_ms(qt_date) + 15 * 3600 * 1000
    qt_day_id = ts_ms // 86_400_000
    return TradeRecord(
        trade_id=trade_id,
        side="Long",
        grade="A+",
        session_block="NY_AM",
        trade_num_in_day=1,
        entry_ts_ms=ts_ms,
        exit_ts_ms=ts_ms + 900_000,
        qt_day_id=qt_day_id,
        entry_price=100.0,
        exit_price=101.0 if pnl_usd >= 0 else 99.0,
        sl_price=99.0,
        tp_price=102.0,
        sl_points=1.0,
        target_rr=2.0,
        risk_usd=250.0,
        pnl_usd=pnl_usd,
        realized_r=realized_r,
        exit_reason="TP" if pnl_usd >= 0 else "SL",
        htf_reaction_kind="Q1_BOX_2",
        target_kind="RR_2_0",
        mae_pts=0.5,
        mfe_pts=1.5,
        costs_pts=0.1,
    )


def test_sleeve_a_base_configs_exact_and_single_factor() -> None:
    configs = stage1.build_sleeve_a_base_configs()
    assert len(configs) == 7
    assert [tag for tag, _ in configs] == [
        "q1x_00_anchor",
        "q1x_01_box1",
        "q1x_02_with_tdo",
        "q1x_03_box_mid",
        "q1x_04_rr15",
        "q1x_05_time_eod",
        "q1x_06_be1r",
    ]
    anchor = configs[0][1]
    assert anchor == QtQ1xConfig(
        box_bars=2,
        tdo_filter="none",
        sl_anchor="box_opposite",
        exit_mode="rr_2_0",
        management_mode="set_and_forget",
    )
    expected_diffs = {
        "q1x_01_box1": {"box_bars": (2, 1)},
        "q1x_02_with_tdo": {"tdo_filter": ("none", "with_tdo")},
        "q1x_03_box_mid": {"sl_anchor": ("box_opposite", "box_mid")},
        "q1x_04_rr15": {"exit_mode": ("rr_2_0", "rr_1_5")},
        "q1x_05_time_eod": {"exit_mode": ("rr_2_0", "time_eod")},
        "q1x_06_be1r": {"management_mode": ("set_and_forget", "be_1r")},
    }
    for tag, cfg in configs[1:]:
        assert _diff_fields(anchor, cfg) == expected_diffs[tag]


def test_sleeve_b_base_configs_exact_and_single_factor() -> None:
    configs = stage1.build_sleeve_b_base_configs()
    assert len(configs) == 7
    assert [tag for tag, _ in configs] == [
        "tdomr_00_anchor",
        "tdomr_01_reclaim2",
        "tdomr_02_disc_prem",
        "tdomr_03_rr20",
        "tdomr_04_tdo_or_rr",
        "tdomr_05_london_ny",
        "tdomr_06_be1r",
    ]
    anchor = configs[0][1]
    assert anchor == QtTdoMrConfig(
        reclaim_window=1,
        tdo_filter="none",
        target_mode="rr_1_5",
        session_scope="ny_only",
        management_mode="set_and_forget",
    )
    expected_diffs = {
        "tdomr_01_reclaim2": {"reclaim_window": (1, 2)},
        "tdomr_02_disc_prem": {"tdo_filter": ("none", "discount_premium")},
        "tdomr_03_rr20": {"target_mode": ("rr_1_5", "rr_2_0")},
        "tdomr_04_tdo_or_rr": {"target_mode": ("rr_1_5", "tdo_or_rr")},
        "tdomr_05_london_ny": {"session_scope": ("ny_only", "london_ny")},
        "tdomr_06_be1r": {"management_mode": ("set_and_forget", "be_1r")},
    }
    for tag, cfg in configs[1:]:
        assert _diff_fields(anchor, cfg) == expected_diffs[tag]


def test_synthesize_winners_sleeve_a_combines_and_adds_exit_runner_up() -> None:
    base = stage1.build_sleeve_a_base_configs()
    sharpes = {
        "q1x_00_anchor": 0.50,
        "q1x_01_box1": 0.50,  # tie does NOT beat anchor
        "q1x_02_with_tdo": 0.72,  # wins
        "q1x_03_box_mid": 0.45,
        "q1x_04_rr15": 0.65,  # exit_mode runner-up wins
        "q1x_05_time_eod": 0.81,  # exit_mode best wins
        "q1x_06_be1r": 0.60,  # wins
    }
    synth = stage1.synthesize_winners(
        sleeve_prefix="q1x",
        base_configs=base,
        sharpe_by_tag=sharpes,
        preferred_runner_up_dims=("exit_mode", "sl_anchor"),
    )
    assert len(synth) == 2
    assert len(base) + len(synth) <= 9
    assert [t for t, _ in synth] == ["q1x_07_synth1", "q1x_08_synth2"]

    s1 = synth[0][1]
    assert s1.box_bars == 2
    assert s1.tdo_filter == "with_tdo"
    assert s1.sl_anchor == "box_opposite"
    assert s1.exit_mode == "time_eod"
    assert s1.management_mode == "be_1r"

    s2 = synth[1][1]
    assert s2.box_bars == 2
    assert s2.tdo_filter == "with_tdo"
    assert s2.sl_anchor == "box_opposite"
    assert s2.exit_mode == "rr_1_5"
    assert s2.management_mode == "be_1r"

    serialized = [asdict(cfg) for _, cfg in base + synth]
    assert len({tuple(sorted(d.items())) for d in serialized}) == len(serialized)


def test_synthesize_winners_sleeve_b_no_synth_when_fewer_than_two_dims_win() -> None:
    base = stage1.build_sleeve_b_base_configs()
    only_one_dim = {
        "tdomr_00_anchor": 0.40,
        "tdomr_01_reclaim2": 0.35,
        "tdomr_02_disc_prem": 0.40,
        "tdomr_03_rr20": 0.55,
        "tdomr_04_tdo_or_rr": 0.62,  # same target_mode dimension
        "tdomr_05_london_ny": 0.20,
        "tdomr_06_be1r": 0.39,
    }
    assert (
        stage1.synthesize_winners(
            sleeve_prefix="tdomr",
            base_configs=base,
            sharpe_by_tag=only_one_dim,
            preferred_runner_up_dims=("target_mode",),
        )
        == []
    )


def test_synthesize_winners_sleeve_b_deterministic_tie_break_and_single_synth() -> None:
    base = stage1.build_sleeve_b_base_configs()
    sharpes = {
        "tdomr_00_anchor": 0.30,
        "tdomr_01_reclaim2": 0.50,
        "tdomr_02_disc_prem": 0.25,
        "tdomr_03_rr20": 0.60,
        "tdomr_04_tdo_or_rr": 0.60,  # exact tie -> tag sort picks tdomr_03_rr20 first
        "tdomr_05_london_ny": 0.10,
        "tdomr_06_be1r": 0.29,
    }
    synth_a = stage1.synthesize_winners(
        sleeve_prefix="tdomr",
        base_configs=base,
        sharpe_by_tag=sharpes,
        preferred_runner_up_dims=("target_mode",),
    )
    synth_b = stage1.synthesize_winners(
        sleeve_prefix="tdomr",
        base_configs=base,
        sharpe_by_tag=sharpes,
        preferred_runner_up_dims=("target_mode",),
    )
    assert synth_a == synth_b
    assert [t for t, _ in synth_a] == ["tdomr_07_synth1", "tdomr_08_synth2"]
    assert synth_a[0][1].reclaim_window == 2
    assert synth_a[0][1].target_mode == "rr_2_0"
    assert synth_a[1][1].target_mode == "tdo_or_rr"


def test_synthesize_winners_ignores_non_finite_and_rejects_multi_field_ablation() -> None:
    base = stage1.build_sleeve_a_base_configs()
    sharpes = {tag: 0.10 for tag, _ in base}
    sharpes["q1x_01_box1"] = math.nan
    sharpes["q1x_02_with_tdo"] = math.inf
    assert (
        stage1.synthesize_winners(
            sleeve_prefix="q1x",
            base_configs=base,
            sharpe_by_tag=sharpes,
            preferred_runner_up_dims=("exit_mode", "sl_anchor"),
        )
        == []
    )

    bad_base = list(base)
    bad_base[1] = ("q1x_01_bad", QtQ1xConfig(box_bars=1, tdo_filter="with_tdo"))
    with pytest.raises(ValueError, match="exactly 1 field"):
        stage1.synthesize_winners(
            sleeve_prefix="q1x",
            base_configs=bad_base,
            sharpe_by_tag={tag: 0.5 for tag, _ in bad_base},
            preferred_runner_up_dims=("exit_mode",),
        )


def test_rule0_evaluator_passes_at_exact_boundaries_and_fails_every_criterion() -> None:
    nq = _make_passing_index_metrics()
    es = _make_passing_index_metrics()
    res = stage1.evaluate_rule0_gate(nq, es)
    assert res["pass"] is True
    assert res["failed_reasons"] == []

    # Infinite PF passes when loss-free (other criteria met)
    nq_inf = {**_make_passing_index_metrics(), "pf_1x": math.inf, "pf_2x": math.inf}
    assert stage1.evaluate_rule0_gate(nq_inf, es)["pass"] is True

    failures = [
        ("pf_1x", 1.2499),
        ("pf_2x", 1.0999),
        ("pos_years", 2),
        ("total_trades", 199),
        ("news_violations", 1),
    ]
    for side in ("NAS100", "SP500"):
        for key, bad_val in failures:
            nq_case = _make_passing_index_metrics()
            es_case = _make_passing_index_metrics()
            if side == "NAS100":
                nq_case[key] = bad_val
            else:
                es_case[key] = bad_val
            out = stage1.evaluate_rule0_gate(nq_case, es_case)
            assert out["pass"] is False, f"Expected failure for {side}.{key}={bad_val}"
            assert any(side in r and key in r for r in out["failed_reasons"])


def test_slice_bars_is_strictly_excludes_2024_wf_and_2025_oos() -> None:
    timestamps = [
        date_to_utc_ms("2019-12-31") + 10 * 3600 * 1000,
        date_to_utc_ms("2020-01-02") + 14 * 3600 * 1000,
        date_to_utc_ms("2023-12-29") + 21 * 3600 * 1000,
        date_to_utc_ms("2024-01-01"),
        date_to_utc_ms("2024-06-15") + 14 * 3600 * 1000,
        date_to_utc_ms("2025-01-02") + 14 * 3600 * 1000,
    ]
    df = pd.DataFrame(
        {
            "ts_ms": timestamps,
            "open": [100.0] * len(timestamps),
            "high": [101.0] * len(timestamps),
            "low": [99.0] * len(timestamps),
            "close": [100.5] * len(timestamps),
            "volume": [10.0] * len(timestamps),
        }
    )
    sliced = stage1.slice_bars_is(df)
    cutoff = date_to_utc_ms("2024-01-01")
    assert len(sliced) == 3
    assert int(sliced["ts_ms"].max()) < cutoff
    assert int(sliced["ts_ms"].min()) == timestamps[0]


def test_build_yearly_attribution_counts_strictly_positive_net_pnl_usd() -> None:
    trades = [
        _make_trade("t20", "2020-03-10", 100.0, 0.4),
        _make_trade("t21", "2021-05-12", 0.0, 0.0),  # zero is NOT positive
        _make_trade("t22", "2022-07-08", -50.0, -0.2),
        _make_trade("t23", "2023-11-15", 250.0, 1.0),
    ]
    yearly, pos_years, _, _ = stage1.build_yearly_attribution(trades, bars=None)
    assert list(yearly.keys()) == ["2020", "2021", "2022", "2023"]
    assert yearly["2020"]["net_pnl_usd"] == 100.0
    assert yearly["2021"]["net_pnl_usd"] == 0.0
    assert yearly["2022"]["net_pnl_usd"] == -50.0
    assert yearly["2023"]["net_pnl_usd"] == 250.0
    assert pos_years == 2


def test_v1_registry_is_protected() -> None:
    v1_path = _PKG_ROOT / "reports" / "experiment_registry.jsonl"
    with pytest.raises(ValueError, match="v1 registry"):
        stage1.assert_not_v1_registry(v1_path)


def test_log_selection_excludes_single_trial_deflated_sharpe_ratio(tmp_path: Path) -> None:
    registry = ExperimentRegistry(tmp_path / "experiment_registry_v2.jsonl")
    entry = {
        "tag": "q1x_02_with_tdo",
        "sleeve": "QT_Q1X",
        "params": {"box_bars": 2, "tdo_filter": "with_tdo"},
        "nas100": {
            "pf_1x": 0.81,
            "pf_2x": 0.74,
            "total_trades": 156,
            "pos_years": 1,
            "news_violations": 0,
        },
        "sp500": {
            "pf_1x": 1.40,
            "pf_2x": 1.20,
            "total_trades": 283,
            "pos_years": 4,
            "news_violations": 0,
        },
        "combined": {
            "stress2x_pf": 1.033,
            "nq_es_daily_corr": 0.285,
        },
        "rule0_pass": False,
        "_comb_metrics_1x": {
            "total_trades": 439,
            "sharpe_annual": 0.666,
            "profit_factor": 1.183,
            "deflated_sharpe_ratio": 0.917,
            "by_grade": {},
            "by_session": {},
            "by_trade_num": {},
        },
    }
    logged = stage1._log_selection_if_missing(
        registry=registry, entry=entry, script_hash="deadbeef01234567"
    )
    assert logged is True
    # Idempotency check
    assert (
        stage1._log_selection_if_missing(
            registry=registry, entry=entry, script_hash="deadbeef01234567"
        )
        is False
    )
    rows = registry.load_all()
    assert len(rows) == 1
    metrics = rows[0]["metrics"]
    assert "deflated_sharpe_ratio" not in metrics
    assert metrics["dsr_single_trial"] == pytest.approx(0.917)
    assert metrics["sharpe_annual"] == pytest.approx(0.666)
