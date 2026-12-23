"""Iteration 5 Hardened Re-Audit & Scale-Invariant NAS100 + S&P 500 Kill/Keep Test (2020-2023 IS ONLY).

Strict guardrails:
- Phase 1 (`--phase python-is`): Re-evaluates the hardened engine on 2020-2023 IS ONLY,
  testing 5 pre-registered strictly dimensionless (scale-invariant) configurations
  (`Daily ATR(14)` multipliers 0.15 / 0.20 / 0.25 + `% price` 0.24% / 0.30%),
  using true empirical cross-trial DSR dispersion, clamped stop-bar MAE, entry-gap
  re-sizing, causal CME holiday early-close flattening, `:45` H1/H4 close timing,
  and 30-day inactivity breach analysis.
- Phase 2 (`--phase real-tick-summary`): Audits StrategyTune v8 2020-2023 IS real-tick
  results across BOTH `Nasdaq 100` and `S&P 500` under the pre-registered Kill/Keep rule.
- Locked OOS (`2025-01-01..2026-12-20`) is NEVER touched by this script.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, replace
import json
import math
from pathlib import Path
import sys
from typing import Any

_SCRIPT_DIR = Path(__file__).resolve().parent
_PKG_ROOT = _SCRIPT_DIR.parent
_PROJECTS_ROOT = _PKG_ROOT.parent
for p in (str(_PKG_ROOT), str(_SCRIPT_DIR)):
    if p not in sys.path:
        sys.path.insert(0, p)

from quant_lab.config import CostConfig, PropConfig, StrategyConfig
from quant_lab.engine.cost_model import CostModel
from quant_lab.engine.sessions import qt_day_date_str
from quant_lab.engine.simulator import BacktestSimulator
from quant_lab.engine.strategytune_importer import import_strategytune_trades
from quant_lab.reports.tearsheet import evaluate_promotion_gates, generate_tearsheet
from quant_lab.strategies.base import TradeRecord
from quant_lab.validation.data_splits import assert_range_allowed
from quant_lab.validation.metrics import build_daily_returns_from_trades, compute_metrics
from quant_lab.validation.prop_simulator import PropSimulator, compute_inactivity_stats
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
    _load_bars_upto,
    _match_py_vs_st,
    _pick_best_prop,
    _registry_has_tag,
    _strategy_sha256_prefix,
)

# Hardened base overrides shared by all Iteration 5 scale-invariant candidates
_HARDENED_COMMON: dict[str, Any] = {
    "trade_b_setups": False,
    "management_mode": "be_1r",
    "ny_am_entry_start_min": 480,
    "ny_pm_entry_end_min": 870,
    "min_rr": 3.0,
    "htf_close_timing": "bar_close",
    "early_close_eod": True,
}

# 5 pre-registered scale-invariant IS selection candidates (zero static point constants!)
I5_SCALE_INVARIANT_CANDIDATES: list[tuple[str, dict[str, Any]]] = [
    (
        "i5_d1atr_015",
        {
            **_HARDENED_COMMON,
            "scale_mode": "daily_atr",
            "sl_cap_mode": "atr_d1",
            "sl_cap_d1_atr_mult": 0.15,
        },
    ),
    (
        "i5_d1atr_020",
        {
            **_HARDENED_COMMON,
            "scale_mode": "daily_atr",
            "sl_cap_mode": "atr_d1",
            "sl_cap_d1_atr_mult": 0.20,
        },
    ),
    (
        "i5_d1atr_025",
        {
            **_HARDENED_COMMON,
            "scale_mode": "daily_atr",
            "sl_cap_mode": "atr_d1",
            "sl_cap_d1_atr_mult": 0.25,
        },
    ),
    (
        "i5_pct_024_dimless",
        {
            **_HARDENED_COMMON,
            "scale_mode": "pct_price",
            "sl_cap_mode": "pct_price",
            "sl_cap_pct": 0.0024,
        },
    ),
    (
        "i5_pct_030_dimless",
        {
            **_HARDENED_COMMON,
            "scale_mode": "pct_price",
            "sl_cap_mode": "pct_price",
            "sl_cap_pct": 0.0030,
        },
    ),
]


def _eval_cfg(
    bars: Any,
    cfg: StrategyConfig,
    *,
    start: str,
    end: str,
    n_trials: int,
    emp_sr_std: float | None,
) -> dict[str, Any]:
    cost1 = CostConfig()
    cost2 = CostConfig(stress_multiplier=2.0)
    res1 = BacktestSimulator(cfg, cost1, starting_balance=100_000.0).run(bars)
    res2 = BacktestSimulator(cfg, cost2, starting_balance=100_000.0).run(bars)

    t1 = [t for t in res1.trades if start <= qt_day_date_str(t.qt_day_id) <= end]
    t2 = [t for t in res2.trades if start <= qt_day_date_str(t.qt_day_id) <= end]
    dr1 = build_daily_returns_from_trades(t1, 100_000.0, start_date=start, end_date=end)
    dr2 = build_daily_returns_from_trades(t2, 100_000.0, start_date=start, end_date=end)

    m1_null = compute_metrics(t1, dr1, starting_balance=100_000.0, selection_trials=n_trials, sr_trials_std=None)
    m1_emp = compute_metrics(t1, dr1, starting_balance=100_000.0, selection_trials=n_trials, sr_trials_std=emp_sr_std)
    m2 = compute_metrics(t2, dr2, starting_balance=100_000.0, selection_trials=n_trials, sr_trials_std=emp_sr_std)

    prop_sim = PropSimulator(PropConfig())
    p500 = {s.risk_pct: s for s in prop_sim.simulate_from_trades(t1, risk_pcts=(0.50, 0.65, 0.75), max_challenge_days=500)}
    p1000 = {s.risk_pct: s for s in prop_sim.simulate_from_trades(t1, risk_pcts=(0.50, 0.65, 0.75), max_challenge_days=1000)}
    inact = compute_inactivity_stats(t1, horizon_days=126)

    by_year: dict[str, dict[str, Any]] = {}
    years = sorted({qt_day_date_str(t.qt_day_id)[:4] for t in t1})
    for yr in years:
        yt = [t for t in t1 if qt_day_date_str(t.qt_day_id).startswith(yr)]
        gp = sum(t.pnl_usd for t in yt if t.pnl_usd > 0)
        gl = abs(sum(t.pnl_usd for t in yt if t.pnl_usd < 0))
        pf_y = gp / gl if gl > 0 else (math.inf if gp > 0 else 0.0)
        by_year[yr] = {
            "trades": len(yt),
            "total_r": round(sum(t.realized_r for t in yt), 2),
            "net_usd": round(sum(t.pnl_usd for t in yt), 2),
            "pf": round(pf_y, 3) if math.isfinite(pf_y) else None,
        }

    return {
        "trades": int(m1_emp["total_trades"]),
        "wr": round(float(m1_emp["win_rate"]), 4),
        "pf_1x": round(float(m1_emp["profit_factor"]), 4),
        "pf_2x": round(float(m2["profit_factor"]), 4),
        "exp_r": round(float(m1_emp["expectancy_r"]), 4),
        "total_r": round(float(m1_emp["total_r"]), 3),
        "net_usd": round(float(m1_emp["net_pnl_usd"]), 2),
        "sharpe": round(float(m1_emp["sharpe_annual"]), 3),
        "max_dd_pct": round(float(m1_emp["max_dd_pct"]), 3),
        "dsr_null": round(float(m1_null["deflated_sharpe_ratio"]), 4),
        "dsr_emp": round(float(m1_emp["deflated_sharpe_ratio"]), 4),
        "max_mae_r": round(max((t.mae_pts / t.sl_points for t in t1 if t.sl_points > 0), default=0.0), 3),
        "inactivity": inact,
        "by_year": by_year,
        "pos_years": sum(1 for v in by_year.values() if v["total_r"] > 0),
        "prop_500d": {
            f"{k:.2f}": {
                "pass": round(v.combined_pass_rate, 4),
                "blow": round(v.blowup_rate, 4),
                "fblow": round(v.funded_trailing_blowup_rate, 4),
                "med_d": round(v.median_days_to_pass, 1) if math.isfinite(v.median_days_to_pass) else None,
                "g4": v.passes_g4,
            }
            for k, v in p500.items()
        },
        "prop_1000d": {
            f"{k:.2f}": {
                "pass": round(v.combined_pass_rate, 4),
                "blow": round(v.blowup_rate, 4),
                "fblow": round(v.funded_trailing_blowup_rate, 4),
                "med_d": round(v.median_days_to_pass, 1) if math.isfinite(v.median_days_to_pass) else None,
                "g4": v.passes_g4,
            }
            for k, v in p1000.items()
        },
        "_raw_metrics": m1_emp,
    }


def run_python_is() -> None:
    assert_range_allowed(_IS_START, _IS_END)
    bars_is = _load_bars_upto(_DEFAULT_DATA_DIR, _IS_END)
    bars_5y = _load_bars_upto(_DEFAULT_DATA_DIR, _WF_END)
    registry = ExperimentRegistry(_DEFAULT_REGISTRY)
    script_hash = _strategy_sha256_prefix()

    # Log the 5 pre-registered scale-invariant candidates on IS first so N & empirical SR std include them
    for tag, overrides in I5_SCALE_INVARIANT_CANDIDATES:
        if not _registry_has_tag(registry, tag):
            cfg = replace(StrategyConfig(), **overrides)
            ev_tmp = _eval_cfg(bars_is, cfg, start=_IS_START, end=_IS_END, n_trials=1, emp_sr_std=None)
            flat_m = {k: v for k, v in ev_tmp["_raw_metrics"].items() if k not in _SUMMARY_EXCLUDE}
            flat_m["stress2x_pf"] = ev_tmp["pf_2x"]
            registry.log_run(
                run_type="selection",
                split="IS",
                params={**asdict(cfg), "start": _IS_START, "end": _IS_END},
                metrics=flat_m,
                tag=tag,
                script_hash=script_hash,
            )

    n_trials = registry.selection_trial_count()
    emp_sr_std = registry.empirical_trial_sr_std()
    print(f"Registry N_selection={n_trials}, empirical_trial_sr_std={emp_sr_std:.5f}, OOS={registry.oos_run_count()}")

    # 1. Hardened Diagnostic Re-Audit of Old Iteration 3 Winner (cap45) after fixing MAE / Holiday / Entry-Gap
    cap45_old_timing = replace(
        StrategyConfig(),
        sl_cap_mode="pct_price_capped",
        sl_cap_pct=0.0030,
        max_sl_points=45.0,
        trade_b_setups=False,
        management_mode="be_1r",
        ny_am_entry_start_min=480,
        ny_pm_entry_end_min=870,
        min_rr=3.0,
        htf_close_timing="next_bucket",
        early_close_eod=True,
    )
    cap45_bar_close = replace(cap45_old_timing, htf_close_timing="bar_close")
    unmod_d1atr = replace(
        StrategyConfig(),
        scale_mode="daily_atr",
        sl_cap_mode="atr_d1",
        sl_cap_d1_atr_mult=0.20,
        htf_close_timing="bar_close",
        early_close_eod=True,
    )

    diagnostics = [
        ("DIAG_cap45_hardened_IS", cap45_old_timing, bars_is, _IS_START, _IS_END),
        ("DIAG_cap45_hardened_5Y", cap45_old_timing, bars_5y, _IS_START, _WF_END),
        ("DIAG_cap45_barclose_IS", cap45_bar_close, bars_is, _IS_START, _IS_END),
        ("DIAG_v1_base_d1atr020_IS", unmod_d1atr, bars_is, _IS_START, _IS_END),
    ]

    print("\n================ HARDENED ENGINE DIAGNOSTIC RE-AUDIT ================")
    diag_out: dict[str, Any] = {}
    for label, cfg, bdf, s_d, e_d in diagnostics:
        ev = _eval_cfg(bdf, cfg, start=s_d, end=e_d, n_trials=n_trials, emp_sr_std=emp_sr_std)
        ev.pop("_raw_metrics", None)
        diag_out[label] = ev
        p05 = ev["prop_1000d"]["0.50"]
        p65 = ev["prop_1000d"]["0.65"]
        p65_500 = ev["prop_500d"]["0.65"]
        print(
            f"{label:<26} | n={ev['trades']:3d} WR={ev['wr']*100:4.1f}% PF1x={ev['pf_1x']:.3f} PF2x={ev['pf_2x']:.3f} "
            f"TotR={ev['total_r']:+6.2f}R DD={ev['max_dd_pct']:4.2f}% maxMAE={ev['max_mae_r']:.2f}R | "
            f"DSR(null/emp)={ev['dsr_null']:.3f}/{ev['dsr_emp']:.3f} | "
            f"Inact30d={ev['inactivity']['p_inactivity_breach']*100:4.1f}% (max {ev['inactivity']['max_gap_cal_days']}d)\n"
            f"    1000d 0.50%: pass={p05['pass']*100:5.1f}% blow={p05['blow']*100:4.1f}% fBlow={p05['fblow']*100:4.1f}% | "
            f"0.65%: pass={p65['pass']*100:5.1f}% blow={p65['blow']*100:4.1f}% fBlow={p65['fblow']*100:4.1f}% | "
            f"500d 0.65%: pass={p65_500['pass']*100:5.1f}% blow={p65_500['blow']*100:4.1f}%"
        )

    print(f"\n================ ITERATION 5 SCALE-INVARIANT IS SCREEN (2020-2023, N={n_trials}) ================")
    cand_out: dict[str, Any] = {}
    for tag, overrides in I5_SCALE_INVARIANT_CANDIDATES:
        cfg = replace(StrategyConfig(), **overrides)
        ev = _eval_cfg(bars_is, cfg, start=_IS_START, end=_IS_END, n_trials=n_trials, emp_sr_std=emp_sr_std)
        ev.pop("_raw_metrics", None)
        cand_out[tag] = ev
        yrs = " | ".join(
            f"{y}: {ev['by_year'].get(y, {}).get('total_r', 0.0):+6.2f}R ({ev['by_year'].get(y, {}).get('trades', 0):2d}t)"
            for y in ("2020", "2021", "2022", "2023")
        )
        p05 = ev["prop_1000d"]["0.50"]
        p65 = ev["prop_500d"]["0.65"]
        print(
            f"{tag:<20} | n={ev['trades']:3d} WR={ev['wr']*100:4.1f}% PF1x={ev['pf_1x']:.3f} PF2x={ev['pf_2x']:.3f} "
            f"TotR={ev['total_r']:+6.2f}R SR={ev['sharpe']:.2f} DD={ev['max_dd_pct']:4.2f}% | "
            f"DSR(null/emp)={ev['dsr_null']:.3f}/{ev['dsr_emp']:.3f} | Pos={ev['pos_years']}/4\n"
            f"    Years: {yrs}\n"
            f"    Inact30d={ev['inactivity']['p_inactivity_breach']*100:4.1f}% (max {ev['inactivity']['max_gap_cal_days']}d) | "
            f"500d 0.65%: pass={p65['pass']*100:5.1f}% blow={p65['blow']*100:4.1f}% fBlow={p65['fblow']*100:4.1f}% | "
            f"1000d 0.50%: pass={p05['pass']*100:5.1f}% blow={p05['blow']*100:4.1f}% fBlow={p05['fblow']*100:4.1f}%"
        )

    out_path = _DEFAULT_REPORTS_DIR / "iteration5_python_is_screen.json"
    out_path.write_text(
        json.dumps(
            {
                "n_selection_trials": n_trials,
                "empirical_trial_sr_std": emp_sr_std,
                "oos_runs": registry.oos_run_count(),
                "diagnostics": diag_out,
                "candidates": cand_out,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\nSaved: {out_path}")


SP500_KILL_KEEP_RUNS: list[dict[str, Any]] = [
    {
        "tag": "i5_sp500_d1atr_015",
        "ticker": "S&P 500",
        "sl_cap_d1_atr_mult": 0.15,
        "years": {
            "2020": {"record_id": "dmw6isbv37w6bo7xqzms105r", "trades": 49, "wins": 11, "eod": 6, "pnl_usd": 3408.77},
            "2021": {"record_id": "hfjjrnvhu84fh9dy4gpdon0o", "trades": 31, "wins": 5, "eod": 2, "pnl_usd": -3271.88},
            "2022": {"record_id": "eq17u9mognzunqbt1518vn01", "trades": 38, "wins": 6, "eod": 4, "pnl_usd": 1421.49},
            "2023": {"record_id": "dnx6e5sr2j5gveif6tvlo7se", "trades": 38, "wins": 5, "eod": 3, "pnl_usd": -6424.44},
        },
        "verdict": "KILL FAIL (-$4,866.06 USD, 2/4 positive years)",
    },
    {
        "tag": "i5_sp500_d1atr_020",
        "ticker": "S&P 500",
        "sl_cap_d1_atr_mult": 0.20,
        "years": {
            "2020": {"record_id": "v2agkhvfqn947kwmn0nzwhku", "trades": 83, "wins": 16, "eod": 12, "pnl_usd": -3552.86},
            "2021": {"record_id": "ymkfzd9bgztvk0z1zdqt1dl5", "trades": 60, "wins": 10, "eod": 6, "pnl_usd": -5404.46},
            "2022": {"record_id": "inakf7hizrw4dvho8zsyt76o", "trades": 70, "wins": 8, "eod": 5, "pnl_usd": -4332.79},
            "2023": {"record_id": "fpnafch1jk5t9w39e4mpoq3i", "trades": 72, "wins": 13, "eod": 8, "pnl_usd": -6466.83},
        },
        "verdict": "KILL FAIL (-$19,756.94 USD, 0/4 positive years)",
    },
]


def _load_i5_broker(runs_dir: Path, broker: str) -> dict[str, list[TradeRecord]]:
    out: dict[str, list[TradeRecord]] = {}
    for yr in ("2020", "2021", "2022", "2023", "2024"):
        p = runs_dir / f"st_i5_d1atr015_{yr}_{broker}_trades.json"
        raw = import_strategytune_trades(p, starting_balance=100_000.0)
        out[yr] = [replace(t, trade_id=f"I5_{broker[:3].upper()}_{yr}_{t.trade_id}", grade="A+") for t in raw]
    return out


def _concat(by_yr: dict[str, list[TradeRecord]], yrs: tuple[str, ...]) -> list[TradeRecord]:
    res: list[TradeRecord] = []
    for y in yrs:
        res.extend(by_yr[y])
    res.sort(key=lambda t: (t.entry_ts_ms, t.trade_id))
    return res


def _top_k_fragility(trades: list[TradeRecord]) -> dict[str, Any]:
    ordered_desc = sorted(trades, key=lambda t: t.pnl_usd, reverse=True)
    tot = sum(t.pnl_usd for t in trades)
    out: dict[str, Any] = {"base_usd": round(tot, 2)}
    for k in (5, 10):
        rem = ordered_desc[k:]
        gp = sum(t.pnl_usd for t in rem if t.pnl_usd > 0)
        gl = abs(sum(t.pnl_usd for t in rem if t.pnl_usd < 0))
        pf = gp / gl if gl > 0 else (math.inf if gp > 0 else 0.0)
        out[f"excl_top_{k}_usd"] = round(sum(t.pnl_usd for t in rem), 2)
        out[f"excl_top_{k}_pf"] = round(pf, 3) if math.isfinite(pf) else None
    ex23 = [t for t in trades if not qt_day_date_str(t.qt_day_id).startswith("2023")]
    gp23 = sum(t.pnl_usd for t in ex23 if t.pnl_usd > 0)
    gl23 = abs(sum(t.pnl_usd for t in ex23 if t.pnl_usd < 0))
    out["excl_2023_usd"] = round(sum(t.pnl_usd for t in ex23), 2)
    out["excl_2023_pf"] = round(gp23 / gl23, 3) if gl23 > 0 else None
    return out


def run_real_tick_audit() -> None:
    assert_range_allowed(_IS_START, _WF_END)
    runs_dir = _PROJECTS_ROOT / "02-strategytune-algo" / "runs"
    registry = ExperimentRegistry(_DEFAULT_REGISTRY)
    script_hash = _strategy_sha256_prefix()

    # Log the 2 S&P 500 Daily ATR kill/keep tests honestly as selection trials
    sp_summary: list[dict[str, Any]] = []
    for entry in SP500_KILL_KEEP_RUNS:
        yrs = entry["years"]
        tot_t = sum(y["trades"] for y in yrs.values())
        tot_w = sum(y["wins"] for y in yrs.values())
        tot_eod = sum(y["eod"] for y in yrs.values())
        tot_pnl = round(sum(y["pnl_usd"] for y in yrs.values()), 2)
        pos_y = sum(1 for y in yrs.values() if y["pnl_usd"] > 0)
        sp_summary.append({
            "tag": entry["tag"],
            "ticker": entry["ticker"],
            "sl_cap_d1_atr_mult": entry["sl_cap_d1_atr_mult"],
            "trades": tot_t,
            "wins": tot_w,
            "eod_flats": tot_eod,
            "positive_years": pos_y,
            "net_pnl_usd": tot_pnl,
            "by_year_usd": {y: v["pnl_usd"] for y, v in yrs.items()},
            "verdict": entry["verdict"],
        })
        if not _registry_has_tag(registry, entry["tag"]):
            registry.log_run(
                run_type="selection",
                split="IS",
                params={
                    "ticker": entry["ticker"],
                    "source": "strategytune_icmarkets_v8",
                    "scale_mode": "daily_atr",
                    "sl_cap_mode": "atr_d1",
                    "sl_cap_d1_atr_mult": entry["sl_cap_d1_atr_mult"],
                    "htf_close_timing": "bar_close",
                    "early_close_eod": True,
                    "trade_b_setups": False,
                    "management_mode": "be_1r",
                    "ny_am_entry_start_min": 480,
                    "ny_pm_entry_end_min": 870,
                    "min_rr": 3.0,
                    "start": _IS_START,
                    "end": "2023-12-31",
                },
                metrics={
                    "total_trades": tot_t,
                    "wins": tot_w,
                    "eod_flats": tot_eod,
                    "positive_years": pos_y,
                    "net_pnl_usd": tot_pnl,
                    "account_currency": "USD",
                },
                tag=entry["tag"],
                script_hash=script_hash,
            )

    n_trials = registry.selection_trial_count()
    emp_sr_std = registry.empirical_trial_sr_std()
    bars_5y = _load_bars_upto(_DEFAULT_DATA_DIR, _WF_END)
    cost_cfg = CostConfig()
    cost1 = CostModel(cost_cfg)
    cost2 = CostModel(replace(cost_cfg, stress_multiplier=2.0))
    prop_sim = PropSimulator(PropConfig())

    ic_by_yr = _load_i5_broker(runs_dir, "icmarkets")
    pep_by_yr = _load_i5_broker(runs_dir, "pepperstone")

    # Python hardened 5Y for bar-vs-tick parity
    d1atr_cfg = replace(StrategyConfig(), **I5_SCALE_INVARIANT_CANDIDATES[0][1])
    py_5y_res = BacktestSimulator(d1atr_cfg, cost_cfg, starting_balance=100_000.0).run(bars_5y)
    py_5y_trades = [t for t in py_5y_res.trades if _IS_START <= qt_day_date_str(t.qt_day_id) <= _WF_END]

    broker_results: dict[str, Any] = {}
    tearsheets: dict[str, str] = {}
    ov1_by_broker: dict[str, list[TradeRecord]] = {}
    raw_by_broker: dict[str, list[TradeRecord]] = {}

    for broker, by_yr in [("icmarkets", ic_by_yr), ("pepperstone", pep_by_yr)]:
        raw_5y = _concat(by_yr, ("2020", "2021", "2022", "2023", "2024"))
        ov1_5y = cost1.apply_cost_overlay_to_trades(raw_5y, include_spread=False)
        ov2_5y = cost2.apply_cost_overlay_to_trades(raw_5y, include_spread=True)
        raw_by_broker[broker] = raw_5y
        ov1_by_broker[broker] = ov1_5y

        dr_raw = build_daily_returns_from_trades(raw_5y, 100_000.0, start_date=_IS_START, end_date="2024-12-30")
        dr_1x = build_daily_returns_from_trades(ov1_5y, 100_000.0, start_date=_IS_START, end_date="2024-12-30")
        dr_2x = build_daily_returns_from_trades(ov2_5y, 100_000.0, start_date=_IS_START, end_date="2024-12-30")

        m_raw = compute_metrics(raw_5y, dr_raw, starting_balance=100_000.0, selection_trials=n_trials, sr_trials_std=emp_sr_std)
        m_1x = compute_metrics(ov1_5y, dr_1x, starting_balance=100_000.0, selection_trials=n_trials, sr_trials_std=emp_sr_std)
        m_1x_null = compute_metrics(ov1_5y, dr_1x, starting_balance=100_000.0, selection_trials=n_trials, sr_trials_std=None)
        m_2x = compute_metrics(ov2_5y, dr_2x, starting_balance=100_000.0, selection_trials=n_trials, sr_trials_std=emp_sr_std)

        regimes_b = compute_regime_attribution(ov1_5y, bars=bars_5y)
        inact_b = compute_inactivity_stats(ov1_5y, horizon_days=126)
        frag_b = _top_k_fragility(ov1_5y)
        p500 = prop_sim.simulate_from_trades(ov1_5y, risk_pcts=(0.50, 0.65, 0.75), max_challenge_days=500, conservative_missing_mae=True)
        p1000 = prop_sim.simulate_from_trades(ov1_5y, risk_pcts=(0.50, 0.65, 0.75), max_challenge_days=1000, conservative_missing_mae=True)

        yr_table: dict[str, Any] = {}
        for y in ("2020", "2021", "2022", "2023", "2024"):
            y_end = f"{y}-12-30" if y in ("2020", "2024") else f"{y}-12-31"
            yr_raw = by_yr[y]
            yr_1x = cost1.apply_cost_overlay_to_trades(yr_raw, include_spread=False)
            yr_2x = cost2.apply_cost_overlay_to_trades(yr_raw, include_spread=True)
            my_r = compute_metrics(yr_raw, build_daily_returns_from_trades(yr_raw, 100_000.0, start_date=f"{y}-01-01", end_date=y_end), starting_balance=100_000.0)
            my_1 = compute_metrics(yr_1x, build_daily_returns_from_trades(yr_1x, 100_000.0, start_date=f"{y}-01-01", end_date=y_end), starting_balance=100_000.0)
            my_2 = compute_metrics(yr_2x, build_daily_returns_from_trades(yr_2x, 100_000.0, start_date=f"{y}-01-01", end_date=y_end), starting_balance=100_000.0)
            yr_table[y] = {
                "trades": int(my_r["total_trades"]),
                "pf_raw": round(float(my_r["profit_factor"]), 3),
                "pf_1x": round(float(my_1["profit_factor"]), 3),
                "pf_2x": round(float(my_2["profit_factor"]), 3),
                "net_raw_usd": round(float(my_r["net_pnl_usd"]), 2),
                "net_1x_usd": round(float(my_1["net_pnl_usd"]), 2),
                "net_2x_usd": round(float(my_2["net_pnl_usd"]), 2),
                "dd_1x_pct": round(float(my_1["max_dd_pct"]), 2),
            }

        broker_results[broker] = {
            "trades": int(m_raw["total_trades"]),
            "wr_1x": round(float(m_1x["win_rate"]), 4),
            "pf_raw": round(float(m_raw["profit_factor"]), 3),
            "pf_1x": round(float(m_1x["profit_factor"]), 3),
            "pf_2x": round(float(m_2x["profit_factor"]), 3),
            "net_raw_usd": round(float(m_raw["net_pnl_usd"]), 2),
            "net_1x_usd": round(float(m_1x["net_pnl_usd"]), 2),
            "net_2x_usd": round(float(m_2x["net_pnl_usd"]), 2),
            "sharpe_1x": round(float(m_1x["sharpe_annual"]), 3),
            "dd_1x_pct": round(float(m_1x["max_dd_pct"]), 2),
            "dsr_null": round(float(m_1x_null["deflated_sharpe_ratio"]), 4),
            "dsr_emp": round(float(m_1x["deflated_sharpe_ratio"]), 4),
            "max_year_share": round(float(regimes_b["max_year_r_share"]), 4) if regimes_b.get("max_year_r_share") is not None else None,
            "passes_g7": bool(regimes_b.get("passes_g7", False)),
            "inactivity": inact_b,
            "fragility": frag_b,
            "by_year": yr_table,
            "prop_500d": {f"{s.risk_pct:.2f}": {"pass": round(s.combined_pass_rate, 4), "blow": round(s.blowup_rate, 4), "fblow": round(s.funded_trailing_blowup_rate, 4), "med_d": round(s.median_days_to_pass, 1) if math.isfinite(s.median_days_to_pass) else None, "g4": s.passes_g4} for s in p500},
            "prop_1000d": {f"{s.risk_pct:.2f}": {"pass": round(s.combined_pass_rate, 4), "blow": round(s.blowup_rate, 4), "fblow": round(s.funded_trailing_blowup_rate, 4), "med_d": round(s.median_days_to_pass, 1) if math.isfinite(s.median_days_to_pass) else None, "g4": s.passes_g4} for s in p1000},
            "_m_1x": m_1x,
            "_m_2x": m_2x,
            "_regimes": regimes_b,
            "_p500": p500,
        }

        tag_diag = f"i5_st_nas100_5yr_{broker}_d1atr015"
        if not _registry_has_tag(registry, tag_diag):
            flat_m = {k: v for k, v in m_1x.items() if k not in _SUMMARY_EXCLUDE}
            flat_m["raw_pf"] = float(m_raw["profit_factor"])
            flat_m["raw_net_pnl_usd"] = float(m_raw["net_pnl_usd"])
            flat_m["stress2x_pf"] = float(m_2x["profit_factor"])
            flat_m["account_currency"] = "USD"
            registry.log_run(
                run_type="diagnostic",
                split="WF",
                params={**asdict(d1atr_cfg), "ticker": "Nasdaq 100", "source": f"strategytune_{broker}_v8", "start": _IS_START, "end": "2024-12-30"},
                metrics=flat_m,
                tag=tag_diag,
                script_hash=script_hash,
            )

    ic_n = broker_results["icmarkets"]["trades"]
    pep_n = broker_results["pepperstone"]["trades"]
    diff_pct = abs(ic_n - pep_n) / max(1, ic_n) * 100.0
    parity_5y = {
        "trade_diff_pct": round(diff_pct, 2),
        "ic_trades": ic_n,
        "pep_trades": pep_n,
        "ic_pf": broker_results["icmarkets"]["pf_1x"],
        "pep_pf": broker_results["pepperstone"]["pf_1x"],
        "passes_g6": diff_pct <= 10.0 and broker_results["icmarkets"]["pf_1x"] >= 1.30 and broker_results["pepperstone"]["pf_1x"] >= 1.30,
        "detail": f"5Y trade_diff={diff_pct:.1f}% ({ic_n} vs {pep_n}), IC 1x PF={broker_results['icmarkets']['pf_1x']:.3f}, Pep 1x PF={broker_results['pepperstone']['pf_1x']:.3f}",
    }

    py_365 = [t for t in py_5y_trades if qt_day_date_str(t.qt_day_id) not in ("2020-12-31", "2024-12-31")]
    bar_vs_ic = _match_py_vs_st(py_365, raw_by_broker["icmarkets"])
    ic_vs_pep = _match_py_vs_st(raw_by_broker["icmarkets"], raw_by_broker["pepperstone"])

    for broker, title in [
        ("icmarkets", "Iteration 5 NAS100 DailyATR015 IC Markets 5Yr 2020 2024"),
        ("pepperstone", "Iteration 5 NAS100 DailyATR015 Pepperstone 5Yr 2020 2024"),
    ]:
        br = broker_results[broker]
        gates = evaluate_promotion_gates(
            "WF",
            br["_m_1x"],
            _pick_best_prop(br["_p500"]),
            float(br["_m_2x"]["profit_factor"]),
            broker_parity=parity_5y,
            regimes=br["_regimes"],
            combined_is_wf_trades=len(ov1_by_broker[broker]),
            is_strategytune=True,
        )
        br["gates_5y_1x"] = gates
        h_path, m_path = generate_tearsheet(
            title,
            _DEFAULT_REPORTS_DIR,
            trades=ov1_by_broker[broker],
            metrics=br["_m_1x"],
            prop_summaries=br["_p500"],
            regimes=br["_regimes"],
            gates=gates,
        )
        tearsheets[f"{broker}_html"] = str(h_path)
        tearsheets[f"{broker}_md"] = str(m_path)
        for priv in ("_m_1x", "_m_2x", "_regimes", "_p500"):
            br.pop(priv, None)

    print(f"\n================ S&P 500 SCALE-INVARIANT KILL/KEEP TEST (2020-2023 IS, N={n_trials}) ================")
    for r in sp_summary:
        print(f"  {r['tag']:<20} | n={r['trades']:3d} | Net=${r['net_pnl_usd']:+9.2f} USD | Pos={r['positive_years']}/4 | {r['verdict']}")

    print(f"\n================ NAS100 i5_d1atr_015 5-YEAR REAL-TICK AUDIT (2020-2024, N={n_trials}, emp_std={emp_sr_std:.5f}) ================")
    for b in ("icmarkets", "pepperstone"):
        br = broker_results[b]
        print(
            f"\n[{b.upper()}] n={br['trades']} WR1x={br['wr_1x']*100:.1f}% | "
            f"PF raw={br['pf_raw']:.3f} 1x={br['pf_1x']:.3f} 2x={br['pf_2x']:.3f} | "
            f"Net raw=${br['net_raw_usd']:+.2f} 1x=${br['net_1x_usd']:+.2f} 2x=${br['net_2x_usd']:+.2f} USD | "
            f"DD1x={br['dd_1x_pct']:.2f}% SR1x={br['sharpe_1x']:.2f} DSR(null/emp)={br['dsr_null']:.3f}/{br['dsr_emp']:.3f} | "
            f"MaxYrShare={br['max_year_share']*100:.1f}% (G7={'PASS' if br['passes_g7'] else 'FAIL'})"
        )
        print(
            f"  Inact30d={br['inactivity']['p_inactivity_breach']*100:.1f}% (max {br['inactivity']['max_gap_cal_days']}d, gaps>=30d={br['inactivity']['gaps_ge_30d']}) | "
            f"Fragility(1x): exclTop5=${br['fragility']['excl_top_5_usd']:+.0f} (PF {br['fragility']['excl_top_5_pf']}), "
            f"exclTop10=${br['fragility']['excl_top_10_usd']:+.0f} (PF {br['fragility']['excl_top_10_pf']}), "
            f"excl2023=${br['fragility']['excl_2023_usd']:+.0f} (PF {br['fragility']['excl_2023_pf']})"
        )
        for yr, ym in br["by_year"].items():
            print(f"    {yr}: n={ym['trades']:2d} | PF raw={ym['pf_raw']:.3f} 1x={ym['pf_1x']:.3f} 2x={ym['pf_2x']:.3f} | Net raw=${ym['net_raw_usd']:+9.2f} 1x=${ym['net_1x_usd']:+9.2f} USD")
        for hz in ("prop_500d", "prop_1000d"):
            parts = [f"{rk}%: pass={rv['pass']*100:5.1f}% blow={rv['blow']*100:4.1f}% fBlow={rv['fblow']*100:4.1f}% med={rv['med_d']} G4={'PASS' if rv['g4'] else 'FAIL'}" for rk, rv in br[hz].items()]
            print(f"  {hz:<10} | " + " || ".join(parts))
        for gk, gv in br["gates_5y_1x"].items():
            print(f"    {gk} {gv['name']:<20}: {gv['status']:<10} | {gv['actual']} | {gv['detail']}")

    print(f"\n--- 5Y Parity (i5_d1atr_015) ---")
    print(f"  G6 Parity: PASS={parity_5y['passes_g6']} | {parity_5y['detail']}")
    print(f"  PY vs IC : matched={bar_vs_ic['matched']}/{bar_vs_ic['py_trades']} mean dR={bar_vs_ic['mean_delta_r_st_minus_py']:+.3f}R")
    print(f"  IC vs Pep: matched={ic_vs_pep['matched']}/{ic_vs_pep['py_trades']} mean dR={ic_vs_pep['mean_delta_r_st_minus_py']:+.3f}R")
    print(f"  OOS runs : {registry.oos_run_count()}")

    out_path = _DEFAULT_REPORTS_DIR / "iteration5_real_tick_kill_keep_audit.json"
    out_path.write_text(
        json.dumps(
            {
                "n_selection_trials": n_trials,
                "empirical_trial_sr_std": emp_sr_std,
                "oos_runs": registry.oos_run_count(),
                "sp500_kill_keep": sp_summary,
                "nas100_5y_d1atr015": broker_results,
                "parity_5y": parity_5y,
                "bar_vs_ic_5y": bar_vs_ic,
                "ic_vs_pep_5y": ic_vs_pep,
                "tearsheets": tearsheets,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\nSaved: {out_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Iteration 5 Hardening & Scale-Invariant Kill/Keep Suite")
    parser.add_argument("--phase", choices=["python-is", "real-tick-audit"], required=True)
    args = parser.parse_args()
    if args.phase == "python-is":
        run_python_is()
    elif args.phase == "real-tick-audit":
        run_real_tick_audit()


if __name__ == "__main__":
    main()
