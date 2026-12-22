from datetime import date, datetime, timedelta, timezone
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from scipy.stats import kurtosis, norm, skew

from quant_lab.config import CostConfig, StrategyConfig
from quant_lab.engine.sessions import get_us_eastern_offset
from quant_lab.strategies.base import TradeGrade, TradeRecord, TradeSessionBlock
from quant_lab.validation.data_splits import OOSLockError
from quant_lab.validation.metrics import (
    build_daily_returns_from_trades,
    compute_metrics,
    deflated_sharpe_ratio,
)
from quant_lab.validation.regimes import compute_regime_attribution
from quant_lab.validation.registry import ExperimentRegistry
from quant_lab.validation.sensitivity import run_sensitivity_grid
from quant_lab.validation.walk_forward import (
    run_quarterly_walk_forward,
    run_rolling_refit_audit,
)


def _qt_day_id_for_date(y: int, m: int, d: int) -> int:
    """Epoch day id matching sessions.py qt_day_id for a NY trading date."""
    return (date(y, m, d) - date(1970, 1, 1)).days


def _ny_to_utc_ms(y: int, m: int, d: int, hh: int, mm: int = 0) -> int:
    """Convert NY wall-clock date/time to UTC epoch ms accounting for DST."""
    approx_utc = int(datetime(y, m, d, hh, mm, tzinfo=timezone.utc).timestamp())
    offset = get_us_eastern_offset(approx_utc)
    return (approx_utc - offset * 3600) * 1000


def _make_trade(
    trade_id: str,
    day: tuple[int, int, int],
    *,
    realized_r: float,
    risk_usd: float = 500.0,
    grade: TradeGrade = "A+",
    session_block: TradeSessionBlock = "NY_AM",
    trade_num_in_day: int = 1,
    sl_points: float = 20.0,
    entry_hour: int = 10,
    exit_hour: int = 11,
) -> TradeRecord:
    y, m, d = day
    entry_ts = _ny_to_utc_ms(y, m, d, entry_hour, 0)
    exit_ts = _ny_to_utc_ms(y, m, d, exit_hour, 0)
    pnl_usd = realized_r * risk_usd
    return TradeRecord(
        trade_id=trade_id,
        side="Long",
        grade=grade,
        session_block=session_block,
        trade_num_in_day=trade_num_in_day,
        entry_ts_ms=entry_ts,
        exit_ts_ms=exit_ts,
        qt_day_id=_qt_day_id_for_date(y, m, d),
        entry_price=19000.0,
        exit_price=19000.0 + realized_r * sl_points,
        sl_price=19000.0 - sl_points,
        tp_price=19000.0 + 3.0 * sl_points,
        sl_points=sl_points,
        target_rr=3.0,
        risk_usd=risk_usd,
        pnl_usd=pnl_usd,
        realized_r=realized_r,
        exit_reason="TP" if realized_r > 0 else "SL",
    )


def _row(
    y: int,
    m: int,
    d: int,
    hh: int,
    mm: int,
    o: float,
    h: float,
    lo: float,
    c: float,
    v: float = 100.0,
) -> dict[str, float | int]:
    return {
        "ts_ms": _ny_to_utc_ms(y, m, d, hh, mm),
        "open": o,
        "high": h,
        "low": lo,
        "close": c,
        "volume": v,
    }


def _build_synthetic_setup_bars(day: tuple[int, int, int], *, prev_high: float = 19170.0) -> list[dict[str, float | int]]:
    """Create a complete NY trading day with one valid A+ Long trigger in NY_AM."""
    y, m, d = day
    base_dt = date(y, m, d)
    p1 = base_dt - timedelta(days=1)
    p2 = base_dt - timedelta(days=2)
    return [
        _row(p2.year, p2.month, p2.day, 18, 0, 19050.0, prev_high, 18950.0, 19050.0),
        _row(p1.year, p1.month, p1.day, 18, 0, 19070.0, 19090.0, 19050.0, 19070.0),
        _row(y, m, d, 0, 0, 19100.0, 19085.0, 19055.0, 19072.0),
        _row(y, m, d, 6, 0, 19072.0, 19080.0, 19060.0, 19072.0),
        _row(y, m, d, 7, 30, 19070.0, 19072.0, 19068.0, 19069.0),
        _row(y, m, d, 7, 45, 19069.0, 19070.0, 19041.0, 19062.0),
        _row(y, m, d, 8, 0, 19062.0, 19060.0, 19055.0, 19057.0),
        _row(y, m, d, 8, 15, 19057.0, 19071.0, 19056.0, 19070.0),
        # Next bar hits TP (19170) cleanly without hitting SL (19040)
        _row(y, m, d, 8, 30, 19070.0, 19175.0, 19065.0, 19165.0),
    ]


def test_registry_separates_selection_and_diagnostic_trial_counts(tmp_path: Path) -> None:
    log_path = tmp_path / "nested" / "dir" / "experiments.jsonl"
    reg = ExperimentRegistry(log_path)

    assert reg.selection_trial_count() == 0
    assert reg.load_all() == []

    id1 = reg.log_run(
        run_type="selection",
        split="IS",
        params={"max_sl_points": 50.0, "min_rr": 3.0},
        metrics={"sharpe_annual": 1.2, "profit_factor": 1.5},
        tag="is_baseline",
        script_hash="abc123",
    )
    id2 = reg.log_run(
        run_type="diagnostic",
        split="IS",
        params={"max_sl_points": 45.0, "min_rr": 3.0},
        metrics={"sharpe_annual": 1.1, "profit_factor": 1.4},
        tag="g3_sensitivity",
    )
    id3 = reg.log_run(
        run_type="selection",
        split="WF",
        params={"max_sl_points": 40.0, "min_rr": 3.5},
        metrics={"sharpe_annual": 1.35, "profit_factor": 1.65},
        tag="wf_check",
    )
    id4 = reg.log_run(
        run_type="diagnostic",
        split="OOS",
        params={"max_sl_points": 40.0, "min_rr": 3.5},
        metrics={"sharpe_annual": 0.9, "profit_factor": 1.3},
        tag="final_oos_eval",
    )

    assert len({id1, id2, id3, id4}) == 4
    assert log_path.exists()

    # Reload via fresh instance to confirm append-only persistence
    reloaded = ExperimentRegistry(log_path)
    assert reloaded.selection_trial_count() == 2

    rows = reloaded.load_all()
    assert len(rows) == 4
    assert [r["run_id"] for r in rows] == [id1, id2, id3, id4]
    assert [r["is_oos"] for r in rows] == [False, False, False, True]
    assert rows[0]["script_hash"] == "abc123"
    assert rows[0]["tag"] == "is_baseline"
    assert rows[0]["params"] == {"max_sl_points": 50.0, "min_rr": 3.0}
    for row in rows:
        parsed_dt = datetime.fromisoformat(row["timestamp_utc"])
        assert parsed_dt.tzinfo is not None

    with pytest.raises(ValueError, match="run_type"):
        reg.log_run(
            run_type="invalid",  # type: ignore[arg-type]
            split="IS",
            params={},
            metrics={},
            tag="bad",
        )
    with pytest.raises(ValueError, match="split"):
        reg.log_run(
            run_type="selection",
            split="BAD",  # type: ignore[arg-type]
            params={},
            metrics={},
            tag="bad",
        )


def test_deflated_sharpe_penalizes_high_trial_count() -> None:
    rng = np.random.default_rng(123)
    # 252 NY trading days with realistic flat (0.0) days (~60% flat) and positive edge
    active_mask = rng.random(252) > 0.60
    raw = rng.normal(loc=0.004, scale=0.007, size=252)
    daily = np.where(active_mask, raw, 0.0)

    dsr_1 = deflated_sharpe_ratio(daily, n_trials=1)
    dsr_10 = deflated_sharpe_ratio(daily, n_trials=10)
    dsr_100 = deflated_sharpe_ratio(daily, n_trials=100)
    dsr_1000 = deflated_sharpe_ratio(daily, n_trials=1000)

    assert 0.0 <= dsr_1000 < dsr_100 < dsr_10 < dsr_1 <= 1.0

    # Verify exact Bailey & López de Prado (2014) formula numerically
    t_len = len(daily)
    sr = float(np.mean(daily) / np.std(daily, ddof=1))
    g3 = float(skew(daily, bias=False))
    g4 = float(kurtosis(daily, fisher=False, bias=False))
    gamma = 0.5772156649
    sr_std = 1.0 / math.sqrt(t_len - 1)
    n_trials = 50
    sr_star = sr_std * (
        (1.0 - gamma) * float(norm.ppf(1.0 - 1.0 / n_trials))
        + gamma * float(norm.ppf(1.0 - 1.0 / (n_trials * math.e)))
    )
    denom = math.sqrt(max(1e-12, (1.0 - g3 * sr + ((g4 - 1.0) / 4.0) * sr**2) / (t_len - 1)))
    expected_50 = float(norm.cdf((sr - sr_star) / denom))
    assert deflated_sharpe_ratio(daily, n_trials=n_trials) == pytest.approx(expected_50, abs=1e-9)

    # Custom sr_trials_std and sr_benchmark
    dsr_custom = deflated_sharpe_ratio(daily, n_trials=50, sr_benchmark=0.05, sr_trials_std=0.02)
    assert 0.0 <= dsr_custom <= 1.0
    assert dsr_custom < dsr_1

    # Edge cases: short series, zero variance, constant non-zero array, invalid n_trials
    assert deflated_sharpe_ratio(np.array([0.01, -0.01, 0.02, 0.0]), n_trials=1) == 0.0
    assert deflated_sharpe_ratio(np.zeros(50), n_trials=1) == 0.0
    assert deflated_sharpe_ratio(np.full(20, 0.001), n_trials=1) == 0.0
    with pytest.raises(ValueError, match="n_trials"):
        deflated_sharpe_ratio(daily, n_trials=0)

    # Verify build_daily_returns_from_trades + compute_metrics strict separation
    trades = [
        _make_trade("T1", (2024, 1, 2), realized_r=3.0, grade="A+", session_block="NY_AM", trade_num_in_day=1),
        _make_trade("T2", (2024, 1, 2), realized_r=-1.0, grade="B", session_block="NY_PM", trade_num_in_day=2, risk_usd=250.0, entry_hour=14, exit_hour=15),
        _make_trade("T3", (2024, 1, 4), realized_r=3.0, grade="A+", session_block="NY_AM", trade_num_in_day=1),
        _make_trade("T4", (2024, 1, 5), realized_r=-1.0, grade="MANUAL", session_block="OTHER", trade_num_in_day=3),
        _make_trade("T5", (2024, 1, 8), realized_r=-1.0, grade="B", session_block="NY_PM", trade_num_in_day=2, risk_usd=250.0, entry_hour=14, exit_hour=15),
    ]
    dr = build_daily_returns_from_trades(trades, starting_balance=100_000.0, start_date="2024-01-01", end_date="2024-01-12")
    assert "2024-01-03" in dr.index  # Flat Wednesday
    assert dr["2024-01-03"] == 0.0
    assert dr["2024-01-02"] == pytest.approx((1500.0 - 250.0) / 100_000.0)

    m_low = compute_metrics(trades, dr, starting_balance=100_000.0, selection_trials=1)
    m_high = compute_metrics(trades, dr, starting_balance=100_000.0, selection_trials=500)

    required_keys = {
        "total_trades",
        "wins",
        "losses",
        "win_rate",
        "profit_factor",
        "expectancy_r",
        "total_r",
        "net_pnl_usd",
        "return_pct",
        "avg_win_r",
        "avg_loss_r",
        "avg_sl_pts",
        "sharpe_annual",
        "sortino_annual",
        "max_dd_pct",
        "calmar",
        "ulcer_index",
        "max_consec_losses",
        "deflated_sharpe_ratio",
        "by_grade",
        "by_session",
        "by_trade_num",
    }
    assert required_keys.issubset(m_low.keys())
    assert m_low["total_trades"] == 5
    assert m_low["wins"] == 2
    assert m_low["losses"] == 3
    assert m_low["max_consec_losses"] == 2
    assert m_low["deflated_sharpe_ratio"] > m_high["deflated_sharpe_ratio"]

    # Strict separation: MANUAL/OTHER/3 must NOT leak into canonical buckets
    assert set(m_low["by_grade"].keys()) == {"A+", "B"}
    assert m_low["by_grade"]["A+"]["total_trades"] == 2
    assert m_low["by_grade"]["B"]["total_trades"] == 2
    assert set(m_low["by_session"].keys()) == {"NY_AM", "NY_PM"}
    assert m_low["by_session"]["NY_AM"]["total_trades"] == 2
    assert m_low["by_session"]["NY_PM"]["total_trades"] == 2
    assert set(m_low["by_trade_num"].keys()) == {1, 2}
    assert m_low["by_trade_num"][1]["total_trades"] == 2
    assert m_low["by_trade_num"][2]["total_trades"] == 2

    empty_dr = build_daily_returns_from_trades([], starting_balance=100_000.0)
    assert empty_dr.empty


def test_sensitivity_grid_always_forbids_locked_oos(tmp_path: Path) -> None:
    empty_bars = pd.DataFrame(columns=["ts_ms", "open", "high", "low", "close", "volume"])
    cfg = StrategyConfig()
    cost = CostConfig()

    for forbidden_end in ("2025-01-01", "2025-06-30", "2026-12-20"):
        with pytest.raises(OOSLockError, match="permanently forbidden"):
            run_sensitivity_grid(
                empty_bars,
                cfg,
                cost,
                start="2024-01-01",
                end=forbidden_end,
                param_axes={"max_sl_points": [40.0, 50.0]},
            )

    # Valid IS sensitivity sweep logs diagnostic runs only (selection_trial_count stays 0)
    # Include a 2025 bar with extreme price to prove bars > end are never fed to the simulator
    rows = _build_synthetic_setup_bars((2023, 7, 10), prev_high=19170.0)
    rows.append(_row(2025, 1, 2, 10, 0, 21000.0, 21050.0, 20950.0, 21010.0))
    bars = pd.DataFrame(rows)
    reg = ExperimentRegistry(tmp_path / "sens.jsonl")
    res = run_sensitivity_grid(
        bars,
        StrategyConfig(min_sl_points=5.0, sl_buffer_pts=1.0, min_rr=3.0),
        CostConfig(),
        start="2023-07-01",
        end="2023-07-31",
        param_axes={"max_sl_points": [20.0, 50.0], "min_rr": [2.5, 3.0]},
        registry=reg,
    )
    assert res["total_cells"] == 4
    assert len(res["grid_df"]) == 4
    assert res["passing_cells"] == 2  # max_sl_points=50 passes (sl~31.25), max_sl_points=20 skips (0 trades)
    assert res["plateau_pass_rate"] == pytest.approx(0.5)
    assert res["passes_g3"] is False
    assert reg.selection_trial_count() == 0
    assert len(reg.load_all()) == 4
    assert all(r["run_type"] == "diagnostic" for r in reg.load_all())

    # Rolling refit audit MUST block any bars >= 2025-01-01 via assert_range_allowed
    with pytest.raises(OOSLockError):
        run_rolling_refit_audit(bars, [cfg], cost)

    # Quarterly walk-forward MUST block Locked OOS years (>= 2025) by default
    with pytest.raises(OOSLockError):
        run_quarterly_walk_forward(empty_bars, cfg, cost, year=2025)

    # Quarterly walk-forward runs cleanly across Q1–Q4 with warmup and slices trades per quarter
    wf_rows = _build_synthetic_setup_bars((2024, 2, 12), prev_high=19170.0)
    wf_rows.extend(_build_synthetic_setup_bars((2024, 8, 12), prev_high=19170.0))
    wf_res = run_quarterly_walk_forward(
        pd.DataFrame(wf_rows),
        StrategyConfig(min_sl_points=5.0, max_sl_points=50.0, sl_buffer_pts=1.0, min_rr=3.0),
        CostConfig(),
        year=2024,
    )
    assert set(wf_res["quarters"].keys()) == {"Q1", "Q2", "Q3", "Q4"}
    assert wf_res["quarters"]["Q1"]["wins"] == 1
    assert wf_res["quarters"]["Q2"]["total_trades"] == 0
    assert wf_res["quarters"]["Q3"]["wins"] == 1
    assert wf_res["quarters"]["Q4"]["total_trades"] == 0
    assert wf_res["profitable_quarters"] == 2
    assert wf_res["year"]["total_trades"] == 2

    # Rolling refit audit works strictly inside 2020–2024
    rf_rows: list[dict[str, float | int]] = []
    for day in ((2020, 7, 13), (2021, 7, 12), (2022, 7, 11), (2023, 7, 10), (2024, 7, 8)):
        rf_rows.extend(_build_synthetic_setup_bars(day, prev_high=19170.0))
    rf_res = run_rolling_refit_audit(
        pd.DataFrame(rf_rows),
        [
            StrategyConfig(min_sl_points=5.0, max_sl_points=20.0, sl_buffer_pts=1.0, min_rr=3.0),
            StrategyConfig(min_sl_points=5.0, max_sl_points=50.0, sl_buffer_pts=1.0, min_rr=3.0),
        ],
        CostConfig(),
    )
    assert len(rf_res["folds"]) == 3
    assert len(rf_res["stitched_oos_trades"]) == 3
    assert rf_res["wfe"] > 0.0


def test_regime_attribution_flags_single_year_concentration() -> None:
    concentrated = [
        _make_trade("C1", (2021, 3, 1), realized_r=10.0),
        _make_trade("C2", (2022, 3, 1), realized_r=1.0, session_block="NY_PM", grade="B", trade_num_in_day=2),
        _make_trade("C3", (2023, 3, 1), realized_r=1.0),
    ]
    res_conc = compute_regime_attribution(concentrated)
    assert res_conc["max_year_r_share"] == pytest.approx(10.0 / 12.0)
    assert res_conc["passes_g7"] is False
    assert set(res_conc["year"].keys()) == {2021, 2022, 2023}
    assert set(res_conc["session_block"].keys()) == {"NY_AM", "NY_PM"}
    assert set(res_conc["grade"].keys()) == {"A+", "B"}
    assert set(res_conc["trade_num_in_day"].keys()) == {1, 2}
    assert "day_of_week" in res_conc
    assert "atr_tercile" not in res_conc
    assert "h4_regime" not in res_conc

    balanced = [
        _make_trade("B1", (2021, 3, 1), realized_r=4.0),
        _make_trade("B2", (2022, 3, 1), realized_r=4.0),
        _make_trade("B3", (2023, 3, 1), realized_r=4.0),
    ]
    res_bal = compute_regime_attribution(balanced)
    assert res_bal["max_year_r_share"] == pytest.approx(1.0 / 3.0)
    assert res_bal["passes_g7"] is True

    # Single year and multi-year negative net R return 0.0 and fail G7
    single_year = [_make_trade("S1", (2023, 5, 1), realized_r=5.0)]
    res_single = compute_regime_attribution(single_year)
    assert res_single["max_year_r_share"] == 0.0
    assert res_single["passes_g7"] is False

    neg_multi = [
        _make_trade("N1", (2021, 5, 1), realized_r=2.0),
        _make_trade("N2", (2022, 5, 1), realized_r=-5.0),
    ]
    res_neg = compute_regime_attribution(neg_multi)
    assert res_neg["max_year_r_share"] == 0.0
    assert res_neg["passes_g7"] is False

    # Two years where one negative year leaves small positive net R -> share > 1.0, fails G7
    skewed_neg = [
        _make_trade("K1", (2021, 5, 1), realized_r=10.0),
        _make_trade("K2", (2022, 5, 1), realized_r=-2.0),
    ]
    res_skew = compute_regime_attribution(skewed_neg)
    assert res_skew["max_year_r_share"] == pytest.approx(10.0 / 8.0)
    assert res_skew["passes_g7"] is False

    # With bars supplied: verify atr_tercile and h4_regime are populated causally
    start_utc = datetime(2024, 1, 1, 0, 0, tzinfo=timezone.utc)
    bar_rows: list[dict[str, float | int]] = []
    price = 19000.0
    # 120 hourly bars (~5 days -> 30 H4 bars): first half low-vol choppy, second half high-vol trend
    for i in range(120):
        ts_ms = int((start_utc + timedelta(hours=i)).timestamp() * 1000)
        if i < 60:
            amp = 5.0
            drift = 4.0 if i % 2 == 0 else -4.0
        else:
            amp = 40.0
            drift = 25.0
        o = price
        c = price + drift
        h = max(o, c) + amp * 0.5
        lo = min(o, c) - amp * 0.5
        bar_rows.append({"ts_ms": ts_ms, "open": o, "high": h, "low": lo, "close": c, "volume": 100.0})
        price = c

    regime_trades = [
        TradeRecord(
            trade_id="R1",
            side="Long",
            grade="A+",
            session_block="NY_AM",
            trade_num_in_day=1,
            entry_ts_ms=int((start_utc + timedelta(hours=25)).timestamp() * 1000),
            exit_ts_ms=int((start_utc + timedelta(hours=26)).timestamp() * 1000),
            qt_day_id=_qt_day_id_for_date(2024, 1, 2),
            entry_price=19000.0,
            exit_price=19060.0,
            sl_price=18980.0,
            tp_price=19060.0,
            sl_points=20.0,
            target_rr=3.0,
            risk_usd=500.0,
            pnl_usd=1500.0,
            realized_r=3.0,
            exit_reason="TP",
        ),
        TradeRecord(
            trade_id="R2",
            side="Long",
            grade="A+",
            session_block="NY_AM",
            trade_num_in_day=1,
            entry_ts_ms=int((start_utc + timedelta(hours=115)).timestamp() * 1000),
            exit_ts_ms=int((start_utc + timedelta(hours=116)).timestamp() * 1000),
            qt_day_id=_qt_day_id_for_date(2024, 1, 5),
            entry_price=20000.0,
            exit_price=19960.0,
            sl_price=19960.0,
            tp_price=20120.0,
            sl_points=40.0,
            target_rr=3.0,
            risk_usd=500.0,
            pnl_usd=-500.0,
            realized_r=-1.0,
            exit_reason="SL",
        ),
    ]
    res_bars = compute_regime_attribution(regime_trades, bars=pd.DataFrame(bar_rows))
    assert "atr_tercile" in res_bars
    assert "h4_regime" in res_bars
    assert set(res_bars["atr_tercile"].keys()).issubset({"LOW_VOL", "MID_VOL", "HIGH_VOL"})
    assert res_bars["atr_tercile"]["LOW_VOL"]["count"] >= 1
    assert res_bars["atr_tercile"]["HIGH_VOL"]["count"] >= 1
    assert "TREND" in res_bars["h4_regime"]


def test_registry_sanitizes_non_finite_floats_strict_rfc8259(tmp_path: Path) -> None:
    log_path = tmp_path / "strict_rfc.jsonl"
    reg = ExperimentRegistry(log_path)

    reg.log_run(
        run_type="diagnostic",
        split="IS",
        params={
            "nested": {
                "pos_inf": math.inf,
                "neg_inf": -math.inf,
                "nan_val": float("nan"),
                "np_nan": np.float64("nan"),
                "np_inf": np.float64("inf"),
                "finite_list": [1.5, math.inf, (float("nan"), -math.inf)],
            }
        },
        metrics={
            "profit_factor": math.inf,
            "calmar": -math.inf,
            "sharpe_annual": float("nan"),
            "win_rate": 0.5,
        },
        tag="non_finite_test",
    )

    def _reject_constant(token: str) -> None:
        raise AssertionError(f"Non-RFC-8259 JSON token emitted: {token}")

    raw_line = log_path.read_text(encoding="utf-8").strip()
    parsed = json.loads(raw_line, parse_constant=_reject_constant)

    assert parsed["metrics"]["profit_factor"] is None
    assert parsed["metrics"]["calmar"] is None
    assert parsed["metrics"]["sharpe_annual"] is None
    assert parsed["metrics"]["win_rate"] == pytest.approx(0.5)
    nested = parsed["params"]["nested"]
    assert nested["pos_inf"] is None
    assert nested["neg_inf"] is None
    assert nested["nan_val"] is None
    assert nested["np_nan"] is None
    assert nested["np_inf"] is None
    assert nested["finite_list"] == [1.5, None, [None, None]]
