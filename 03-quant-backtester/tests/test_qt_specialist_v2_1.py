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


def test_load_st_year_exports_rejects_cross_broker_provider(tmp_path: Path) -> None:
    import run_qt_specialist_v2_1 as runner

    entry_ms = date_to_utc_ms("2024-06-14") + 15 * 3_600_000
    exit_ms = entry_ms + 3_600_000
    payload = {
        "recordId": "rec_test_2024",
        "name": "QT-Q1X Strategy · S&P 500 2024-01-01–2024-12-30",
        "ticker": "S&P 500",
        "dataProvider": "icmarkets",
        "currency": "USD",
        "hasMore": False,
        "trades": [
            {
                "status": "Closed",
                "ticker": "S&P 500",
                "side": "Long",
                "quantity": 50.0,
                "openingFillId": 1,
                "closingFillId": 2,
                "openTimestamp": entry_ms,
                "closeTimestamp": exit_ms,
                "openPrice": 5400.0,
                "closePrice": 5420.0,
                "pnl": 1000.0,
                "stopLossAtEntry": 5390.0,
                "takeProfitAtEntry": 5420.0,
                "stopLossAtClose": 5390.0,
                "takeProfitAtClose": 5420.0,
                "protectionChanged": False,
                "exitReason": "stop-loss/take-profit",
            }
        ],
    }
    (tmp_path / "st_v2_q1x_2024_sp500_icmarkets_trades.json").write_text(
        json.dumps(payload), encoding="utf-8"
    )

    by_yr, meta = runner._load_st_year_exports(
        tmp_path,
        "st_v2_q1x_{yr}_sp500_icmarkets_trades.json",
        id_prefix="ES_Q1X_IC",
        expected_ticker="S&P 500",
        expected_provider="ICMARKETS",
        years=("2024",),
    )
    assert len(by_yr["2024"]) == 1
    assert meta["2024"]["data_provider"] == "icmarkets"

    with pytest.raises(ValueError, match="pepperstone"):
        runner._load_st_year_exports(
            tmp_path,
            "st_v2_q1x_{yr}_sp500_icmarkets_trades.json",
            id_prefix="ES_Q1X_PEP",
            expected_ticker="S&P 500",
            expected_provider="pepperstone",
            years=("2024",),
        )


def test_summarize_standalone_leg_filters_trades_to_date_window() -> None:
    import run_qt_specialist_v2_1 as runner

    # 2023-12-12 is a CPI release date (08:30 EST = 13:30 UTC); spans release -> news violation if unfiltered.
    outside_news_trade = _make_trade(
        "es_outside_2023_cpi",
        "2023-12-12",
        entry_hour_utc=13,
        exit_hour_utc=14,
        sl_points=10.0,
        risk_usd=500.0,
        realized_r=-1.0,
        exit_reason="SL",
    )
    inside_trade = _make_trade(
        "es_inside_2024",
        "2024-06-14",
        entry_hour_utc=15,
        exit_hour_utc=16,
        sl_points=10.0,
        risk_usd=500.0,
        realized_r=2.0,
        exit_reason="TP",
    )
    after_trade = _make_trade(
        "es_after_2025",
        "2025-01-03",
        entry_hour_utc=15,
        exit_hour_utc=16,
        sl_points=10.0,
        risk_usd=500.0,
        realized_r=-1.0,
        exit_reason="SL",
    )

    summary, ov1, ov2 = runner._summarize_standalone_leg(
        leg_key=runner.LEG_ES,
        symbol="SP500",
        raw_trades=[outside_news_trade, inside_trade, after_trade],
        by_year_raw={"2024": [outside_news_trade, inside_trade, after_trade]},
        start_date="2024-01-01",
        end_date="2024-12-31",
        years=("2024",),
    )

    assert summary["total_trades"] == 1
    assert summary["news_violations"] == 0
    assert summary["net_raw_usd"] == pytest.approx(1000.0)
    assert summary["yearly"]["2024"]["trades"] == 1
    assert summary["yearly"]["2024"]["news_violations"] == 0
    assert [t.trade_id for t in ov1] == ["es_inside_2024"]
    assert [t.trade_id for t in ov2] == ["es_inside_2024"]


def test_evaluate_g6_multi_broker_parity() -> None:
    import run_qt_specialist_v2_1 as runner

    ok = runner.evaluate_g6_multi_broker_parity(
        ic_trades=200,
        pep_trades=218,
        ic_pf_1x=1.35,
        pep_pf_1x=1.25,
    )
    assert ok["passes_g6"] is True
    assert ok["trade_diff_pct"] == pytest.approx(9.0)

    # Exactly 10.0% passes when both 1x PF >= 1.25.
    edge_ok = runner.evaluate_g6_multi_broker_parity(
        ic_trades=200,
        pep_trades=220,
        ic_pf_1x=1.25,
        pep_pf_1x=1.25,
    )
    assert edge_ok["passes_g6"] is True
    assert edge_ok["trade_diff_pct"] == pytest.approx(10.0)

    # >10% trade divergence fails G6.
    bad_diff = runner.evaluate_g6_multi_broker_parity(
        ic_trades=200,
        pep_trades=221,
        ic_pf_1x=1.50,
        pep_pf_1x=1.50,
    )
    assert bad_diff["passes_g6"] is False
    assert bad_diff["trade_diff_pct"] == pytest.approx(10.5)

    # Either broker PF < 1.25 fails G6 even with 0% trade diff.
    bad_ic = runner.evaluate_g6_multi_broker_parity(
        ic_trades=200,
        pep_trades=200,
        ic_pf_1x=1.249,
        pep_pf_1x=1.50,
    )
    assert bad_ic["passes_g6"] is False

    bad_pep = runner.evaluate_g6_multi_broker_parity(
        ic_trades=200,
        pep_trades=200,
        ic_pf_1x=1.50,
        pep_pf_1x=1.249,
    )
    assert bad_pep["passes_g6"] is False

    # Zero IC trades with non-zero Pepperstone trades fails G6 cleanly (no div-by-zero).
    bad_zero = runner.evaluate_g6_multi_broker_parity(
        ic_trades=0,
        pep_trades=5,
        ic_pf_1x=0.0,
        pep_pf_1x=1.50,
    )
    assert bad_zero["passes_g6"] is False
    assert bad_zero["trade_diff_pct"] is None
