"""Tests for Task 7: PropSimulator, Promotion Gates, HTML/MD Tear Sheet, and CLI."""

from datetime import date
from pathlib import Path
import numpy as np
import pytest
import pandas as pd

from quant_lab.config import PropConfig
from quant_lab.engine.strategytune_importer import import_strategytune_trades
from quant_lab.reports.tearsheet import evaluate_promotion_gates, generate_tearsheet
from quant_lab.strategies.base import TradeRecord
from quant_lab.validation.data_splits import OOSLockError
from quant_lab.validation.metrics import build_daily_returns_from_trades, compute_metrics
from quant_lab.validation.prop_simulator import (
    PropSimSummary,
    PropSimulator,
    _DayPool,
    _build_day_pool,
    check_daily_dd_breach,
    update_eod_trailing_floor,
)
from quant_lab.validation.regimes import compute_regime_attribution
from quant_lab.validation.registry import ExperimentRegistry
from quant_lab.cli import main as cli_main

_BENCHMARKS_DIR = (
    Path(__file__).resolve().parents[2] / "01-ny-amdx-strategy-spec" / "benchmarks"
)
_LEONQT22_PATH = _BENCHMARKS_DIR / "leonqt22_trades.json"


def _make_trade(
    idx: int,
    day_offset: int,
    realized_r: float,
    *,
    grade: str = "A+",
    session_block: str = "NY_AM",
    sl_points: float = 20.0,
    mae_pts: float | None = None,
    risk_usd: float = 500.0,
    trade_num_in_day: int = 1,
) -> TradeRecord:
    base_day = (date(2024, 1, 2) - date(1970, 1, 1)).days
    qt_day_id = base_day + day_offset
    entry_ts_ms = 1_704_204_000_000 + day_offset * 86_400_000 + idx * 1_000
    exit_ts_ms = entry_ts_ms + 900_000
    if mae_pts is None:
        mae_pts = sl_points if realized_r < 0 else 0.0
    pnl_usd = realized_r * risk_usd
    return TradeRecord(
        trade_id=f"T{idx:04d}",
        side="Long",
        grade=grade,  # type: ignore[arg-type]
        session_block=session_block,  # type: ignore[arg-type]
        trade_num_in_day=trade_num_in_day,
        entry_ts_ms=entry_ts_ms,
        exit_ts_ms=exit_ts_ms,
        qt_day_id=qt_day_id,
        entry_price=17_000.0,
        exit_price=17_000.0 + realized_r * sl_points,
        sl_price=17_000.0 - sl_points,
        tp_price=17_000.0 + 3.0 * sl_points,
        sl_points=sl_points,
        target_rr=3.0,
        risk_usd=risk_usd,
        pnl_usd=pnl_usd,
        realized_r=realized_r,
        exit_reason="TP" if realized_r > 0 else "SL",
        mae_pts=mae_pts,
        mfe_pts=max(0.0, realized_r * sl_points),
    )


def test_prop_simulator_intraday_daily_dd_and_trailing_lock() -> None:
    cfg = PropConfig(
        starting_balance=100_000.0,
        daily_dd_pct=4.0,
        static_max_dd_pct=8.0,
        p1_target_pct=8.0,
        p2_target_pct=5.0,
        funded_trailing_dd_pct=6.0,
        funded_horizon_days=126,
        n_simulations=2000,
        seed=42,
    )
    sim = PropSimulator(cfg)

    # 1. Exact FTMO max(SOD_bal, SOD_eq) daily DD breach:
    #    balance=100k, floating equity=102k -> sod_ref=102k -> daily_floor=98k.
    #    Dropping to 98k blows up even though it is only -2% from starting balance.
    assert check_daily_dd_breach(
        sod_balance=100_000.0,
        sod_equity=102_000.0,
        equity=98_000.0,
        mae_usd=0.0,
        starting_balance=100_000.0,
        daily_dd_pct=4.0,
    )
    assert not check_daily_dd_breach(
        sod_balance=100_000.0,
        sod_equity=102_000.0,
        equity=98_100.0,
        mae_usd=0.0,
        starting_balance=100_000.0,
        daily_dd_pct=4.0,
    )
    # Intraday MAE breach catches a trade whose pre-trade equity trough violated daily_floor.
    assert check_daily_dd_breach(
        sod_balance=100_000.0,
        sod_equity=100_000.0,
        equity=100_000.0,
        mae_usd=4_000.0,
        starting_balance=100_000.0,
        daily_dd_pct=4.0,
    )

    # 2. Intraday MAE breach also triggers blowup inside simulate_from_trades:
    #    Every trade finishes +3R but suffers 4.5R adverse excursion -> at 1.0% risk
    #    MAE = 4.5% > 4.0% daily DD -> immediate 100% blowup!
    mae_killer_trades = [
        _make_trade(i, i, 3.0, sl_points=20.0, mae_pts=90.0) for i in range(10)
    ]
    mae_res = sim.simulate_from_trades(
        mae_killer_trades, risk_pcts=(0.5, 1.0), cost_jitter_r=0.0
    )
    assert mae_res[0].blowup_rate == 0.0  # 0.5% * 4.5 = 2.25% < 4.0% daily DD
    assert mae_res[1].blowup_rate == 1.0  # 1.0% * 4.5 = 4.5% >= 4.0% daily DD

    # 3. Grade B weighting: same +3R and 4.5R MAE on B-setup risks half of A+
    b_mae_trades = [
        _make_trade(i, i, 3.0, grade="B", sl_points=20.0, mae_pts=90.0) for i in range(10)
    ]
    b_res = sim.simulate_from_trades(b_mae_trades, risk_pcts=(1.0,), cost_jitter_r=0.0)
    assert b_res[0].blowup_rate == 0.0  # 1.0% * 0.5 * 4.5 = 2.25% < 4.0% daily DD

    # 4. Funded +6% EOD trailing DD permanently locks at starting_balance
    hwm, floor = update_eod_trailing_floor(100_000.0, 103_000.0, 100_000.0, 6.0)
    assert hwm == 103_000.0 and floor == 97_000.0
    hwm, floor = update_eod_trailing_floor(hwm, 106_000.0, 100_000.0, 6.0)
    assert hwm == 106_000.0 and floor == 100_000.0
    hwm, floor = update_eod_trailing_floor(hwm, 115_000.0, 100_000.0, 6.0)
    assert hwm == 115_000.0 and floor == 100_000.0
    # Drawdown back to 105k does not lower hwm or floor below lock
    hwm, floor = update_eod_trailing_floor(hwm, 105_000.0, 100_000.0, 6.0)
    assert hwm == 115_000.0 and floor == 100_000.0

    # 5. High-expectancy strategy clears Gate 4 (>= 0.85 pass, <= 0.15 blowup, < 0.15 funded blowup)
    strong_trades = [
        _make_trade(i, i, 3.0 if (i % 5 < 3) else -1.0) for i in range(40)
    ]
    strong_res = sim.simulate_from_trades(strong_trades, risk_pcts=(0.5,))[0]
    assert strong_res.combined_pass_rate >= 0.85
    assert strong_res.blowup_rate <= 0.15
    assert strong_res.funded_trailing_blowup_rate < 0.15
    assert strong_res.passes_g4 is True
    assert 0.0 < strong_res.median_days_to_pass < 500.0
    assert 0.0 <= strong_res.pass_rate_60d <= strong_res.combined_pass_rate

    # Determinism check
    strong_res_2 = PropSimulator(cfg).simulate_from_trades(strong_trades, risk_pcts=(0.5,))[0]
    assert strong_res == strong_res_2

    # 6. P1 and P2 cannot both pass on the same trade/day (minimum 2 trading days).
    huge_win = [_make_trade(0, 0, 10.0)]
    huge_res = sim.simulate_from_trades(huge_win, risk_pcts=(1.0,), cost_jitter_r=0.0)[0]
    assert huge_res.combined_pass_rate == 1.0
    assert huge_res.median_days_to_pass == 2.0

    # 7. Negative-expectancy strategy blows up > 0.90
    losing_trades = [
        _make_trade(i, i, 1.0 if (i % 10 == 0) else -1.0) for i in range(40)
    ]
    losing_res = sim.simulate_from_trades(losing_trades, risk_pcts=(1.0,))[0]
    assert losing_res.blowup_rate > 0.90
    assert losing_res.passes_g4 is False


def test_prop_simulator_on_real_leonqt22_and_tearsheet_generation(tmp_path: Path) -> None:
    trades = import_strategytune_trades(_LEONQT22_PATH, starting_balance=10_000.0)
    assert len(trades) == 36

    cfg = PropConfig(n_simulations=2000, seed=42)
    sim = PropSimulator(cfg)
    prop_summaries = sim.simulate_from_trades(
        trades, risk_pcts=(0.25, 0.5, 1.0, 2.0)
    )
    by_risk = {s.risk_pct: s for s in prop_summaries}
    assert by_risk[2.0].blowup_rate > by_risk[0.5].blowup_rate
    assert by_risk[2.0].p2_pass_rate < 1.0
    assert by_risk[2.0].combined_pass_rate < by_risk[2.0].p1_pass_rate
    assert by_risk[2.0].funded_trailing_blowup_rate >= by_risk[0.5].funded_trailing_blowup_rate

    daily_returns = build_daily_returns_from_trades(trades, starting_balance=10_000.0)
    metrics = compute_metrics(trades, daily_returns, starting_balance=10_000.0)
    regimes = compute_regime_attribution(trades)
    prop_best = max(prop_summaries, key=lambda s: s.combined_pass_rate - s.blowup_rate)
    gates = evaluate_promotion_gates(
        "OOS",
        metrics,
        prop_best,
        stress2x_pf=1.20,
        plateau_pass_rate=0.90,  # Must still be FORBIDDEN on OOS!
        regimes=regimes,
        is_strategytune=True,
    )
    assert gates["G3"]["status"] == "FORBIDDEN"

    plateau_df = pd.DataFrame(
        [
            {"max_sl_points": 40.0, "min_rr": 2.5, "profit_factor": 1.35, "passed": True},
            {"max_sl_points": 40.0, "min_rr": 3.0, "profit_factor": 1.45, "passed": True},
            {"max_sl_points": 50.0, "min_rr": 2.5, "profit_factor": 1.28, "passed": True},
            {"max_sl_points": 50.0, "min_rr": 3.0, "profit_factor": 1.52, "passed": True},
        ]
    )
    html_path, md_path = generate_tearsheet(
        "LeonQT22 Manual Benchmark",
        tmp_path,
        trades=trades,
        metrics=metrics,
        prop_summaries=prop_summaries,
        regimes=regimes,
        gates=gates,
        plateau_df=plateau_df,
    )
    assert html_path.exists() and html_path.stat().st_size > 500
    assert md_path.exists() and md_path.stat().st_size > 300

    html_text = html_path.read_text(encoding="utf-8")
    md_text = md_path.read_text(encoding="utf-8")
    expected_pf = f"{metrics['profit_factor']:.2f}"
    for content in (html_text, md_text):
        for gate_id in ("G1", "G2", "G3", "G4", "G5", "G6", "G7"):
            assert gate_id in content
        assert "FORBIDDEN" in content
        assert "G7 Multi-Year Check:" in content and "ATTRIBUTION" in content
        assert "G7 Multi-Year Check: FAIL" not in content
        assert "36" in content
        assert expected_pf in content
        assert "A+" in content
        assert "NY_AM" in content or "NY AM" in content
        assert "NY_PM" in content or "NY PM" in content
        assert "0.25%" in content
        assert "2.00%" in content or "2.0%" in content
        assert "max_sl_points" in content
        assert "1.52" in content
    assert "Parameter Plateau Heatmap" in html_text
    assert "G7 Multi-Year Check: <strong>ATTRIBUTION</strong>" in html_text
    assert "(G7 Multi-Year Check: ATTRIBUTION)" in md_text


def test_evaluate_promotion_gates_matrix() -> None:
    pass_prop = PropSimSummary(
        risk_pct=0.5,
        p1_pass_rate=0.95,
        p2_pass_rate=0.95,
        combined_pass_rate=0.90,
        blowup_rate=0.08,
        pass_rate_60d=0.60,
        median_days_to_pass=45.0,
        funded_trailing_blowup_rate=0.05,
        funded_median_return_pct=12.0,
        passes_g4=True,
    )
    base_metrics = {
        "profit_factor": 1.45,
        "deflated_sharpe_ratio": 0.97,
        "by_grade": {
            "A+": {"total_trades": 50, "expectancy_r": 0.35},
            "B": {"total_trades": 20, "expectancy_r": 0.15},
        },
    }
    multi_year_regimes = {"passes_g7": True, "max_year_r_share": 0.42}

    # IS split: G2 diagnostic, G3 active, G6 N/A, G7 active
    is_gates = evaluate_promotion_gates(
        "IS",
        base_metrics,
        pass_prop,
        stress2x_pf=1.20,
        plateau_pass_rate=0.80,
        broker_parity={"passes_g6": True},
        regimes=multi_year_regimes,
        combined_is_wf_trades=120,
    )
    assert is_gates["G1"]["status"] == "PASS"
    assert is_gates["G2"]["status"] == "DIAGNOSTIC"
    assert is_gates["G3"]["status"] == "PASS"
    assert is_gates["G4"]["status"] == "PASS"
    assert is_gates["G5"]["status"] == "PASS"
    assert is_gates["G6"]["status"] == "N/A"
    assert is_gates["G7"]["status"] == "PASS"

    # WF split: G1 threshold 1.25, G2 active, G3 N/A, G6 active, G7 ATTRIBUTION
    wf_metrics = {**base_metrics, "profit_factor": 1.28}
    wf_gates = evaluate_promotion_gates(
        "WF",
        wf_metrics,
        pass_prop,
        stress2x_pf=1.10,
        plateau_pass_rate=0.90,
        broker_parity={"passes_g6": True},
        regimes=multi_year_regimes,
        combined_is_wf_trades=95,
    )
    assert wf_gates["G1"]["status"] == "FAIL"  # combined_is_wf_trades < 100
    assert wf_gates["G2"]["status"] == "PASS"
    assert wf_gates["G3"]["status"] == "N/A"
    assert wf_gates["G5"]["status"] == "FAIL"  # stress2x_pf < 1.15
    assert wf_gates["G6"]["status"] == "PASS"
    assert wf_gates["G7"]["status"] == "ATTRIBUTION"

    # WF standalone PF=1.28 passes when combined_is_wf_trades >= 100
    wf_ok = evaluate_promotion_gates(
        "WF",
        wf_metrics,
        pass_prop,
        stress2x_pf=1.15,
        combined_is_wf_trades=100,
    )
    assert wf_ok["G1"]["status"] == "PASS"
    assert wf_ok["G5"]["status"] == "PASS"

    # OOS split: G3 FORBIDDEN unconditionally, G2/G6/G7 active
    oos_gates = evaluate_promotion_gates(
        "OOS",
        {**base_metrics, "deflated_sharpe_ratio": 0.80},
        pass_prop,
        stress2x_pf=1.20,
        plateau_pass_rate=1.0,
        broker_parity={"trade_diff_pct": 12.0, "ic_pf": 1.4, "pep_pf": 1.4},
        regimes={"passes_g7": False, "max_year_r_share": 0.75},
    )
    assert oos_gates["G2"]["status"] == "FAIL"
    assert oos_gates["G3"]["status"] == "FORBIDDEN"
    assert oos_gates["G6"]["status"] == "FAIL"
    assert oos_gates["G7"]["status"] == "FAIL"

    # StrategyTune mode: G1 PF >= 1.30, G2 DIAGNOSTIC, G3 N/A, G7 ATTRIBUTION
    st_gates = evaluate_promotion_gates(
        "WF",
        {**base_metrics, "profit_factor": 1.31},
        pass_prop,
        stress2x_pf=1.20,
        regimes=multi_year_regimes,
        is_strategytune=True,
    )
    assert st_gates["G1"]["status"] == "PASS"
    assert st_gates["G2"]["status"] == "DIAGNOSTIC"
    assert st_gates["G3"]["status"] == "N/A"
    assert st_gates["G7"]["status"] == "ATTRIBUTION"

    # Negative A+ expectancy fails G1 even if overall PF >= 1.40
    neg_aplus = {
        **base_metrics,
        "by_grade": {"A+": {"total_trades": 10, "expectancy_r": -0.1}},
    }
    assert evaluate_promotion_gates(
        "IS", neg_aplus, pass_prop, stress2x_pf=1.20
    )["G1"]["status"] == "FAIL"

    # None max_year_r_share does not raise TypeError and formats as N/A
    none_share_is = evaluate_promotion_gates(
        "IS",
        base_metrics,
        pass_prop,
        stress2x_pf=1.20,
        regimes={"max_year_r_share": None, "passes_g7": False},
    )
    assert none_share_is["G7"]["status"] == "FAIL"
    assert none_share_is["G7"]["actual"] == "N/A"
    none_share_wf = evaluate_promotion_gates(
        "WF",
        base_metrics,
        pass_prop,
        stress2x_pf=1.20,
        regimes={"max_year_r_share": None, "passes_g7": False},
    )
    assert none_share_wf["G7"]["status"] == "ATTRIBUTION"
    assert none_share_wf["G7"]["actual"] == "N/A"


class _SequentialDayRng:
    def __init__(self, day_sequence: list[int]) -> None:
        self._seq = day_sequence
        self._idx = 0

    def integers(self, low: int, high: int, size: int) -> np.ndarray:
        val = self._seq[self._idx]
        self._idx += 1
        return np.full(size, val, dtype=np.int64)


def test_vectorized_funded_trailing_lock_static_dd_and_flat_day_padding() -> None:
    # (a) Vectorized _simulate_funded +6% EOD trailing lock:
    #     Day 1: +7% (107k -> hwm=107k, floor locks at 100k)
    #     Day 2: -3% (104k), Day 3: -3% (101k) -> survives (above 100k, each day < 4% daily DD)
    survive_pool = _DayPool(
        day_pnl_r=np.array([[7.0], [-3.0], [-3.0]], dtype=np.float64),
        day_mae_r=np.array([[0.0], [3.0], [3.0]], dtype=np.float64),
        day_active=np.array([[True], [True], [True]], dtype=bool),
    )
    sim_surv = PropSimulator(PropConfig(n_simulations=10, funded_horizon_days=3, seed=1))
    blowup_surv, med_ret_surv = sim_surv._simulate_funded(
        survive_pool, 1.0, 0.0, _SequentialDayRng([0, 1, 2])  # type: ignore[arg-type]
    )
    assert blowup_surv == 0.0
    assert med_ret_surv == pytest.approx(1.0)

    #     Day 4: -1.5% (99.5k <= 100k locked floor, even though < 4% daily DD and > 94k initial floor)
    breach_pool = _DayPool(
        day_pnl_r=np.array([[7.0], [-3.0], [-3.0], [-1.5]], dtype=np.float64),
        day_mae_r=np.array([[0.0], [3.0], [3.0], [1.5]], dtype=np.float64),
        day_active=np.array([[True], [True], [True], [True]], dtype=bool),
    )
    sim_breach = PropSimulator(PropConfig(n_simulations=10, funded_horizon_days=4, seed=1))
    blowup_breach, med_ret_breach = sim_breach._simulate_funded(
        breach_pool, 1.0, 0.0, _SequentialDayRng([0, 1, 2, 3])  # type: ignore[arg-type]
    )
    assert blowup_breach == 1.0
    assert med_ret_breach == pytest.approx(-0.5)

    # (b) static_max_dd_pct (8%) breached independently of daily_dd_pct (4%):
    #     Three consecutive -3% days = -9% total (never hits -4% intraday/daily DD).
    static_dd_trades = [_make_trade(i, i, -3.0, mae_pts=60.0, sl_points=20.0) for i in range(3)]
    static_res = PropSimulator(
        PropConfig(n_simulations=50, daily_dd_pct=4.0, static_max_dd_pct=8.0, seed=42)
    ).simulate_from_trades(
        static_dd_trades, risk_pcts=(1.0,), cost_jitter_r=0.0, max_challenge_days=20
    )[0]
    assert static_res.blowup_rate == 1.0
    assert static_res.combined_pass_rate == 0.0

    # (c) Flat-weekday padding in _build_day_pool:
    #     Monday 2024-01-08 (offset +6 from 2024-01-02) to Friday 2024-01-19 (offset +17) = 10 weekdays.
    spaced_trades = [_make_trade(0, 6, 3.0), _make_trade(1, 17, -1.0)]
    pool = _build_day_pool(spaced_trades)
    assert pool.n_days == 10
    assert int(pool.day_active.sum()) == 2
    assert int((~pool.day_active.any(axis=1)).sum()) == 8


def test_cli_benchmark_import_st_and_backtest_oos_guard(tmp_path: Path) -> None:
    out_bench = tmp_path / "bench"
    rc = cli_main(
        [
            "benchmark",
            "--benchmarks-dir",
            str(_BENCHMARKS_DIR),
            "--out-dir",
            str(out_bench),
            "--n-simulations",
            "200",
        ]
    )
    assert rc == 0
    assert (out_bench / "leonqt22_benchmark.html").exists()
    assert (out_bench / "leonqt22_benchmark.md").exists()
    assert (out_bench / "leonqt_benchmark.html").exists()
    assert (out_bench / "leonqt_benchmark.md").exists()

    out_st = tmp_path / "st"
    rc_st = cli_main(
        [
            "import-st",
            "--trades-json",
            str(_LEONQT22_PATH),
            "--title",
            "ST Import Check",
            "--out-dir",
            str(out_st),
            "--starting-balance",
            "10000",
            "--n-simulations",
            "200",
        ]
    )
    assert rc_st == 0
    assert (out_st / "st_import_check.html").exists()
    assert (out_st / "st_import_check.md").exists()

    # Backtest OOS lock check
    csv_path = tmp_path / "bars.csv"
    pd.DataFrame(
        {
            "timestamp": [
                "2023-06-01T12:00:00Z",
                "2023-06-01T12:15:00Z",
                "2023-06-01T12:30:00Z",
            ],
            "open": [14000.0, 14005.0, 14002.0],
            "high": [14010.0, 14008.0, 14009.0],
            "low": [13998.0, 14000.0, 13999.0],
            "close": [14005.0, 14002.0, 14007.0],
            "volume": [10.0, 12.0, 11.0],
        }
    ).to_csv(csv_path, index=False)

    # Backtest half-specified --start / --end must be rejected
    with pytest.raises(ValueError, match="Both --start and --end"):
        cli_main(
            [
                "backtest",
                "--csv",
                str(csv_path),
                "--start",
                "2023-06-01",
                "--out-dir",
                str(tmp_path / "bt_half"),
                "--registry",
                str(tmp_path / "reg.jsonl"),
            ]
        )
    with pytest.raises(ValueError, match="Both --start and --end"):
        cli_main(
            [
                "backtest",
                "--csv",
                str(csv_path),
                "--end",
                "2023-06-30",
                "--out-dir",
                str(tmp_path / "bt_half"),
                "--registry",
                str(tmp_path / "reg.jsonl"),
            ]
        )

    with pytest.raises(OOSLockError):
        cli_main(
            [
                "backtest",
                "--csv",
                str(csv_path),
                "--split",
                "OOS",
                "--out-dir",
                str(tmp_path / "bt_oos"),
                "--registry",
                str(tmp_path / "reg.jsonl"),
                "--n-simulations",
                "200",
            ]
        )

    reg_path = tmp_path / "reg.jsonl"
    out_bt = tmp_path / "bt_is"
    rc_bt = cli_main(
        [
            "backtest",
            "--csv",
            str(csv_path),
            "--split",
            "IS",
            "--out-dir",
            str(out_bt),
            "--registry",
            str(reg_path),
            "--tag",
            "cli_smoke",
            "--n-simulations",
            "200",
        ]
    )
    assert rc_bt == 0
    assert (out_bt / "cli_smoke.html").exists()
    assert (out_bt / "cli_smoke.md").exists()
    assert len(ExperimentRegistry(reg_path).load_all()) == 1
