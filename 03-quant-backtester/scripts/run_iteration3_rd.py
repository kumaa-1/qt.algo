"""Reproducible Iteration 3 Principled Structural R&D Suite (2020-2024 ONLY).

Builds cleanly on Iteration 2 Anchor (`i2_syn_am0800_pm1430`):
    sl_cap_mode="pct_price", sl_cap_pct=0.0030, trade_b_setups=False,
    management_mode="be_1r", ny_am_entry_start_min=480, ny_pm_entry_end_min=870

Strict data guardrails:
- `--phase is-ablations` and `--phase is-synthesis` operate EXCLUSIVELY on IS
  (`2020-01-01..2023-12-31`, warmup `2019-12-31`).
- `--phase wf` evaluates ONLY frozen Iteration 3 winner(s) on Gate 3 IS plateau,
  `2024` WF (third-pass WF transparently noted), and StrategyTune `2024` multi-broker parity.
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
from quant_lab.validation.data_splits import assert_range_allowed
from quant_lab.validation.metrics import build_daily_returns_from_trades, compute_metrics
from quant_lab.validation.prop_simulator import PropSimulator
from quant_lab.validation.registry import ExperimentRegistry
from quant_lab.validation.sensitivity import run_sensitivity_grid
from quant_lab.validation.walk_forward import run_quarterly_walk_forward

from run_iteration2_rd import (
    _DEFAULT_DATA_DIR,
    _DEFAULT_REGISTRY,
    _DEFAULT_REPORTS_DIR,
    _IS_END,
    _IS_START,
    _SUMMARY_EXCLUDE,
    _WF_END,
    _WF_START,
    _compact_row,
    _evaluate_run,
    _forensic_breakdown,
    _load_bars_upto,
    _match_py_vs_st,
    _pick_best_prop,
    _print_table,
    _registry_has_tag,
    _strategy_sha256_prefix,
)

# Iteration 2 Anchor (`i2_syn_am0800_pm1430`)
I2_ANCHOR_OVERRIDES: dict[str, Any] = {
    "sl_cap_mode": "pct_price",
    "sl_cap_pct": 0.0030,
    "trade_b_setups": False,
    "management_mode": "be_1r",
    "ny_am_entry_start_min": 480,
    "ny_pm_entry_end_min": 870,
}

# 12 pre-registered single-factor ablations relative to I2 Anchor
I3_SINGLE_FACTOR_ABLATIONS: list[tuple[str, str, dict[str, Any]]] = [
    # I3-A: SL Cap Normalization & Floor (addressing SL >= 50 pt creep at high NQ prices)
    ("I3-A", "i3_a_pct024", {"sl_cap_mode": "pct_price", "sl_cap_pct": 0.0024}),
    ("I3-A", "i3_a_pct026", {"sl_cap_mode": "pct_price", "sl_cap_pct": 0.0026}),
    (
        "I3-A",
        "i3_a_hybrid_pct030_cap50",
        {"sl_cap_mode": "pct_price_capped", "sl_cap_pct": 0.0030, "max_sl_points": 50.0},
    ),
    (
        "I3-A",
        "i3_a_hybrid_pct030_cap45",
        {"sl_cap_mode": "pct_price_capped", "sl_cap_pct": 0.0030, "max_sl_points": 45.0},
    ),
    ("I3-A", "i3_a_min_sl_15", {"min_sl_points": 15.0}),
    # I3-B: Target Completion & Trade Frequency (`min_rr` and `max_tp_rr` strictly within Rule 3 HTF draws)
    ("I3-B", "i3_b_minrr_2_0", {"min_rr": 2.0}),
    ("I3-B", "i3_b_minrr_2_5", {"min_rr": 2.5}),
    ("I3-B", "i3_b_tpcap_3_0", {"min_rr": 3.0, "max_tp_rr": 3.0}),
    ("I3-B", "i3_b_tpcap_3_5", {"min_rr": 3.0, "max_tp_rr": 3.5}),
    ("I3-B", "i3_b_minrr_2_0_tpcap_2_0", {"min_rr": 2.0, "max_tp_rr": 2.0}),
    ("I3-B", "i3_b_minrr_2_0_tpcap_2_5", {"min_rr": 2.0, "max_tp_rr": 2.5}),
    ("I3-B", "i3_b_minrr_2_5_tpcap_3_0", {"min_rr": 2.5, "max_tp_rr": 3.0}),
]

# Populated strictly after inspecting I3-A/I3-B single-factor IS results
I3_SYNTHESIS_CONFIGS: list[tuple[str, str, dict[str, Any]]] = []


def run_is_ablations(
    *,
    data_dir: Path,
    reports_dir: Path,
    registry_path: Path,
) -> dict[str, Any]:
    assert_range_allowed(_IS_START, _IS_END)
    bars_is = _load_bars_upto(data_dir, _IS_END)
    registry = ExperimentRegistry(registry_path)
    cost_cfg = CostConfig()
    script_hash = _strategy_sha256_prefix()

    anchor_cfg = replace(StrategyConfig(), **I2_ANCHOR_OVERRIDES)
    raw_evs: list[tuple[str, str, dict[str, Any], dict[str, Any]]] = [
        (
            "ANCHOR",
            "i2_anchor_am0800_pm1430",
            I2_ANCHOR_OVERRIDES,
            _evaluate_run(
                bars_is,
                anchor_cfg,
                cost_cfg,
                start=_IS_START,
                end=_IS_END,
                run_prop=True,
                run_stress2x=True,
            ),
        )
    ]

    for group, tag, delta in I3_SINGLE_FACTOR_ABLATIONS:
        merged = {**I2_ANCHOR_OVERRIDES, **delta}
        cfg = replace(StrategyConfig(), **merged)
        ev = _evaluate_run(
            bars_is,
            cfg,
            cost_cfg,
            start=_IS_START,
            end=_IS_END,
            run_prop=True,
            run_stress2x=True,
        )
        raw_evs.append((group, tag, delta, ev))
        if not _registry_has_tag(registry, tag):
            flat_m = {k: v for k, v in ev["metrics"].items() if k not in _SUMMARY_EXCLUDE}
            flat_m["stress2x_pf"] = float(ev["stress2x_metrics"]["profit_factor"])
            registry.log_run(
                run_type="selection",
                split="IS",
                params={**asdict(cfg), "start": _IS_START, "end": _IS_END},
                metrics=flat_m,
                tag=tag,
                script_hash=script_hash,
            )

    n_trials = registry.selection_trial_count()
    rows = [_compact_row(g, t, d, ev, n_trials) for g, t, d, ev in raw_evs]
    _print_table(rows, n_trials)

    print("\n--- Per-Year Total R & Prop 0.50% / 1.00% Funded Blowup & Median Days ---")
    for r in rows:
        yrs = r["by_year"]
        y_str = " | ".join(
            f"{y}: {yrs.get(y, {}).get('total_r', 0.0):+6.2f}R ({yrs.get(y, {}).get('trades', 0):2d}t)"
            for y in ("2020", "2021", "2022", "2023")
        )
        p05 = r["prop"]["0.50"]
        p10 = r["prop"]["1.00"]
        print(
            f"{r['tag']:<28} {y_str}\n"
            f"    0.50%: pass={p05['pass']*100:5.1f}% blow={p05['blow']*100:4.1f}% fBlow={p05['funded_blow']*100:4.1f}% medD={p05['median_days']} G4={p05['g4_pass']} | "
            f"1.00%: pass={p10['pass']*100:5.1f}% blow={p10['blow']*100:4.1f}% fBlow={p10['funded_blow']*100:4.1f}% medD={p10['median_days']} G4={p10['g4_pass']}"
        )

    out_json = reports_dir / "iteration3_is_ablations.json"
    out_json.write_text(
        json.dumps({"n_selection_trials": n_trials, "rows": rows}, indent=2),
        encoding="utf-8",
    )
    print(f"\nSaved: {out_json}")
    return {"n_selection_trials": n_trials, "rows": rows}


def run_is_synthesis(
    *,
    data_dir: Path,
    reports_dir: Path,
    registry_path: Path,
) -> dict[str, Any]:
    if not I3_SYNTHESIS_CONFIGS:
        raise RuntimeError(
            "I3_SYNTHESIS_CONFIGS is empty; populate from winning single-factor IS ablations first."
        )
    assert_range_allowed(_IS_START, _IS_END)
    bars_is = _load_bars_upto(data_dir, _IS_END)
    registry = ExperimentRegistry(registry_path)
    cost_cfg = CostConfig()
    script_hash = _strategy_sha256_prefix()

    anchor_cfg = replace(StrategyConfig(), **I2_ANCHOR_OVERRIDES)
    raw_evs: list[tuple[str, str, dict[str, Any], dict[str, Any]]] = [
        (
            "ANCHOR",
            "i2_anchor_am0800_pm1430",
            I2_ANCHOR_OVERRIDES,
            _evaluate_run(
                bars_is,
                anchor_cfg,
                cost_cfg,
                start=_IS_START,
                end=_IS_END,
                run_prop=True,
                run_stress2x=True,
            ),
        )
    ]

    for group, tag, delta in I3_SYNTHESIS_CONFIGS:
        merged = {**I2_ANCHOR_OVERRIDES, **delta}
        cfg = replace(StrategyConfig(), **merged)
        ev = _evaluate_run(
            bars_is,
            cfg,
            cost_cfg,
            start=_IS_START,
            end=_IS_END,
            run_prop=True,
            run_stress2x=True,
        )
        raw_evs.append((group, tag, delta, ev))
        if not _registry_has_tag(registry, tag):
            flat_m = {k: v for k, v in ev["metrics"].items() if k not in _SUMMARY_EXCLUDE}
            flat_m["stress2x_pf"] = float(ev["stress2x_metrics"]["profit_factor"])
            registry.log_run(
                run_type="selection",
                split="IS",
                params={**asdict(cfg), "start": _IS_START, "end": _IS_END},
                metrics=flat_m,
                tag=tag,
                script_hash=script_hash,
            )

    n_trials = registry.selection_trial_count()
    rows = [_compact_row(g, t, d, ev, n_trials) for g, t, d, ev in raw_evs]
    _print_table(rows, n_trials)

    print("\n--- Synthesis Per-Year & Prop Details ---")
    for r in rows:
        yrs = r["by_year"]
        y_str = " | ".join(
            f"{y}: {yrs.get(y, {}).get('total_r', 0.0):+6.2f}R (PF {yrs.get(y, {}).get('pf', 0.0):.2f})"
            for y in ("2020", "2021", "2022", "2023")
        )
        p05 = r["prop"]["0.50"]
        p10 = r["prop"]["1.00"]
        print(
            f"{r['tag']:<32} {y_str}\n"
            f"    0.50%: pass={p05['pass']*100:5.1f}% blow={p05['blow']*100:4.1f}% fBlow={p05['funded_blow']*100:4.1f}% medD={p05['median_days']} G4={p05['g4_pass']}\n"
            f"    1.00%: pass={p10['pass']*100:5.1f}% blow={p10['blow']*100:4.1f}% fBlow={p10['funded_blow']*100:4.1f}% medD={p10['median_days']} G4={p10['g4_pass']}"
        )

    out_json = reports_dir / "iteration3_is_synthesis.json"
    out_json.write_text(
        json.dumps({"n_selection_trials": n_trials, "rows": rows}, indent=2),
        encoding="utf-8",
    )
    print(f"\nSaved: {out_json}")
    return {"n_selection_trials": n_trials, "rows": rows}


def run_wf_validation(
    *,
    data_dir: Path,
    reports_dir: Path,
    registry_path: Path,
) -> dict[str, Any]:
    assert_range_allowed(_IS_START, _WF_END)
    bars_is = _load_bars_upto(data_dir, _IS_END)
    bars_all = _load_bars_upto(data_dir, _WF_END)
    registry = ExperimentRegistry(registry_path)
    cost_cfg = CostConfig()
    script_hash = _strategy_sha256_prefix()
    n_trials = registry.selection_trial_count()

    primary_overrides = {
        **I2_ANCHOR_OVERRIDES,
        "sl_cap_mode": "pct_price_capped",
        "sl_cap_pct": 0.0030,
        "max_sl_points": 45.0,
    }
    backup_overrides = {
        **I2_ANCHOR_OVERRIDES,
        "sl_cap_mode": "pct_price_capped",
        "sl_cap_pct": 0.0030,
        "max_sl_points": 50.0,
    }
    primary_cfg = replace(StrategyConfig(), **primary_overrides)
    backup_cfg = replace(StrategyConfig(), **backup_overrides)

    # 1. Gate 3 IS Parameter Plateau (54 cells around hybrid cap45 winner)
    existing_i3_g3 = [
        r
        for r in registry.load_all()
        if r.get("tag") == "g3_sensitivity" and "max_sl_points" in (r.get("params") or {})
    ]
    if len(existing_i3_g3) == 54:
        print("Reusing 54 logged Iteration 3 Gate 3 IS plateau cells...")
        grid_rows = [
            {
                **r["params"],
                "total_trades": int(r["metrics"]["total_trades"]),
                "win_rate": float(r["metrics"]["win_rate"]),
                "profit_factor": float(r["metrics"]["profit_factor"]),
                "expectancy_r": float(r["metrics"]["expectancy_r"]),
                "total_r": float(r["metrics"]["total_r"]),
                "net_pnl_usd": float(r["metrics"]["net_pnl_usd"]),
                "sharpe_annual": float(r["metrics"]["sharpe_annual"]),
                "max_dd_pct": float(r["metrics"]["max_dd_pct"]),
                "passed": bool(r["metrics"]["passed"]),
            }
            for r in existing_i3_g3
        ]
        grid_df = pd.DataFrame(grid_rows)
        passing_cells = int(grid_df["passed"].sum())
        plateau = {
            "grid_df": grid_df,
            "total_cells": len(grid_df),
            "passing_cells": passing_cells,
            "plateau_pass_rate": float(passing_cells / len(grid_df)),
            "passes_g3": bool(passing_cells / len(grid_df) >= 0.75),
        }
    else:
        print("Running Iteration 3 Gate 3 IS +-20% Parameter Plateau (54 cells)...")
        plateau = run_sensitivity_grid(
            bars_is,
            primary_cfg,
            cost_cfg,
            start=_IS_START,
            end=_IS_END,
            param_axes={
                "sl_cap_pct": [0.0024, 0.0030, 0.0036],
                "max_sl_points": [40.0, 45.0, 50.0],
                "reaction_lookback_bars": [6, 8, 10],
                "fractal_k": [1, 2],
            },
            registry=registry,
        )
        grid_df = plateau["grid_df"]

    print(
        f"Gate 3 Plateau: {plateau['passing_cells']}/{plateau['total_cells']} "
        f"({plateau['plateau_pass_rate']*100:.1f}%) PASS | "
        f"PF min={grid_df['profit_factor'].min():.3f}, max={grid_df['profit_factor'].max():.3f}"
    )

    # 2. Evaluate Primary (cap45) & Backup (cap50) across IS, WF (2024), and IS+WF (2020-2024)
    ev_is = _evaluate_run(
        bars_is, primary_cfg, cost_cfg, start=_IS_START, end=_IS_END,
        n_trials_for_dsr=n_trials, run_prop=True, run_stress2x=True,
    )
    ev_wf = _evaluate_run(
        bars_all, primary_cfg, cost_cfg, start=_WF_START, end=_WF_END,
        n_trials_for_dsr=n_trials, run_prop=True, run_stress2x=True,
    )
    ev_iswf = _evaluate_run(
        bars_all, primary_cfg, cost_cfg, start=_IS_START, end=_WF_END,
        n_trials_for_dsr=n_trials, run_prop=True, run_stress2x=True,
    )
    ev_bkp_wf = _evaluate_run(
        bars_all, backup_cfg, cost_cfg, start=_WF_START, end=_WF_END,
        n_trials_for_dsr=n_trials, run_prop=True, run_stress2x=True,
    )
    ev_bkp_iswf = _evaluate_run(
        bars_all, backup_cfg, cost_cfg, start=_IS_START, end=_WF_END,
        n_trials_for_dsr=n_trials, run_prop=True, run_stress2x=True,
    )

    q_wf = run_quarterly_walk_forward(bars_all, primary_cfg, cost_cfg, year=2024)
    q_bkp = run_quarterly_walk_forward(bars_all, backup_cfg, cost_cfg, year=2024)

    for tag, cfg_obj, ev_obj in [
        ("i3_wf_2024_primary_cap45", primary_cfg, ev_wf),
        ("i3_wf_2024_backup_cap50", backup_cfg, ev_bkp_wf),
    ]:
        if not _registry_has_tag(registry, tag):
            flat_m = {k: v for k, v in ev_obj["metrics"].items() if k not in _SUMMARY_EXCLUDE}
            flat_m["stress2x_pf"] = float(ev_obj["stress2x_metrics"]["profit_factor"])
            registry.log_run(
                run_type="diagnostic",
                split="WF",
                params={**asdict(cfg_obj), "start": _WF_START, "end": _WF_END},
                metrics=flat_m,
                tag=tag,
                script_hash=script_hash,
            )

    # 3. StrategyTune 2024 Multi-Broker Parity for both cap45 and cap50
    runs_dir = _PROJECTS_ROOT / "02-strategytune-algo" / "runs"
    cost1_ov = CostModel(cost_cfg)
    cost2_ov = CostModel(replace(cost_cfg, stress_multiplier=2.0))

    def _eval_st_pair(
        label: str,
        ic_file: str,
        pep_file: str,
        cfg_obj: StrategyConfig,
        py_wf_trades: list[Any],
    ) -> dict[str, Any]:
        ic_p = runs_dir / ic_file
        pep_p = runs_dir / pep_file
        if not (ic_p.exists() and pep_p.exists()):
            return {}
        out_b: dict[str, Any] = {}
        raw_by_b: dict[str, list[Any]] = {}
        for b_key, b_path in [("icmarkets", ic_p), ("pepperstone", pep_p)]:
            raw_t = import_strategytune_trades(b_path, starting_balance=100_000.0)
            ov1_t = cost1_ov.apply_cost_overlay_to_trades(raw_t, include_spread=False)
            ov2_t = cost2_ov.apply_cost_overlay_to_trades(raw_t, include_spread=True)
            d_raw = build_daily_returns_from_trades(raw_t, 100_000.0, start_date=_WF_START, end_date="2024-12-30")
            d_ov1 = build_daily_returns_from_trades(ov1_t, 100_000.0, start_date=_WF_START, end_date="2024-12-30")
            d_ov2 = build_daily_returns_from_trades(ov2_t, 100_000.0, start_date=_WF_START, end_date="2024-12-30")
            m_raw = compute_metrics(raw_t, d_raw, starting_balance=100_000.0, selection_trials=n_trials)
            m_ov1 = compute_metrics(ov1_t, d_ov1, starting_balance=100_000.0, selection_trials=n_trials)
            m_ov2 = compute_metrics(ov2_t, d_ov2, starting_balance=100_000.0, selection_trials=n_trials)
            raw_by_b[b_key] = raw_t
            out_b[b_key] = {
                "trades": int(m_raw["total_trades"]),
                "wr_raw": float(m_raw["win_rate"]),
                "pf_raw": float(m_raw["profit_factor"]),
                "pnl_raw": float(m_raw["net_pnl_usd"]),
                "pf_1x": float(m_ov1["profit_factor"]),
                "pnl_1x": float(m_ov1["net_pnl_usd"]),
                "pf_2x": float(m_ov2["profit_factor"]),
                "max_dd_raw": float(m_raw["max_dd_pct"]),
            }
            tag_b = f"i3_st_2024_{label}_{b_key}"
            if not _registry_has_tag(registry, tag_b):
                flat_b = {k: v for k, v in m_ov1.items() if k not in _SUMMARY_EXCLUDE}
                flat_b["raw_pf"] = float(m_raw["profit_factor"])
                flat_b["raw_net_pnl_usd"] = float(m_raw["net_pnl_usd"])
                flat_b["stress2x_pf"] = float(m_ov2["profit_factor"])
                registry.log_run(
                    run_type="diagnostic",
                    split="WF",
                    params={
                        **asdict(cfg_obj),
                        "source": f"strategytune_{b_key}",
                        "start": _WF_START,
                        "end": "2024-12-30",
                    },
                    metrics=flat_b,
                    tag=tag_b,
                    script_hash=script_hash,
                )

        ic_n = out_b["icmarkets"]["trades"]
        pep_n = out_b["pepperstone"]["trades"]
        diff_pct = abs(ic_n - pep_n) / max(1, ic_n) * 100.0
        py_365 = [t for t in py_wf_trades if qt_day_date_str(t.qt_day_id) <= "2024-12-30"]
        out_b["broker_parity"] = {
            "trade_count_diff_pct": diff_pct,
            "ic_trades": ic_n,
            "pep_trades": pep_n,
            "ic_pf_raw": out_b["icmarkets"]["pf_raw"],
            "pep_pf_raw": out_b["pepperstone"]["pf_raw"],
            "ic_pf": out_b["icmarkets"]["pf_1x"],
            "pep_pf": out_b["pepperstone"]["pf_1x"],
        }
        out_b["bar_vs_tick_ic"] = _match_py_vs_st(py_365, raw_by_b["icmarkets"])
        out_b["ic_vs_pep"] = _match_py_vs_st(raw_by_b["icmarkets"], raw_by_b["pepperstone"])
        return out_b

    st_cap45 = _eval_st_pair(
        "cap45",
        "st_i3_cap45_2024_icmarkets_trades.json",
        "st_i3_cap45_2024_pepperstone_trades.json",
        primary_cfg,
        ev_wf["trades"],
    )
    st_cap50 = _eval_st_pair(
        "cap50",
        "st_i3_cap50_2024_icmarkets_trades.json",
        "st_i3_cap50_2024_pepperstone_trades.json",
        backup_cfg,
        ev_bkp_wf["trades"],
    )

    # 4. Generate Interactive Tear Sheets for cap45 IS and IS+WF
    prop_is_list = list(ev_is["prop_map"].values())
    prop_iswf_list = list(ev_iswf["prop_map"].values())
    gates_is = evaluate_promotion_gates(
        "IS",
        ev_is["metrics"],
        _pick_best_prop(prop_is_list),
        float(ev_is["stress2x_metrics"]["profit_factor"]),
        plateau_pass_rate=float(plateau["plateau_pass_rate"]),
        broker_parity=None,
        regimes=ev_is["regimes"],
        combined_is_wf_trades=len(ev_iswf["trades"]),
    )
    gates_iswf = evaluate_promotion_gates(
        "WF",
        ev_iswf["metrics"],
        _pick_best_prop(prop_iswf_list),
        float(ev_iswf["stress2x_metrics"]["profit_factor"]),
        plateau_pass_rate=float(plateau["plateau_pass_rate"]),
        broker_parity=st_cap45.get("broker_parity"),
        regimes=ev_iswf["regimes"],
        combined_is_wf_trades=len(ev_iswf["trades"]),
    )
    ts_is_html, ts_is_md = generate_tearsheet(
        "Iteration 3 Hybrid Cap45 IS 2020 2023",
        reports_dir,
        trades=ev_is["trades"],
        metrics=ev_is["metrics"],
        prop_summaries=prop_is_list,
        regimes=ev_is["regimes"],
        gates=gates_is,
        plateau_df=grid_df,
    )
    ts_iswf_html, ts_iswf_md = generate_tearsheet(
        "Iteration 3 Hybrid Cap45 IS WF 2020 2024",
        reports_dir,
        trades=ev_iswf["trades"],
        metrics=ev_iswf["metrics"],
        prop_summaries=prop_iswf_list,
        regimes=ev_iswf["regimes"],
        gates=gates_iswf,
        plateau_df=grid_df,
    )

    print("\n================ ITERATION 3 VALIDATION SUMMARY ================")
    for lbl, ev_o in [
        ("Cap45 IS (2020-2023)", ev_is),
        ("Cap45 WF (2024)", ev_wf),
        ("Cap45 IS+WF (2020-2024)", ev_iswf),
        ("Cap50 WF (2024)", ev_bkp_wf),
        ("Cap50 IS+WF (2020-2024)", ev_bkp_iswf),
    ]:
        m = ev_o["metrics"]
        m2 = ev_o["stress2x_metrics"]
        p05 = ev_o["prop_map"][0.5]
        p10 = ev_o["prop_map"][1.0]
        print(
            f"{lbl:<24} n={m['total_trades']:3d} WR={m['win_rate']*100:4.1f}% "
            f"PF1x={m['profit_factor']:.3f} PF2x={m2['profit_factor']:.3f} "
            f"TotR={m['total_r']:+6.2f}R Net=${m['net_pnl_usd']:+9.2f} "
            f"DD={m['max_dd_pct']:4.2f}% DSR={m['deflated_sharpe_ratio']:.3f} | "
            f"P0.5={p05.combined_pass_rate*100:4.1f}/{p05.blowup_rate*100:4.1f}/{p05.funded_trailing_blowup_rate*100:4.1f}% "
            f"P1.0={p10.combined_pass_rate*100:4.1f}/{p10.blowup_rate*100:4.1f}%"
        )

    print("\n--- 2024 Quarterly Breakdown (Cap45 vs Cap50) ---")
    for label, q_obj in [("Cap45", q_wf), ("Cap50", q_bkp)]:
        parts = []
        for qn, qr in q_obj["quarters"].items():
            pfv = float(qr["profit_factor"])
            pfs = f"{pfv:.2f}" if math.isfinite(pfv) else "INF"
            parts.append(f"{qn}: {qr['total_r']:+5.2f}R ({qr['total_trades']:2d}t, PF {pfs})")
        print(f"  {label}: " + " | ".join(parts) + f" | ProfQ={q_obj['profitable_quarters']}/4")

    print("\n--- Gate 3 Marginal Profit Factors (IS 2020-2023) ---")
    for col in ("sl_cap_pct", "max_sl_points", "reaction_lookback_bars", "fractal_k"):
        marg = grid_df.groupby(col)["profit_factor"].agg(["mean", "min", "max"])
        parts = [
            f"{idx}: mean={r['mean']:.3f} [{r['min']:.3f}..{r['max']:.3f}]"
            for idx, r in marg.iterrows()
        ]
        print(f"  {col}: " + " | ".join(parts))

    for label, st_obj in [("Cap45", st_cap45), ("Cap50", st_cap50)]:
        if not st_obj:
            continue
        bp = st_obj["broker_parity"]
        ic_s = st_obj["icmarkets"]
        pep_s = st_obj["pepperstone"]
        bvt = st_obj["bar_vs_tick_ic"]
        ivp = st_obj["ic_vs_pep"]
        print(f"\n--- Gate 6 Multi-Broker 2024 Parity ({label}) ---")
        print(
            f"  IC Markets : {ic_s['trades']}t | raw PF={ic_s['pf_raw']:.3f} (${ic_s['pnl_raw']:+.2f}) | "
            f"1x PF={ic_s['pf_1x']:.3f} (${ic_s['pnl_1x']:+.2f}) | 2x PF={ic_s['pf_2x']:.3f}"
        )
        print(
            f"  Pepperstone: {pep_s['trades']}t | raw PF={pep_s['pf_raw']:.3f} (${pep_s['pnl_raw']:+.2f}) | "
            f"1x PF={pep_s['pf_1x']:.3f} (${pep_s['pnl_1x']:+.2f}) | 2x PF={pep_s['pf_2x']:.3f}"
        )
        print(
            f"  Count diff: {bp['trade_count_diff_pct']:.1f}% | Bar-vs-Tick IC: {bvt['matched']}/{bvt['py_trades']} "
            f"mean dR={bvt['mean_delta_r_st_minus_py']:+.3f}R | pairs={bvt['outcome_pairs']}"
        )
        print(
            f"  IC-vs-Pep  : {ivp['matched']}/{ivp['py_trades']} matched "
            f"mean dR(Pep-IC)={ivp['mean_delta_r_st_minus_py']:+.3f}R | pairs={ivp['outcome_pairs']}"
        )

    payload = {
        "n_selection_trials": n_trials,
        "plateau": {
            "total_cells": int(plateau["total_cells"]),
            "passing_cells": int(plateau["passing_cells"]),
            "plateau_pass_rate": float(plateau["plateau_pass_rate"]),
            "passes_g3": bool(plateau["passes_g3"]),
            "min_pf": float(grid_df["profit_factor"].min()),
            "max_pf": float(grid_df["profit_factor"].max()),
        },
        "cap45_is": _compact_row("I3-PRI", "i3_cap45_is", primary_overrides, ev_is, n_trials),
        "cap45_wf": _compact_row("I3-PRI", "i3_cap45_wf", primary_overrides, ev_wf, n_trials),
        "cap45_iswf": _compact_row("I3-PRI", "i3_cap45_iswf", primary_overrides, ev_iswf, n_trials),
        "cap50_wf": _compact_row("I3-BKP", "i3_cap50_wf", backup_overrides, ev_bkp_wf, n_trials),
        "cap50_iswf": _compact_row("I3-BKP", "i3_cap50_iswf", backup_overrides, ev_bkp_iswf, n_trials),
        "strategytune_2024": {"cap45": st_cap45, "cap50": st_cap50},
        "tearsheets": {
            "is_html": str(ts_is_html),
            "is_md": str(ts_is_md),
            "iswf_html": str(ts_iswf_html),
            "iswf_md": str(ts_iswf_md),
        },
    }
    out_json = reports_dir / "iteration3_wf_validation.json"
    out_json.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"\nSaved: {out_json}\nTearsheets: {ts_is_html}, {ts_iswf_html}")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Iteration 3 Principled Structural R&D Suite")
    parser.add_argument(
        "--phase",
        choices=["is-ablations", "is-synthesis", "wf"],
        required=True,
    )
    parser.add_argument("--data-dir", type=Path, default=_DEFAULT_DATA_DIR)
    parser.add_argument("--reports-dir", type=Path, default=_DEFAULT_REPORTS_DIR)
    parser.add_argument("--registry", type=Path, default=_DEFAULT_REGISTRY)
    args = parser.parse_args()

    if args.phase == "is-ablations":
        run_is_ablations(
            data_dir=args.data_dir,
            reports_dir=args.reports_dir,
            registry_path=args.registry,
        )
    elif args.phase == "is-synthesis":
        run_is_synthesis(
            data_dir=args.data_dir,
            reports_dir=args.reports_dir,
            registry_path=args.registry,
        )
    elif args.phase == "wf":
        run_wf_validation(
            data_dir=args.data_dir,
            reports_dir=args.reports_dir,
            registry_path=args.registry,
        )


if __name__ == "__main__":
    main()
