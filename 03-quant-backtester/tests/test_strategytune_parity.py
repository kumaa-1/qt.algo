"""Two-tier cross-engine parity tests: Python engine vs StrategyTune IC Markets."""

from pathlib import Path

import pandas as pd
import pytest

from quant_lab.config import CostConfig, StrategyConfig
from quant_lab.engine.cost_model import CostModel
from quant_lab.engine.sessions import _civil_from_days, get_us_eastern_offset
from quant_lab.engine.simulator import BacktestSimulator
from quant_lab.engine.strategytune_importer import (
    import_strategytune_trades,
    load_chart_data_fixture,
)
from quant_lab.strategies.base import Bar, SignalEvent, TradeRecord
from quant_lab.strategies.ny_amdx import NyAmdxStrategy
from quant_lab.validation.parity import (
    check_tier1_logic_parity,
    check_tier2_live_feed_parity,
)

_PKG_ROOT = Path(__file__).resolve().parents[1]
_PROJECTS_ROOT = _PKG_ROOT.parent
_FIXTURE_PATH = (
    _PROJECTS_ROOT / "02-strategytune-algo" / "runs" / "icmarkets_m15_parity_fixture.json"
)
_ST7_PATH = (
    _PROJECTS_ROOT / "02-strategytune-algo" / "runs" / "st_v1_2023_06_01_15_trades.json"
)
_ST_2023_PATH = (
    _PROJECTS_ROOT / "02-strategytune-algo" / "runs" / "st_v1_2023_icmarkets_trades.json"
)
_PARQUET_15M = _PKG_ROOT / "data" / "processed" / "bars_15m.parquet"
_JUNE_START_MS = int(pd.Timestamp("2023-06-01", tz="UTC").timestamp() * 1000)


def _qt_day_date_str(qt_day_id: int) -> str:
    y, m, d = _civil_from_days(qt_day_id)
    return f"{y:04d}-{m:02d}-{d:02d}"


def _run_fixture_signals(spread_pts: float) -> list[SignalEvent]:
    bars = load_chart_data_fixture(_FIXTURE_PATH)
    cost_model = CostModel(
        CostConfig(
            spread_ny_am=spread_pts,
            spread_ny_open=spread_pts,
            spread_ny_pm=spread_pts,
            commission_rt_pts=0.0,
            slippage_per_side_pts=0.0,
        )
    )
    strat = NyAmdxStrategy(StrategyConfig())
    signals: list[SignalEvent] = []
    for ts, o, h, l, c, v in zip(
        bars["ts_ms"].tolist(),
        bars["open"].tolist(),
        bars["high"].tolist(),
        bars["low"].tolist(),
        bars["close"].tolist(),
        bars["volume"].tolist(),
    ):
        ts_sec = int(ts) // 1000
        ny_sec = (ts_sec + get_us_eastern_offset(ts_sec) * 3600) % 86400
        ev = strat.on_bar(
            Bar(int(ts), float(o), float(h), float(l), float(c), float(v)),
            cost_model.spread_at(ny_sec // 3600, (ny_sec % 3600) // 60),
        )
        if isinstance(ev, SignalEvent) and int(ts) >= _JUNE_START_MS:
            signals.append(ev)
    return signals


def test_tier1_exact_logic_parity_zero_spread_with_borderline_rr_shift() -> None:
    py_signals = _run_fixture_signals(spread_pts=0.0)
    st_trades = import_strategytune_trades(_ST7_PATH, starting_balance=100_000.0)

    res = check_tier1_logic_parity(
        py_signals,
        st_trades,
        tol_pts=0.2,
        tol_ms=900_000,
        allow_next_target_on_borderline_rr=True,
    )

    assert res["passed"] is True, res["mismatches"]
    assert res["count_py"] == 7
    assert res["count_st"] == 7
    assert res["matched_count"] == 7
    assert res["max_sl_diff_pts"] == pytest.approx(0.0, abs=1e-6)
    assert res["exact_tp_count"] == 6
    assert len(res["borderline_rr_tp_shifts"]) == 1
    shift = res["borderline_rr_tp_shifts"][0]
    assert shift["py_tp"] == pytest.approx(14401.7, abs=0.1)
    assert shift["st_tp"] == pytest.approx(14392.4, abs=0.1)
    assert shift["py_tp_rr_at_st_entry"] < 3.0
    assert shift["st_tp_rr_at_st_entry"] >= 3.0

    # Strict mode without borderline RR allowance must flag that TP shift.
    strict = check_tier1_logic_parity(
        py_signals,
        st_trades,
        tol_pts=0.2,
        tol_ms=900_000,
        allow_next_target_on_borderline_rr=False,
    )
    assert strict["passed"] is False
    assert any("TP" in msg for msg in strict["mismatches"])


def test_tier1_exact_logic_parity_empirical_p50_spread_zero_shifts() -> None:
    py_signals = _run_fixture_signals(spread_pts=1.0)
    st_trades = import_strategytune_trades(_ST7_PATH, starting_balance=100_000.0)

    res = check_tier1_logic_parity(
        py_signals,
        st_trades,
        tol_pts=0.2,
        tol_ms=900_000,
        allow_next_target_on_borderline_rr=False,
    )

    assert res["passed"] is True, res["mismatches"]
    assert res["count_py"] == 7
    assert res["count_st"] == 7
    assert res["matched_count"] == 7
    assert res["exact_tp_count"] == 7
    assert res["borderline_rr_tp_shifts"] == []
    assert res["max_sl_diff_pts"] == pytest.approx(0.0, abs=1e-6)
    assert res["max_tp_diff_pts"] == pytest.approx(0.0, abs=1e-6)
    assert res["max_ts_diff_ms"] <= 1_000


def test_tier2_live_feed_parity_full_year_2023() -> None:
    if not _PARQUET_15M.exists():
        pytest.skip(f"Market parquet not staged: {_PARQUET_15M}")

    bars = pd.read_parquet(_PARQUET_15M)
    end_excl_ms = int(pd.Timestamp("2024-01-01", tz="UTC").timestamp() * 1000)
    bars_is = bars.loc[bars["ts_ms"] < end_excl_ms].reset_index(drop=True)

    res_bt = BacktestSimulator(
        StrategyConfig(),
        CostConfig(
            spread_ny_am=1.0,
            spread_ny_open=1.0,
            spread_ny_pm=1.0,
            commission_rt_pts=0.0,
            slippage_per_side_pts=0.0,
        ),
        starting_balance=100_000.0,
    ).run(bars_is)
    py_2023 = [t for t in res_bt.trades if "2023-01-01" <= _qt_day_date_str(t.qt_day_id) <= "2023-12-31"]
    st_2023 = import_strategytune_trades(_ST_2023_PATH, starting_balance=100_000.0)

    res = check_tier2_live_feed_parity(
        py_2023,
        st_2023,
        max_count_diff_pct=0.15,
        max_grade_diff_pct=0.10,
        max_pf_diff=0.25,
    )

    assert res["passed"] is True, res["mismatches"]
    assert res["st_count"] == 154
    assert res["count_diff_pct"] <= 0.15
    assert res["grade_diff_pct"] <= 0.10
    assert res["pf_diff"] <= 0.25


def _synth_signal(
    idx: int,
    *,
    ts_ms: int = 1_700_000_000_000,
    side: str = "Long",
    grade: str = "A+",
    entry: float = 15_000.0,
    sl: float = 14_980.0,
    tp: float = 15_060.0,
) -> SignalEvent:
    sl_pts = abs(entry - sl)
    return SignalEvent(
        ts_ms=ts_ms + idx * 3_600_000,
        qt_day_id=19_675,
        side=side,  # type: ignore[arg-type]
        grade=grade,  # type: ignore[arg-type]
        risk_mult=1.0 if grade == "A+" else 0.5,
        session_block="NY_AM",
        quarter_90m=2,
        expected_entry_price=entry,
        sl_price=sl,
        tp_price=tp,
        sl_points=sl_pts,
        target_rr=abs(tp - entry) / sl_pts,
        htf_reaction_kind="PDL",
        target_kind="PDH",
        trade_num_in_day=1,
    )


def _synth_trade(
    idx: int,
    *,
    entry_ts_ms: int = 1_700_000_900_000,
    side: str = "Long",
    grade: str = "MANUAL",
    entry: float = 15_000.0,
    sl: float = 14_980.0,
    tp: float = 15_060.0,
    risk_usd: float = 500.0,
    pnl_usd: float = 1500.0,
) -> TradeRecord:
    sl_pts = abs(entry - sl)
    return TradeRecord(
        trade_id=f"T{idx}",
        side=side,  # type: ignore[arg-type]
        grade=grade,  # type: ignore[arg-type]
        session_block="NY_AM",
        trade_num_in_day=1,
        entry_ts_ms=entry_ts_ms + idx * 3_600_000,
        exit_ts_ms=entry_ts_ms + idx * 3_600_000 + 900_000,
        qt_day_id=19_675,
        entry_price=entry,
        exit_price=tp if pnl_usd > 0 else sl,
        sl_price=sl,
        tp_price=tp,
        sl_points=sl_pts,
        target_rr=abs(tp - entry) / sl_pts if sl_pts > 0 else 0.0,
        risk_usd=risk_usd,
        pnl_usd=pnl_usd,
        realized_r=pnl_usd / risk_usd if risk_usd > 0 else 0.0,
        exit_reason="TP" if pnl_usd > 0 else "SL",
    )


def test_tier1_synthetic_mismatches_fail() -> None:
    sig = _synth_signal(0)
    ok_trade = _synth_trade(0)
    assert check_tier1_logic_parity([sig], [ok_trade])["passed"] is True

    # Count mismatch
    count_res = check_tier1_logic_parity([sig, _synth_signal(1)], [ok_trade])
    assert count_res["passed"] is False
    assert any("count" in m.lower() for m in count_res["mismatches"])

    # SL mismatch (> 0.2 pts)
    sl_res = check_tier1_logic_parity([sig], [_synth_trade(0, sl=14_979.0)])
    assert sl_res["passed"] is False
    assert any("SL" in m for m in sl_res["mismatches"])

    # Side mismatch
    side_res = check_tier1_logic_parity([sig], [_synth_trade(0, side="Short")])
    assert side_res["passed"] is False
    assert any("side" in m.lower() for m in side_res["mismatches"])

    # Grade mismatch (inferred B vs A+)
    grade_res = check_tier1_logic_parity([sig], [_synth_trade(0, risk_usd=250.0)])
    assert grade_res["passed"] is False
    assert any("grade" in m.lower() for m in grade_res["mismatches"])

    # Unexplainable TP mismatch (entry_diff == 0)
    tp_res = check_tier1_logic_parity([sig], [_synth_trade(0, tp=15_090.0)])
    assert tp_res["passed"] is False
    assert any("TP" in m for m in tp_res["mismatches"])

    # Unexplainable TP mismatch even when entry drifted slightly (py_tp is still >= 3.0R)
    tp_drift_res = check_tier1_logic_parity(
        [sig], [_synth_trade(0, entry=14_999.5, tp=15_090.0)]
    )
    assert tp_drift_res["passed"] is False
    assert any("TP" in m for m in tp_drift_res["mismatches"])

    # Large bogus entry offset (20 pts > max_borderline_entry_diff_pts=5.0) must FAIL
    # even though py_tp crosses below 3.0R at the bogus fill price and st_tp is >= 3.0R.
    bogus_fill_res = check_tier1_logic_parity(
        [sig],
        [_synth_trade(0, entry=15_020.0, sl=14_980.0, tp=15_160.0)],
        allow_next_target_on_borderline_rr=True,
    )
    assert bogus_fill_res["passed"] is False
    assert bogus_fill_res["borderline_rr_tp_shifts"] == []
    assert any("TP" in m for m in bogus_fill_res["mismatches"])

    # Small valid borderline RR shift (1.0 pt <= 5.0) with py_tp crossing 3.0R -> 2.86R passes.
    valid_shift_res = check_tier1_logic_parity(
        [sig],
        [_synth_trade(0, entry=15_001.0, sl=14_980.0, tp=15_070.0)],
        allow_next_target_on_borderline_rr=True,
    )
    assert valid_shift_res["passed"] is True, valid_shift_res["mismatches"]
    assert len(valid_shift_res["borderline_rr_tp_shifts"]) == 1

    # Same small entry shift fails if py_tp was already < 3.0R at py_entry.
    sub_min_sig = _synth_signal(0, entry=15_000.0, sl=14_980.0, tp=15_059.0)
    sub_min_res = check_tier1_logic_parity(
        [sub_min_sig],
        [_synth_trade(0, entry=15_001.0, sl=14_980.0, tp=15_070.0)],
        allow_next_target_on_borderline_rr=True,
    )
    assert sub_min_res["passed"] is False
    assert sub_min_res["borderline_rr_tp_shifts"] == []


def test_tier2_synthetic_mismatches_fail() -> None:
    py_base = [
        _synth_trade(i, grade="A+", risk_usd=500.0, pnl_usd=1500.0 if i % 2 == 0 else -500.0)
        for i in range(10)
    ]
    st_base = [
        _synth_trade(i, grade="MANUAL", risk_usd=500.0, pnl_usd=1500.0 if i % 2 == 0 else -500.0)
        for i in range(10)
    ]
    assert check_tier2_live_feed_parity(py_base, st_base)["passed"] is True

    # Count divergence (> 15%)
    count_res = check_tier2_live_feed_parity(py_base[:7], st_base)
    assert count_res["passed"] is False
    assert any("count" in m.lower() for m in count_res["mismatches"])

    # Grade mix divergence (> 10%)
    st_mostly_b = [
        _synth_trade(
            i,
            grade="MANUAL",
            risk_usd=250.0 if i < 5 else 500.0,
            pnl_usd=1500.0 if i % 2 == 0 else -500.0,
        )
        for i in range(10)
    ]
    grade_res = check_tier2_live_feed_parity(py_base, st_mostly_b)
    assert grade_res["passed"] is False
    assert any("grade" in m.lower() for m in grade_res["mismatches"])

    # Profit factor divergence (> 0.25)
    st_bad_pf = [
        _synth_trade(i, grade="MANUAL", risk_usd=500.0, pnl_usd=1500.0 if i < 2 else -500.0)
        for i in range(10)
    ]
    pf_res = check_tier2_live_feed_parity(py_base, st_bad_pf)
    assert pf_res["passed"] is False
    assert any("pf" in m.lower() for m in pf_res["mismatches"])
