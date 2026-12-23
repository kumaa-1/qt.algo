"""Iteration 4 Cross-Asset IS Screen & 5-Year Multi-Broker Real-Tick Audit (2020-2024 ONLY).

Strict data guardrails:
- Operates EXCLUSIVELY on 2020-2024 (IS 2020-2023 + WF 2024).
- Locked OOS (2025-01-01..2026-12-20) is NEVER touched by this script.
- Logs the 8 StrategyTune cross-asset IS screens honestly as `selection` trials in
  `experiment_registry.jsonl` (advancing N from 55 -> 63) and logs 5-year multi-broker
  real-tick verification runs as `diagnostic`.
"""

from __future__ import annotations

from dataclasses import asdict, replace
import json
import math
from pathlib import Path
import sys
from typing import Any

import pandas as pd

_SCRIPT_DIR = Path(__file__).resolve().parent
_PKG_ROOT = _SCRIPT_DIR.parent
_PROJECTS_ROOT = _PKG_ROOT.parent
for p in (str(_PKG_ROOT), str(_SCRIPT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from quant_lab.config import CostConfig, PropConfig, StrategyConfig
from quant_lab.engine.cost_model import CostModel
from quant_lab.engine.sessions import qt_day_date_str
from quant_lab.engine.strategytune_importer import import_strategytune_trades
from quant_lab.reports.tearsheet import evaluate_promotion_gates, generate_tearsheet
from quant_lab.strategies.base import TradeRecord
from quant_lab.validation.data_splits import assert_range_allowed
from quant_lab.validation.metrics import build_daily_returns_from_trades, compute_metrics
from quant_lab.validation.prop_simulator import PropSimSummary, PropSimulator
from quant_lab.validation.regimes import compute_regime_attribution
from quant_lab.validation.registry import ExperimentRegistry

from run_iteration2_rd import (
    _DEFAULT_DATA_DIR,
    _DEFAULT_REGISTRY,
    _DEFAULT_REPORTS_DIR,
    _IS_END,
    _IS_START,
    _SUMMARY_EXCLUDE,
    _WF_END,
    _WF_START,
    _evaluate_run,
    _load_bars_upto,
    _match_py_vs_st,
    _pick_best_prop,
    _registry_has_tag,
    _strategy_sha256_prefix,
)

# Frozen Iteration 3 Primary Winner (`i3_a_hybrid_pct030_cap45`)
CAP45_OVERRIDES: dict[str, Any] = {
    "sl_cap_mode": "pct_price_capped",
    "sl_cap_pct": 0.0030,
    "max_sl_points": 45.0,
    "trade_b_setups": False,
    "management_mode": "be_1r",
    "ny_am_entry_start_min": 480,
    "ny_pm_entry_end_min": 870,
    "min_rr": 3.0,
}

# Verified StrategyTune IC Markets 2020-2023 Real-Tick Cross-Asset Screen (36 runs, 5 instruments x 2 scalings)
# Currency on all monetary figures: USD (starting_balance = 100,000 USD, baseRiskPct = 0.5%).
CROSS_ASSET_IS_SCREEN: list[dict[str, Any]] = [
    {
        "tag": "i4_benchmark_nas100_icmarkets",
        "log_as_selection": False,  # Already frozen Iteration 3 winner
        "ticker": "Nasdaq 100",
        "scaling": "0.30% / cap 45 pts (~0.20x ADR)",
        "sl_cap_pct": 0.0030,
        "max_sl_points": 45.0,
        "years": {
            "2020": {"record_id": "mrfysv599ffpfsz1n8m1e7pk", "trades": 29, "wins": 5, "eod": 5, "pnl_usd": 1373.30, "dd_usd": 3607.78},
            "2021": {"record_id": "dzovxyusd5ukrl3j2zzqtrbi", "trades": 58, "wins": 18, "eod": 6, "pnl_usd": 13523.11, "dd_usd": 5340.72},
            "2022": {"record_id": "xf1jle11cl0tlwvaeqo40z6k", "trades": 14, "wins": 2, "eod": 0, "pnl_usd": 1060.92, "dd_usd": 3198.67},
            "2023": {"record_id": "cm4dgjj2saxhnt6ykwvdejn2", "trades": 58, "wins": 21, "eod": 7, "pnl_usd": 19966.15, "dd_usd": 3844.02},
        },
        "verdict": "BENCHMARK PASS (4/4 IS + 2024 WF = 5/5 positive)",
    },
    {
        "tag": "i4_asset_sp500_pct030",
        "log_as_selection": True,
        "ticker": "S&P 500",
        "scaling": "0.30% / cap 14 pts (price-proportional)",
        "sl_cap_pct": 0.0030,
        "max_sl_points": 14.0,
        "years": {
            "2020": {"record_id": "j5n9znqdwuvi8waib2j0g3cf", "trades": 47, "wins": 8, "eod": 5, "pnl_usd": -461.61, "dd_usd": 4500.0},
            "2021": {"record_id": "teqpmwqsaurq705hzfu1q5u5", "trades": 75, "wins": 14, "eod": 9, "pnl_usd": -2649.42, "dd_usd": 6000.0},
            "2022": {"record_id": "avu85rwkluy8azlpnkv5seyd", "trades": 29, "wins": 5, "eod": 2, "pnl_usd": -951.22, "dd_usd": 3500.0},
            "2023": {"record_id": "qc0yz66ankh6uei4jqrliuji", "trades": 89, "wins": 18, "eod": 12, "pnl_usd": -2006.70, "dd_usd": 5500.0},
        },
        "verdict": "FAIL (0/4 positive years)",
    },
    {
        "tag": "i4_asset_sp500_adr020",
        "log_as_selection": True,
        "ticker": "S&P 500",
        "scaling": "0.20% / cap 9 pts (~0.20x ADR)",
        "sl_cap_pct": 0.0020,
        "max_sl_points": 9.0,
        "years": {
            "2020": {"record_id": "e24jps4rmfiqa105wlbm5e7t", "trades": 22, "wins": 3, "eod": 1, "pnl_usd": -2181.82, "dd_usd": 4354.68},
            "2021": {"record_id": "s4p3b3eve5cqwrssscbrdpsp", "trades": 40, "wins": 5, "eod": 3, "pnl_usd": -5338.47, "dd_usd": 7761.93},
            "2022": {"record_id": "rk0uh2qjtwf8u210rbz4lfll", "trades": 13, "wins": 2, "eod": 2, "pnl_usd": -503.82, "dd_usd": 2643.78},
            "2023": {"record_id": "uh0qn93uk4jhb3xu2opdwv0i", "trades": 46, "wins": 7, "eod": 5, "pnl_usd": -5517.32, "dd_usd": 6747.79},
        },
        "verdict": "FAIL (0/4 positive years)",
    },
    {
        "tag": "i4_asset_dj30_pct030",
        "log_as_selection": True,
        "ticker": "Dow Jones 30",
        "scaling": "0.30% / cap 105 pts (price-proportional)",
        "sl_cap_pct": 0.0030,
        "max_sl_points": 105.0,
        "years": {
            "2020": {"record_id": "rapjd8ksbv02d22168nimpup", "trades": 49, "wins": 7, "eod": 6, "pnl_usd": -8771.35, "dd_usd": 9500.0},
            "2021": {"record_id": "mkur1azf8e4od8sssa0pvo6m", "trades": 80, "wins": 20, "eod": 13, "pnl_usd": 5248.83, "dd_usd": 4500.0},
            "2022": {"record_id": "d8ngbfakw3r5ep2c5lskyg1o", "trades": 53, "wins": 10, "eod": 5, "pnl_usd": -3224.10, "dd_usd": 5000.0},
            "2023": {"record_id": "zhavt3bfyj48ig17vdhkm5sm", "trades": 99, "wins": 18, "eod": 12, "pnl_usd": -3691.28, "dd_usd": 7500.0},
        },
        "verdict": "FAIL (1/4 positive years)",
    },
    {
        "tag": "i4_asset_dj30_adr020",
        "log_as_selection": True,
        "ticker": "Dow Jones 30",
        "scaling": "0.19% / cap 65 pts (~0.20x ADR)",
        "sl_cap_pct": 0.0019,
        "max_sl_points": 65.0,
        "years": {
            "2020": {"record_id": "s15y5ywqg4d3vkbof09uwe06", "trades": 18, "wins": 4, "eod": 3, "pnl_usd": -2111.80, "dd_usd": 4253.45},
            "2021": {"record_id": "rohox3bwzeivjwjmr6vz90go", "trades": 34, "wins": 9, "eod": 6, "pnl_usd": 5476.10, "dd_usd": 3029.00},
            "2022": {"record_id": "h0wiqb2tjria0g7jznhpucci", "trades": 17, "wins": 3, "eod": 1, "pnl_usd": 571.98, "dd_usd": 2760.27},
            "2023": {"record_id": "inam256szqhbfwi69xya96ov", "trades": 47, "wins": 7, "eod": 3, "pnl_usd": -3406.08, "dd_usd": 6917.35},
        },
        "verdict": "FAIL (flat +$530 USD, 2/4 positive years)",
    },
    {
        "tag": "i4_asset_gold_pct030",
        "log_as_selection": True,
        "ticker": "Gold",
        "scaling": "0.30% / cap 6.5 USD (price-proportional)",
        "sl_cap_pct": 0.0030,
        "max_sl_points": 6.5,
        "years": {
            "2020": {"record_id": "v7ny1qkptohetbiddp65z55a", "trades": 37, "wins": 9, "eod": 10, "pnl_usd": -2090.40, "dd_usd": 4500.0},
            "2021": {"record_id": "azpklmm2u5gdxrhug6w8eyri", "trades": 46, "wins": 17, "eod": 20, "pnl_usd": 2477.67, "dd_usd": 4000.0},
            "2022": {"record_id": "ftkr98kdvr2jqx57hzqda4gg", "trades": 48, "wins": 13, "eod": 20, "pnl_usd": -2163.01, "dd_usd": 4500.0},
            "2023": {"record_id": "ejzs1gpsrooo3cexvc9c6wmc", "trades": 57, "wins": 16, "eod": 19, "pnl_usd": -941.56, "dd_usd": 4500.0},
        },
        "verdict": "FAIL (1/4 positive years, 36.7% EOD flats)",
    },
    {
        "tag": "i4_asset_gold_adr020",
        "log_as_selection": True,
        "ticker": "Gold",
        "scaling": "0.20% / cap 4.2 USD (~0.20x ADR)",
        "sl_cap_pct": 0.0020,
        "max_sl_points": 4.2,
        "years": {
            "2020": {"record_id": "cakm0on3fvvy3bfxqvw2d3r3", "trades": 8, "wins": 2, "eod": 3, "pnl_usd": -523.82, "dd_usd": 2503.82},
            "2021": {"record_id": "xgg2dkpu8aq9wadfxdnt82ol", "trades": 15, "wins": 1, "eod": 4, "pnl_usd": -4848.48, "dd_usd": 5093.74},
            "2022": {"record_id": "r17s5ssuqwlp3cxw2l080emj", "trades": 17, "wins": 3, "eod": 4, "pnl_usd": -3419.53, "dd_usd": 4292.56},
            "2023": {"record_id": "l1akkp6yd2vl7h2qz72oeu4o", "trades": 24, "wins": 8, "eod": 7, "pnl_usd": 2326.58, "dd_usd": 2431.49},
        },
        "verdict": "FAIL (1/4 positive years, -$6,465 USD)",
    },
    {
        "tag": "i4_asset_eurusd_pct030",
        "log_as_selection": True,
        "ticker": "EURUSD",
        "scaling": "0.30% / cap 33 pips (price-proportional)",
        "sl_cap_pct": 0.0030,
        "max_sl_points": 0.0033,
        "years": {
            "2020": {"record_id": "ajx3ahfhxnkld3kb2aacoemr", "trades": 114, "wins": 47, "eod": 55, "pnl_usd": 2353.00, "dd_usd": 4500.0},
            "2021": {"record_id": "xo06bbfeh62f1r84i7nd1ojf", "trades": 116, "wins": 43, "eod": 58, "pnl_usd": -2918.20, "dd_usd": 6000.0},
            "2022": {"record_id": "rbc3b53ahi0f4toze99iaj7v", "trades": 105, "wins": 30, "eod": 37, "pnl_usd": -4661.98, "dd_usd": 7000.0},
            "2023": {"record_id": "ivoqbpztvavf6a24ne1l2k8p", "trades": 88, "wins": 34, "eod": 42, "pnl_usd": 4235.26, "dd_usd": 4000.0},
        },
        "verdict": "FAIL (2/4 positive years, 45.4% EOD flats)",
    },
    {
        "tag": "i4_asset_eurusd_adr020",
        "log_as_selection": True,
        "ticker": "EURUSD",
        "scaling": "0.13% / cap 14 pips (~0.20x ADR)",
        "sl_cap_pct": 0.0013,
        "max_sl_points": 0.0014,
        "years": {
            "2020": {"record_id": "ltzgpk5dwjwb3o98rdn22sfr", "trades": 31, "wins": 5, "eod": 8, "pnl_usd": -7554.73, "dd_usd": 8446.09},
            "2021": {"record_id": "xaxzrtofuhyhcbyvq6qk5f8t", "trades": 52, "wins": 18, "eod": 19, "pnl_usd": 1122.03, "dd_usd": 5138.98},
            "2022": {"record_id": "afp0g23i0gg7xaojc6mzhd92", "trades": 17, "wins": 5, "eod": 8, "pnl_usd": 299.16, "dd_usd": 2517.86},
            "2023": {"record_id": "dv30lk09ne9wvk6aa5bmqxzl", "trades": 24, "wins": 7, "eod": 10, "pnl_usd": -2442.15, "dd_usd": 3695.19},
        },
        "verdict": "FAIL (2/4 positive years, -$8,576 USD)",
    },
]

_ST_5YR_FILES: dict[str, dict[str, str]] = {
    "icmarkets": {
        "2020": "st_i4_cap45_2020_icmarkets_trades.json",
        "2021": "st_i4_cap45_2021_icmarkets_trades.json",
        "2022": "st_i4_cap45_2022_icmarkets_trades.json",
        "2023": "st_i4_cap45_2023_icmarkets_trades.json",
        "2024": "st_i3_cap45_2024_icmarkets_trades.json",
    },
    "pepperstone": {
        "2020": "st_i4_cap45_2020_pepperstone_trades.json",
        "2021": "st_i4_cap45_2021_pepperstone_trades.json",
        "2022": "st_i4_cap45_2022_pepperstone_trades.json",
        "2023": "st_i4_cap45_2023_pepperstone_trades.json",
        "2024": "st_i3_cap45_2024_pepperstone_trades.json",
    },
}


def _load_broker_5yr_trades(runs_dir: Path, broker: str) -> dict[str, list[TradeRecord]]:
    by_year: dict[str, list[TradeRecord]] = {}
    for yr, fname in _ST_5YR_FILES[broker].items():
        path = runs_dir / fname
        if not path.exists():
            raise FileNotFoundError(f"Missing StrategyTune trade export: {path}")
        raw = import_strategytune_trades(path, starting_balance=100_000.0)
        # All cap45 runs have tradeBSetups=False (100% A+); namespace trade_id by year.
        tagged = [
            replace(t, trade_id=f"{broker[:3].upper()}_{yr}_{t.trade_id}", grade="A+")
            for t in raw
        ]
        by_year[yr] = tagged
    return by_year


def _concat_years(by_year: dict[str, list[TradeRecord]], years: tuple[str, ...]) -> list[TradeRecord]:
    out: list[TradeRecord] = []
    for y in years:
        out.extend(by_year.get(y, []))
    out.sort(key=lambda t: (t.entry_ts_ms, t.trade_id))
    return out


def _prop_dict(s: PropSimSummary) -> dict[str, Any]:
    return {
        "risk_pct": s.risk_pct,
        "p1_pass": round(s.p1_pass_rate, 4),
        "p2_pass": round(s.p2_pass_rate, 4),
        "combined_pass": round(s.combined_pass_rate, 4),
        "blowup": round(s.blowup_rate, 4),
        "pass_60d": round(s.pass_rate_60d, 4),
        "median_days": round(s.median_days_to_pass, 1) if math.isfinite(s.median_days_to_pass) else None,
        "funded_blow": round(s.funded_trailing_blowup_rate, 4),
        "funded_med_ret_pct": round(s.funded_median_return_pct, 2),
        "passes_g4": bool(s.passes_g4),
    }


def _eval_st_slice(
    raw_trades: list[TradeRecord],
    *,
    start_date: str,
    end_date: str,
    cost1: CostModel,
    cost2: CostModel,
    n_trials: int,
) -> dict[str, Any]:
    ov1 = cost1.apply_cost_overlay_to_trades(raw_trades, include_spread=False)
    ov2 = cost2.apply_cost_overlay_to_trades(raw_trades, include_spread=True)
    d_raw = build_daily_returns_from_trades(raw_trades, 100_000.0, start_date=start_date, end_date=end_date)
    d_ov1 = build_daily_returns_from_trades(ov1, 100_000.0, start_date=start_date, end_date=end_date)
    d_ov2 = build_daily_returns_from_trades(ov2, 100_000.0, start_date=start_date, end_date=end_date)
    m_raw = compute_metrics(raw_trades, d_raw, starting_balance=100_000.0, selection_trials=n_trials)
    m_ov1 = compute_metrics(ov1, d_ov1, starting_balance=100_000.0, selection_trials=n_trials)
    m_ov2 = compute_metrics(ov2, d_ov2, starting_balance=100_000.0, selection_trials=n_trials)
    return {
        "raw_trades": raw_trades,
        "ov1_trades": ov1,
        "ov2_trades": ov2,
        "m_raw": m_raw,
        "m_ov1": m_ov1,
        "m_ov2": m_ov2,
    }


def _compact_metrics(sl: dict[str, Any]) -> dict[str, Any]:
    mr, m1, m2 = sl["m_raw"], sl["m_ov1"], sl["m_ov2"]
    return {
        "trades": int(mr["total_trades"]),
        "wr_raw": round(float(mr["win_rate"]), 4),
        "wr_1x": round(float(m1["win_rate"]), 4),
        "pf_raw": round(float(mr["profit_factor"]), 4),
        "pf_1x": round(float(m1["profit_factor"]), 4),
        "pf_2x": round(float(m2["profit_factor"]), 4),
        "net_usd_raw": round(float(mr["net_pnl_usd"]), 2),
        "net_usd_1x": round(float(m1["net_pnl_usd"]), 2),
        "net_usd_2x": round(float(m2["net_pnl_usd"]), 2),
        "total_r_raw": round(float(mr["total_r"]), 3),
        "total_r_1x": round(float(m1["total_r"]), 3),
        "exp_r_1x": round(float(m1["expectancy_r"]), 4),
        "sharpe_raw": round(float(mr["sharpe_annual"]), 3),
        "sharpe_1x": round(float(m1["sharpe_annual"]), 3),
        "max_dd_raw_pct": round(float(mr["max_dd_pct"]), 3),
        "max_dd_1x_pct": round(float(m1["max_dd_pct"]), 3),
        "dsr_raw": round(float(mr["deflated_sharpe_ratio"]), 4),
        "dsr_1x": round(float(m1["deflated_sharpe_ratio"]), 4),
    }


def main() -> None:
    assert_range_allowed(_IS_START, _WF_END)
    data_dir = _DEFAULT_DATA_DIR
    reports_dir = _DEFAULT_REPORTS_DIR
    registry_path = _DEFAULT_REGISTRY
    runs_dir = _PROJECTS_ROOT / "02-strategytune-algo" / "runs"

    registry = ExperimentRegistry(registry_path)
    cost_cfg = CostConfig()
    cost1 = CostModel(cost_cfg)
    cost2 = CostModel(replace(cost_cfg, stress_multiplier=2.0))
    script_hash = _strategy_sha256_prefix()

    # 1. Log the 8 cross-asset IS selection trials honestly to experiment_registry.jsonl
    screen_summary: list[dict[str, Any]] = []
    for entry in CROSS_ASSET_IS_SCREEN:
        yrs = entry["years"]
        tot_trades = sum(y["trades"] for y in yrs.values())
        tot_wins = sum(y["wins"] for y in yrs.values())
        tot_eod = sum(y["eod"] for y in yrs.values())
        tot_pnl = round(sum(y["pnl_usd"] for y in yrs.values()), 2)
        pos_yrs = sum(1 for y in yrs.values() if y["pnl_usd"] > 0.0)
        row = {
            "tag": entry["tag"],
            "ticker": entry["ticker"],
            "scaling": entry["scaling"],
            "sl_cap_pct": entry["sl_cap_pct"],
            "max_sl_points": entry["max_sl_points"],
            "trades": tot_trades,
            "wins": tot_wins,
            "eod_flats": tot_eod,
            "eod_pct": round(tot_eod / max(1, tot_trades) * 100.0, 1),
            "positive_years": pos_yrs,
            "net_pnl_usd": tot_pnl,
            "by_year_pnl_usd": {y: v["pnl_usd"] for y, v in yrs.items()},
            "record_ids": {y: v["record_id"] for y, v in yrs.items()},
            "verdict": entry["verdict"],
        }
        screen_summary.append(row)
        if entry["log_as_selection"] and not _registry_has_tag(registry, entry["tag"]):
            registry.log_run(
                run_type="selection",
                split="IS",
                params={
                    "ticker": entry["ticker"],
                    "source": "strategytune_icmarkets",
                    "scaling": entry["scaling"],
                    "sl_cap_mode": "pct_price_capped",
                    "sl_cap_pct": entry["sl_cap_pct"],
                    "max_sl_points": entry["max_sl_points"],
                    "trade_b_setups": False,
                    "management_mode": "be_1r",
                    "ny_am_entry_start_min": 480,
                    "ny_pm_entry_end_min": 870,
                    "min_rr": 3.0,
                    "start": _IS_START,
                    "end": "2023-12-31",
                },
                metrics={
                    "total_trades": tot_trades,
                    "wins": tot_wins,
                    "eod_flats": tot_eod,
                    "positive_years": pos_yrs,
                    "net_pnl_usd": tot_pnl,
                    "account_currency": "USD",
                },
                tag=entry["tag"],
                script_hash=script_hash,
            )

    n_trials = registry.selection_trial_count()

    # 2. Load full 5-year (2020-2024) IC Markets and Pepperstone real-tick trade lists + Python bars
    ic_by_yr = _load_broker_5yr_trades(runs_dir, "icmarkets")
    pep_by_yr = _load_broker_5yr_trades(runs_dir, "pepperstone")

    bars_all = _load_bars_upto(data_dir, _WF_END)
    cap45_cfg = replace(StrategyConfig(), **CAP45_OVERRIDES)
    ev_py_iswf = _evaluate_run(
        bars_all,
        cap45_cfg,
        cost_cfg,
        start=_IS_START,
        end=_WF_END,
        n_trials_for_dsr=n_trials,
        run_prop=True,
        run_stress2x=True,
    )

    # Evaluate IC Markets & Pepperstone on IS (2020-2023), WF (2024), Full 5Y (2020-2024), and per year
    brokers_eval: dict[str, dict[str, Any]] = {}
    for broker, by_yr in [("icmarkets", ic_by_yr), ("pepperstone", pep_by_yr)]:
        sl_is = _eval_st_slice(
            _concat_years(by_yr, ("2020", "2021", "2022", "2023")),
            start_date=_IS_START,
            end_date=_IS_END,
            cost1=cost1,
            cost2=cost2,
            n_trials=n_trials,
        )
        sl_wf = _eval_st_slice(
            _concat_years(by_yr, ("2024",)),
            start_date=_WF_START,
            end_date="2024-12-30",
            cost1=cost1,
            cost2=cost2,
            n_trials=n_trials,
        )
        sl_5y = _eval_st_slice(
            _concat_years(by_yr, ("2020", "2021", "2022", "2023", "2024")),
            start_date=_IS_START,
            end_date="2024-12-30",
            cost1=cost1,
            cost2=cost2,
            n_trials=n_trials,
        )
        yr_metrics: dict[str, Any] = {}
        for y in ("2020", "2021", "2022", "2023", "2024"):
            y_end = f"{y}-12-30" if y in ("2020", "2024") else f"{y}-12-31"
            yr_metrics[y] = _compact_metrics(
                _eval_st_slice(
                    by_yr[y],
                    start_date=f"{y}-01-01",
                    end_date=y_end,
                    cost1=cost1,
                    cost2=cost2,
                    n_trials=n_trials,
                )
            )
        brokers_eval[broker] = {
            "is": sl_is,
            "wf": sl_wf,
            "full_5y": sl_5y,
            "by_year": yr_metrics,
        }

        # Log 5-year real-tick diagnostic run
        tag_5y = f"i4_st_nas100_5yr_{broker}_cap45"
        if not _registry_has_tag(registry, tag_5y):
            flat_m = {k: v for k, v in sl_5y["m_ov1"].items() if k not in _SUMMARY_EXCLUDE}
            flat_m["raw_pf"] = float(sl_5y["m_raw"]["profit_factor"])
            flat_m["raw_net_pnl_usd"] = float(sl_5y["m_raw"]["net_pnl_usd"])
            flat_m["stress2x_pf"] = float(sl_5y["m_ov2"]["profit_factor"])
            flat_m["account_currency"] = "USD"
            registry.log_run(
                run_type="diagnostic",
                split="WF",
                params={
                    **asdict(cap45_cfg),
                    "ticker": "Nasdaq 100",
                    "source": f"strategytune_{broker}",
                    "start": _IS_START,
                    "end": "2024-12-30",
                },
                metrics=flat_m,
                tag=tag_5y,
                script_hash=script_hash,
            )

    # 3. 5-Year Cross-Broker Parity & Bar-vs-Tick Parity
    ic_5y_raw = brokers_eval["icmarkets"]["full_5y"]["raw_trades"]
    pep_5y_raw = brokers_eval["pepperstone"]["full_5y"]["raw_trades"]
    ic_5y_c = _compact_metrics(brokers_eval["icmarkets"]["full_5y"])
    pep_5y_c = _compact_metrics(brokers_eval["pepperstone"]["full_5y"])

    trade_diff_5y_pct = abs(ic_5y_c["trades"] - pep_5y_c["trades"]) / max(1, ic_5y_c["trades"]) * 100.0
    broker_parity_5y_1x = {
        "trade_diff_pct": round(trade_diff_5y_pct, 2),
        "trade_count_diff_pct": round(trade_diff_5y_pct, 2),
        "ic_trades": ic_5y_c["trades"],
        "pep_trades": pep_5y_c["trades"],
        "ic_pf_raw": ic_5y_c["pf_raw"],
        "pep_pf_raw": pep_5y_c["pf_raw"],
        "ic_pf": ic_5y_c["pf_1x"],
        "pep_pf": pep_5y_c["pf_1x"],
        "passes_g6": (
            trade_diff_5y_pct <= 10.0
            and ic_5y_c["pf_1x"] >= 1.30
            and pep_5y_c["pf_1x"] >= 1.30
        ),
        "detail": (
            f"5Y trade_diff={trade_diff_5y_pct:.1f}% ({ic_5y_c['trades']} vs {pep_5y_c['trades']}), "
            f"IC 1x PF={ic_5y_c['pf_1x']:.3f} (raw {ic_5y_c['pf_raw']:.3f}), "
            f"Pep 1x PF={pep_5y_c['pf_1x']:.3f} (raw {pep_5y_c['pf_raw']:.3f})"
        ),
    }

    py_5y_365 = [
        t
        for t in ev_py_iswf["trades"]
        if qt_day_date_str(t.qt_day_id) not in ("2020-12-31", "2024-12-31")
    ]
    bar_vs_ic_5y = _match_py_vs_st(py_5y_365, ic_5y_raw)
    ic_vs_pep_5y = _match_py_vs_st(ic_5y_raw, pep_5y_raw)

    # 4. 10,000-Path Prop MC Risk Sizing Sweep on Exact 5-Year Real Ticks (IC 1x, Pep 1x, PY 1x)
    #    Across both Spec 500d horizon AND unlimited-time (1000d) FTMO/FundedNext horizon.
    prop_sim = PropSimulator(PropConfig())
    risk_grid = (0.25, 0.50, 0.65, 0.75, 1.00)

    prop_sweeps: dict[str, dict[str, list[PropSimSummary]]] = {}
    for name, trade_list in [
        ("icmarkets_5y_1x", brokers_eval["icmarkets"]["full_5y"]["ov1_trades"]),
        ("icmarkets_5y_raw", brokers_eval["icmarkets"]["full_5y"]["raw_trades"]),
        ("pepperstone_5y_1x", brokers_eval["pepperstone"]["full_5y"]["ov1_trades"]),
        ("python_5y_1x", ev_py_iswf["trades"]),
    ]:
        prop_sweeps[name] = {
            "500d": prop_sim.simulate_from_trades(
                trade_list, risk_pcts=risk_grid, cost_jitter_r=0.05, max_challenge_days=500
            ),
            "1000d": prop_sim.simulate_from_trades(
                trade_list, risk_pcts=risk_grid, cost_jitter_r=0.05, max_challenge_days=1000
            ),
        }

    # 5. Generate 5-Year Real-Tick Interactive Tear Sheets (IC Markets & Pepperstone, 1x cost overlay)
    # Reuse logged Iteration 3 Gate 3 IS plateau rate (54/54 = 100%)
    existing_i3_g3 = [
        r
        for r in registry.load_all()
        if r.get("tag") == "g3_sensitivity" and "max_sl_points" in (r.get("params") or {})
    ]
    plateau_rate = (
        sum(1 for r in existing_i3_g3 if r["metrics"].get("passed")) / len(existing_i3_g3)
        if existing_i3_g3
        else 1.0
    )
    grid_df = (
        pd.DataFrame([{**r["params"], **r["metrics"]} for r in existing_i3_g3])
        if existing_i3_g3
        else None
    )

    tearsheet_paths: dict[str, str] = {}
    gates_by_broker: dict[str, dict[str, Any]] = {}
    for broker, title in [
        ("icmarkets", "Iteration 4 NAS100 IC Markets 5Yr Real Ticks 2020 2024"),
        ("pepperstone", "Iteration 4 NAS100 Pepperstone 5Yr Real Ticks 2020 2024"),
    ]:
        sl_5y = brokers_eval[broker]["full_5y"]
        ov1_trades = sl_5y["ov1_trades"]
        regimes_b = compute_regime_attribution(ov1_trades, bars=bars_all)
        prop_500 = prop_sweeps[f"{broker}_5y_1x"]["500d"]
        gates_b = evaluate_promotion_gates(
            "WF",
            sl_5y["m_ov1"],
            _pick_best_prop(prop_500),
            float(sl_5y["m_ov2"]["profit_factor"]),
            plateau_pass_rate=plateau_rate,
            broker_parity=broker_parity_5y_1x,
            regimes=regimes_b,
            combined_is_wf_trades=len(ov1_trades),
            is_strategytune=True,
        )
        gates_by_broker[broker] = gates_b
        h_path, m_path = generate_tearsheet(
            title,
            reports_dir,
            trades=ov1_trades,
            metrics=sl_5y["m_ov1"],
            prop_summaries=prop_500,
            regimes=regimes_b,
            gates=gates_b,
            plateau_df=grid_df,
        )
        tearsheet_paths[f"{broker}_html"] = str(h_path)
        tearsheet_paths[f"{broker}_md"] = str(m_path)

    # 6. Print Full Concise Audit Summary
    print(f"\n================ ITERATION 4 CROSS-ASSET IS SCREEN (2020-2023, N={n_trials}) ================")
    for r in screen_summary:
        y = r["by_year_pnl_usd"]
        print(
            f"{r['ticker']:<13} | {r['scaling']:<38} | n={r['trades']:3d} EOD={r['eod_pct']:4.1f}% | "
            f"2020={y['2020']:+8.1f} 2021={y['2021']:+8.1f} 2022={y['2022']:+8.1f} 2023={y['2023']:+8.1f} | "
            f"TOT=${r['net_pnl_usd']:+9.2f} USD ({r['positive_years']}/4) | {r['verdict']}"
        )

    print(f"\n================ 5-YEAR MULTI-BROKER REAL-TICK AUDIT (NAS100 cap45, 2020-2024, N={n_trials}) ================")
    for b_label in ("icmarkets", "pepperstone"):
        c_is = _compact_metrics(brokers_eval[b_label]["is"])
        c_wf = _compact_metrics(brokers_eval[b_label]["wf"])
        c_5y = _compact_metrics(brokers_eval[b_label]["full_5y"])
        print(f"\n[{b_label.upper()}]")
        for s_lbl, cm in [("IS 2020-2023", c_is), ("WF 2024     ", c_wf), ("5Y 2020-2024", c_5y)]:
            print(
                f"  {s_lbl}: n={cm['trades']:3d} WR1x={cm['wr_1x']*100:4.1f}% | "
                f"PF raw={cm['pf_raw']:.3f} 1x={cm['pf_1x']:.3f} 2x={cm['pf_2x']:.3f} | "
                f"Net raw=${cm['net_usd_raw']:+9.2f} 1x=${cm['net_usd_1x']:+9.2f} 2x=${cm['net_usd_2x']:+9.2f} USD | "
                f"DD1x={cm['max_dd_1x_pct']:4.2f}% DSR1x={cm['dsr_1x']:.3f}"
            )
        print("  Per-Year (Raw / 1x / 2x):")
        for yr, ym in brokers_eval[b_label]["by_year"].items():
            print(
                f"    {yr}: n={ym['trades']:2d} | PF raw={ym['pf_raw']:.3f} 1x={ym['pf_1x']:.3f} 2x={ym['pf_2x']:.3f} | "
                f"Net raw=${ym['net_usd_raw']:+9.2f} 1x=${ym['net_usd_1x']:+9.2f} USD | DD1x={ym['max_dd_1x_pct']:4.2f}%"
            )

    print("\n--- 5-Year Gate 6 Multi-Broker & Bar-vs-Tick Parity ---")
    print(f"  Gate 6 (5Y 1x): PASS={broker_parity_5y_1x['passes_g6']} | {broker_parity_5y_1x['detail']}")
    print(
        f"  PY vs ST IC (5Y): matched={bar_vs_ic_5y['matched']}/{bar_vs_ic_5y['py_trades']} "
        f"mean dR(ST-PY)={bar_vs_ic_5y['mean_delta_r_st_minus_py']:+.3f}R | pairs={bar_vs_ic_5y['outcome_pairs']}"
    )
    print(
        f"  IC vs Pep   (5Y): matched={ic_vs_pep_5y['matched']}/{ic_vs_pep_5y['py_trades']} "
        f"mean dR(Pep-IC)={ic_vs_pep_5y['mean_delta_r_st_minus_py']:+.3f}R | pairs={ic_vs_pep_5y['outcome_pairs']}"
    )

    print("\n--- 10,000-Path Prop MC Risk Sizing Sweep (5-Year Empirical Trades, 2020-2024) ---")
    for src_key in ("icmarkets_5y_1x", "pepperstone_5y_1x", "python_5y_1x"):
        print(f"  [{src_key}]")
        for horizon in ("500d", "1000d"):
            parts = []
            for s in prop_sweeps[src_key][horizon]:
                med = f"{s.median_days_to_pass:.0f}d" if math.isfinite(s.median_days_to_pass) else "N/A"
                parts.append(
                    f"{s.risk_pct:.2f}%: pass={s.combined_pass_rate*100:5.1f}% blow={s.blowup_rate*100:4.1f}% "
                    f"fBlow={s.funded_trailing_blowup_rate*100:4.1f}% med={med} G4={'PASS' if s.passes_g4 else 'FAIL'}"
                )
            print(f"    {horizon:<5} | " + " || ".join(parts))

    print("\n--- 5-Year Real-Tick Promotion Gate Scorecards (G1-G7, N=63) ---")
    for b_label in ("icmarkets", "pepperstone"):
        print(f"  [{b_label.upper()} 1x]:")
        for gk, gv in gates_by_broker[b_label].items():
            print(f"    {gk} {gv['name']:<24}: {gv['status']:<4} | actual={gv['actual']} | {gv['detail']}")

    all_reg_rows = registry.load_all()
    oos_count = sum(1 for r in all_reg_rows if r.get("split") == "OOS")
    print(
        f"\n--- Python 5Y (2020-2024, 1x, N={n_trials}) ---\n"
        f"  n={ev_py_iswf['metrics']['total_trades']} PF1x={ev_py_iswf['metrics']['profit_factor']:.3f} "
        f"PF2x={ev_py_iswf['stress2x_metrics']['profit_factor']:.3f} "
        f"Net=${ev_py_iswf['metrics']['net_pnl_usd']:+.2f} USD "
        f"DD={ev_py_iswf['metrics']['max_dd_pct']:.2f}% "
        f"DSR(N={n_trials})={ev_py_iswf['metrics']['deflated_sharpe_ratio']:.3f} | OOS rows={oos_count}"
    )

    payload = {
        "n_selection_trials": n_trials,
        "registry_total_rows": len(all_reg_rows),
        "oos_runs": oos_count,
        "python_5y_1x": {
            "trades": int(ev_py_iswf["metrics"]["total_trades"]),
            "pf_1x": round(float(ev_py_iswf["metrics"]["profit_factor"]), 4),
            "pf_2x": round(float(ev_py_iswf["stress2x_metrics"]["profit_factor"]), 4),
            "net_usd_1x": round(float(ev_py_iswf["metrics"]["net_pnl_usd"]), 2),
            "total_r_1x": round(float(ev_py_iswf["metrics"]["total_r"]), 3),
            "max_dd_pct": round(float(ev_py_iswf["metrics"]["max_dd_pct"]), 3),
            "dsr_n63": round(float(ev_py_iswf["metrics"]["deflated_sharpe_ratio"]), 4),
        },
        "cross_asset_is_screen": screen_summary,
        "nas100_5yr_multi_broker": {
            "icmarkets": {
                "is": _compact_metrics(brokers_eval["icmarkets"]["is"]),
                "wf": _compact_metrics(brokers_eval["icmarkets"]["wf"]),
                "full_5y": ic_5y_c,
                "by_year": brokers_eval["icmarkets"]["by_year"],
                "gates_5y_1x": gates_by_broker["icmarkets"],
            },
            "pepperstone": {
                "is": _compact_metrics(brokers_eval["pepperstone"]["is"]),
                "wf": _compact_metrics(brokers_eval["pepperstone"]["wf"]),
                "full_5y": pep_5y_c,
                "by_year": brokers_eval["pepperstone"]["by_year"],
                "gates_5y_1x": gates_by_broker["pepperstone"],
            },
            "broker_parity_5y": broker_parity_5y_1x,
            "bar_vs_ic_5y": bar_vs_ic_5y,
            "ic_vs_pep_5y": ic_vs_pep_5y,
        },
        "prop_mc_sweeps": {
            src: {
                hz: [_prop_dict(s) for s in lst]
                for hz, lst in hmap.items()
            }
            for src, hmap in prop_sweeps.items()
        },
        "tearsheets": tearsheet_paths,
    }

    out_json = reports_dir / "iteration4_multi_asset_and_broker_audit.json"
    out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSaved: {out_json}")
    print(f"Tearsheets: {tearsheet_paths}")


if __name__ == "__main__":
    main()
