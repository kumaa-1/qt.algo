"""Deterministic unit tests for QT-Specialist v2.1 IS Gate runner."""

import json
import math
from pathlib import Path
import statistics
import sys

import pandas as pd
import pytest

_PKG_ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS_DIR = _PKG_ROOT / "scripts"
for _p in (str(_PKG_ROOT), str(_SCRIPTS_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from quant_lab.engine.sessions import date_to_utc_ms  # noqa: E402
from quant_lab.strategies.base import TradeRecord  # noqa: E402
from quant_lab.validation.registry import ExperimentRegistry  # noqa: E402


def _make_trade(
    trade_id: str,
    date_str: str,
    *,
    entry_hour_utc: int = 15,
    exit_hour_utc: int = 16,
    sl_points: float = 10.0,
    risk_usd: float = 500.0,
    realized_r: float = -1.0,
    exit_reason: str = "SL",
) -> TradeRecord:
    # 2023-06-15 is EDT (UTC-4): 15:00 UTC == 11:00 NY (inside NY_AM [07:30, 12:00)).
    entry_ms = date_to_utc_ms(date_str) + entry_hour_utc * 3_600_000
    exit_ms = date_to_utc_ms(date_str) + exit_hour_utc * 3_600_000
    qt_day_id = entry_ms // 86_400_000
    return TradeRecord(
        trade_id=trade_id,
        side="Long",
        grade="A+",
        session_block="NY_AM",
        trade_num_in_day=1,
        entry_ts_ms=entry_ms,
        exit_ts_ms=exit_ms,
        qt_day_id=qt_day_id,
        entry_price=4000.0,
        exit_price=4000.0 + realized_r * sl_points,
        sl_price=4000.0 - sl_points,
        tp_price=4000.0 + 2.0 * sl_points,
        sl_points=sl_points,
        target_rr=2.0,
        risk_usd=risk_usd,
        pnl_usd=realized_r * risk_usd,
        realized_r=realized_r,
        exit_reason=exit_reason,  # type: ignore[arg-type]
    )


def test_pooled_v1_v2_empirical_sr_std(tmp_path: Path) -> None:
    import run_qt_specialist_v2_1 as runner

    v1_path = tmp_path / "v1_registry.jsonl"
    v2_path = tmp_path / "v2_registry.jsonl"

    r1 = ExperimentRegistry(v1_path)
    v1_srs = [0.5, 1.5, -0.2]
    for idx, sr in enumerate(v1_srs):
        r1.log_run(
            run_type="selection",
            split="IS",
            params={"idx": idx},
            metrics={"sharpe_annual": sr},
            tag=f"v1_sel_{idx}",
        )
    # Selection row with missing Sharpe counts in N but is excluded from finite stdev.
    r1.log_run(
        run_type="selection",
        split="IS",
        params={"idx": 99},
        metrics={"net_pnl_usd": -100.0},
        tag="v1_sel_no_sr",
    )
    # Diagnostic row must be ignored for both N and stdev.
    r1.log_run(
        run_type="diagnostic",
        split="WF",
        params={"idx": 100},
        metrics={"sharpe_annual": 9.9},
        tag="v1_diag",
    )

    r2 = ExperimentRegistry(v2_path)
    v2_srs = [0.2, 0.8, 0.4]
    for idx, sr in enumerate(v2_srs):
        r2.log_run(
            run_type="selection",
            split="IS",
            params={"idx": idx},
            metrics={"sharpe_annual": sr},
            tag=f"v2_sel_{idx}",
        )
    r2.log_run(
        run_type="diagnostic",
        split="IS",
        params={"idx": 50},
        metrics={"sharpe_annual": -5.0},
        tag="v2_diag",
    )

    v1_bytes_before = v1_path.read_bytes()
    stats = runner.compute_pooled_v1_v2_sr_stats(v1_path, v2_path)

    assert stats["n_v1_selection"] == 4
    assert stats["n_v2_selection"] == 3
    assert stats["n_total_selection"] == 7
    assert stats["n_v1_finite_sr"] == 3
    assert stats["n_v2_finite_sr"] == 3
    assert stats["n_pooled_finite_sr"] == 6
    assert stats["oos_total"] == 0
    assert stats["empirical_sr_std_v2"] == pytest.approx(
        statistics.stdev(v2_srs) / math.sqrt(252.0), rel=1e-12
    )
    assert stats["empirical_sr_std_pooled"] == pytest.approx(
        statistics.stdev(v1_srs + v2_srs) / math.sqrt(252.0), rel=1e-12
    )
    assert v1_path.read_bytes() == v1_bytes_before


def test_per_symbol_cost_overlay_before_portfolio_merge() -> None:
    import run_qt_specialist_v2_1 as runner

    es_sl = _make_trade("es_sl", "2023-06-15", sl_points=10.0, risk_usd=500.0, realized_r=-1.0, exit_reason="SL")
    nq_sl = _make_trade("nq_sl", "2023-06-15", sl_points=10.0, risk_usd=500.0, realized_r=-1.0, exit_reason="SL")
    es_tp = _make_trade("es_tp", "2023-06-16", sl_points=10.0, risk_usd=500.0, realized_r=2.0, exit_reason="TP")
    nq_tp = _make_trade("nq_tp", "2023-06-16", sl_points=10.0, risk_usd=500.0, realized_r=2.0, exit_reason="TP")

    leg_trades = {
        "ES_Q1X:SP500": [es_sl, es_tp],
        "NQ_AMDX:NAS100": [nq_sl, nq_tp],
    }

    # 1x: include_spread=False -> SP500 comm+slip = 0.45 pts (0.30 TP), NAS100 = 1.50 pts (1.00 TP).
    # units = 500 / 10 = 50 $/pt.
    ov1 = runner.apply_per_symbol_overlay(leg_trades, stress_multiplier=1.0)
    assert ov1["ES_Q1X:SP500"][0].costs_pts == pytest.approx(0.45)
    assert ov1["ES_Q1X:SP500"][0].pnl_usd == pytest.approx(-500.0 - 0.45 * 50.0)
    assert ov1["ES_Q1X:SP500"][1].costs_pts == pytest.approx(0.30)
    assert ov1["ES_Q1X:SP500"][1].pnl_usd == pytest.approx(1000.0 - 0.30 * 50.0)

    assert ov1["NQ_AMDX:NAS100"][0].costs_pts == pytest.approx(1.50)
    assert ov1["NQ_AMDX:NAS100"][0].pnl_usd == pytest.approx(-500.0 - 1.50 * 50.0)
    assert ov1["NQ_AMDX:NAS100"][1].costs_pts == pytest.approx(1.00)
    assert ov1["NQ_AMDX:NAS100"][1].pnl_usd == pytest.approx(1000.0 - 1.00 * 50.0)

    # 2x: include_spread=True -> adds 1x session NY_AM spread (0.5 SP500, 1.5 NAS100) + 2x comm+slip.
    ov2 = runner.apply_per_symbol_overlay(leg_trades, stress_multiplier=2.0)
    assert ov2["ES_Q1X:SP500"][0].costs_pts == pytest.approx(0.5 + 0.90)
    assert ov2["ES_Q1X:SP500"][0].pnl_usd == pytest.approx(-500.0 - 1.40 * 50.0)
    assert ov2["NQ_AMDX:NAS100"][0].costs_pts == pytest.approx(1.5 + 3.00)
    assert ov2["NQ_AMDX:NAS100"][0].pnl_usd == pytest.approx(-500.0 - 4.50 * 50.0)

    with pytest.raises(ValueError, match="Unsupported leg key"):
        runner.apply_per_symbol_overlay({"UNKNOWN:SYM": [es_sl]}, stress_multiplier=1.0)


def test_is_gate_blocks_wf_when_es_or_g3_or_g4_fails() -> None:
    import run_qt_specialist_v2_1 as runner

    base_es = {
        "pf_1x": 1.35,
        "pf_2x": 1.15,
        "pos_years": 4,
        "total_trades": 280,
        "news_violations": 0,
    }
    assert runner.evaluate_es_is_standalone_gate(base_es)["pass"] is True

    # Each standalone ES failure mode blocks the ES gate.
    for bad_patch in (
        {"pf_1x": 1.24},
        {"pf_2x": 1.09},
        {"pos_years": 2},
        {"total_trades": 199},
        {"news_violations": 1},
    ):
        res = runner.evaluate_es_is_standalone_gate({**base_es, **bad_patch})
        assert res["pass"] is False

    base_port_kwargs = dict(
        es_standalone_pass=True,
        g3_box_sl_pass=0.81,
        g3_rr_pass=1.00,
        g4_500d_pass=True,
        g7_max_yr_share=0.42,
        inactivity_30d=0.01,
        es_news_violations=0,
    )
    assert runner.evaluate_is_portfolio_gate(**base_port_kwargs)["all_is_gates_pass"] is True

    for key, bad_val in (
        ("es_standalone_pass", False),
        ("g3_box_sl_pass", 0.74),
        ("g3_rr_pass", 0.6667),
        ("g4_500d_pass", False),
        ("g7_max_yr_share", 0.61),
        ("inactivity_30d", 0.051),
        ("es_news_violations", 1),
    ):
        res = runner.evaluate_is_portfolio_gate(**{**base_port_kwargs, key: bad_val})
        assert res["all_is_gates_pass"] is False, f"{key}={bad_val} should block IS gate"


def test_v1_registry_protection_and_oos_guard(tmp_path: Path) -> None:
    import run_qt_specialist_v2_1 as runner

    v1_path = _PKG_ROOT / "reports" / "experiment_registry.jsonl"
    v1_bytes_before = v1_path.read_bytes()

    with pytest.raises(ValueError, match="v1 registry"):
        runner.assert_not_v1_registry(v1_path)

    with pytest.raises(ValueError, match="v1 registry"):
        runner.run_is_gate(
            reports_dir=tmp_path,
            v1_registry_path=v1_path,
            v2_registry_path=v1_path,
        )
    assert v1_path.read_bytes() == v1_bytes_before

    # slice_bars_is must strictly drop >= 2024-01-01 (both 2024 WF and 2025 OOS).
    bars = pd.DataFrame(
        {
            "ts_ms": [
                date_to_utc_ms("2023-12-29"),
                date_to_utc_ms("2024-01-01"),
                date_to_utc_ms("2024-06-15"),
                date_to_utc_ms("2025-01-02"),
            ],
            "open": [4700.0, 4710.0, 5400.0, 5900.0],
            "high": [4705.0, 4715.0, 5405.0, 5905.0],
            "low": [4695.0, 4705.0, 5395.0, 5895.0],
            "close": [4702.0, 4712.0, 5402.0, 5902.0],
            "volume": [10.0, 10.0, 10.0, 10.0],
        }
    )
    sliced = runner.slice_bars_is(bars)
    assert len(sliced) == 1
    assert int(sliced["ts_ms"].max()) < date_to_utc_ms("2024-01-01")

    with pytest.raises(ValueError, match="2023-12-31"):
        runner.run_is_gate(
            reports_dir=tmp_path,
            v2_registry_path=tmp_path / "v2.jsonl",
            end_date="2024-01-01",
        )
    # Also ensure JSON dump target path invariant stays clean (no temp leaks into v1).
    assert not (tmp_path / "experiment_registry.jsonl").exists()
    assert json.loads(v1_path.read_text(encoding="utf-8").splitlines()[0])["split"] in ("IS", "WF")
