"""Single-shot 2025-2026 Locked OOS evaluation & 7-year (2020-2026) audit for QT-Specialist v2.1.

Authorized explicitly by user on 2027-01-01 in 5%/10% Swing / news-permissive scope.
Strict guardrails:
- ZERO strategy or parameter modifications (frozen ES QT-Q1X v1 + NQ NY-AMDX v8, 0.50%/leg).
- v1 (`experiment_registry.jsonl`) and v3 (`experiment_registry_v3.jsonl`) remain
  byte-for-byte untouched (SHA-256 verified before and after, oos_runs == 0).
- Logs ONLY 2 idempotent `run_type="diagnostic", split="OOS"` records to
  `experiment_registry_v2.jsonl` (selection_trial_count stays 17; zero
  `deflated_sharpe_ratio` keys written to registry metrics).
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any

import numpy as np

_SCRIPT_DIR = Path(__file__).resolve().parent
_PKG_ROOT = _SCRIPT_DIR.parent
for _p in (str(_PKG_ROOT), str(_SCRIPT_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from quant_lab.config import PortfolioConfig  # noqa: E402
from quant_lab.engine.macro_calendar import count_news_window_violations  # noqa: E402
from quant_lab.engine.portfolio import PortfolioSimulator  # noqa: E402
from quant_lab.engine.sessions import US_EARLY_CLOSE_DATES  # noqa: E402
from quant_lab.reports.tearsheet import evaluate_promotion_gates, generate_tearsheet  # noqa: E402
from quant_lab.strategies.base import TradeRecord  # noqa: E402
from quant_lab.validation.data_splits import assert_range_allowed  # noqa: E402
from quant_lab.validation.metrics import (  # noqa: E402
    build_daily_returns_from_trades,
    compute_metrics,
)
from quant_lab.validation.overfitting import min_track_record_length  # noqa: E402
from quant_lab.validation.prop_simulator import PropSimulator, prop_config_preset  # noqa: E402
from quant_lab.validation.registry import ExperimentRegistry  # noqa: E402

import run_qt_specialist_v2_1 as v21  # noqa: E402

UNLOCK_REASON = (
    "User explicitly unlocked single-shot 2025-2026 Locked OOS evaluation on frozen "
    "QT-Specialist v2.1 (ES QT-Q1X v1 + NQ NY-AMDX v8) in 5%/10% Swing scope on 2027-01-01."
)

OOS_START = "2025-01-01"
OOS_END = "2026-12-20"
OOS_YEARS: tuple[str, ...] = ("2025", "2026")

SEVEN_YR_START = "2020-01-01"
SEVEN_YR_END = "2026-12-20"
SEVEN_YR_YEARS: tuple[str, ...] = ("2020", "2021", "2022", "2023", "2024", "2025", "2026")

STARTING_BALANCE = 100_000.0
FROZEN_RISK_PCT = 0.50

_RUNS_DIR = v21._DEFAULT_RUNS_DIR
_REPORTS_DIR = _PKG_ROOT / "reports"
_V1_REG = _REPORTS_DIR / "experiment_registry.jsonl"
_V2_REG = _REPORTS_DIR / "experiment_registry_v2.jsonl"
_V3_REG = _REPORTS_DIR / "experiment_registry_v3.jsonl"
_VAL_AUDIT_JSON = _REPORTS_DIR / "qt_specialist_v2_1_validation_audit.json"


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _count_intraday_and_early_close_issues(trades: list[TradeRecord]) -> dict[str, Any]:
    overnight: list[str] = []
    late: list[str] = []
    for trade in trades:
        en_day, _, _, _ = v21._ny_clock(trade.entry_ts_ms)
        ex_day, ex_date, ex_min, ex_sec = v21._ny_clock(trade.exit_ts_ms)
        if en_day != ex_day:
            overnight.append(trade.trade_id)
        max_min = 785 if ex_date in US_EARLY_CLOSE_DATES else 965
        ok = ex_min < max_min or (
            ex_min == max_min and ex_sec == 0 and trade.exit_ts_ms % 1000 == 0
        )
        if not ok:
            late.append(f"{trade.trade_id}({ex_date} {ex_min // 60:02d}:{ex_min % 60:02d})")
    return {
        "overnight_holds": len(overnight),
        "late_exits": len(late),
        "overnight_ids": overnight,
        "late_ids": late,
    }


def evaluate_oos_scorecard(
    *,
    ic_oos_pf_1x: float,
    pep_oos_pf_1x: float,
    broker_count_diff_pct: float,
    ic_es_news: int,
    pep_es_news: int,
    ic_inact_30d: float,
    pep_inact_30d: float,
) -> dict[str, Any]:
    """Evaluate pre-registered single-shot 2025-2026 OOS scorecard (5%/10% Swing scope)."""
    checks = {
        "oos_1x_pf_both_ge_1_15": bool(ic_oos_pf_1x >= 1.15 and pep_oos_pf_1x >= 1.15),
        "oos_broker_count_diff_le_10pct": bool(broker_count_diff_pct <= 10.0),
        "oos_es_news_zero": bool(ic_es_news == 0 and pep_es_news == 0),
        "oos_inactivity_le_5pct": bool(ic_inact_30d <= 0.05 and pep_inact_30d <= 0.05),
    }
    if all(checks.values()):
        verdict = "PASS"
    elif checks["oos_1x_pf_both_ge_1_15"] is False and (ic_oos_pf_1x < 1.0 or pep_oos_pf_1x < 1.0):
        verdict = "FAIL"
    else:
        verdict = "CONDITIONAL"
    return {
        "verdict": verdict,
        "all_pass": all(checks.values()),
        "checks": checks,
        "values": {
            "ic_oos_pf_1x": float(ic_oos_pf_1x),
            "pep_oos_pf_1x": float(pep_oos_pf_1x),
            "broker_count_diff_pct": float(broker_count_diff_pct),
            "ic_es_news": int(ic_es_news),
            "pep_es_news": int(pep_es_news),
            "ic_inact_30d": float(ic_inact_30d),
            "pep_inact_30d": float(pep_inact_30d),
        },
    }


def _script_sha256_prefix() -> str:
    h = hashlib.sha256()
    for p in (Path(__file__).resolve(), _SCRIPT_DIR / "run_qt_specialist_v2_1.py"):
        h.update(p.name.encode("utf-8"))
        h.update(p.read_bytes())
    return h.hexdigest()[:16]


def _load_n_eff_comb() -> int:
    if not _VAL_AUDIT_JSON.exists():
        return 4
    d = json.loads(_VAL_AUDIT_JSON.read_text(encoding="utf-8"))
    val = float(d["n_eff_summary"]["v2_combined_nq_es_all_17"])
    return max(1, int(round(val)))


def _log_oos_diagnostic_if_missing(
    *,
    registry: ExperimentRegistry,
    tag: str,
    broker_id: str,
    oos_block: dict[str, Any],
    seven_yr_block: dict[str, Any],
    es_news: int,
    nq_news: int,
    script_hash: str,
) -> bool:
    if any(r.get("tag") == tag for r in registry.load_all()):
        return False
    metrics = {
        "broker": broker_id,
        "account_currency": "USD",
        "risk_pct_per_leg": FROZEN_RISK_PCT,
        "oos_total_trades": int(oos_block["total_trades"]),
        "oos_pf_raw": oos_block["pf_raw"],
        "oos_pf_1x": oos_block["pf_1x"],
        "oos_pf_2x": oos_block["pf_2x"],
        "oos_net_raw_usd": oos_block["net_raw_usd"],
        "oos_net_1x_usd": oos_block["net_1x_usd"],
        "oos_net_2x_usd": oos_block["net_2x_usd"],
        "oos_total_r_1x": oos_block["total_r_1x"],
        "sharpe_annual": oos_block["sharpe_1x"],
        "oos_max_dd_1x_pct": oos_block["max_dd_1x_pct"],
        "oos_daily_corr_es_nq": oos_block["daily_corr_es_nq"],
        "oos_inactivity_30d": oos_block["inactivity"]["p_inactivity_breach"],
        "oos_es_news_violations": int(es_news),
        "oos_nq_news_violations": int(nq_news),
        "seven_yr_total_trades": int(seven_yr_block["total_trades"]),
        "seven_yr_pf_1x": seven_yr_block["pf_1x"],
        "seven_yr_pf_2x": seven_yr_block["pf_2x"],
        "seven_yr_net_1x_usd": seven_yr_block["net_1x_usd"],
        "seven_yr_sharpe_1x": seven_yr_block["sharpe_1x"],
        "seven_yr_max_dd_1x_pct": seven_yr_block["max_dd_1x_pct"],
        "seven_yr_dsr_pooled_emp": seven_yr_block["dsr"]["dsr_pooled_emp"],
        "seven_yr_dsr_v2_emp": seven_yr_block["dsr"]["dsr_v2_emp"],
    }
    assert "deflated_sharpe_ratio" not in metrics
    registry.log_run(
        run_type="diagnostic",
        split="OOS",
        params={
            "strategy": "QT-Specialist v2.1",
            "legs": [v21.LEG_ES, v21.LEG_NQ],
            "broker": broker_id,
            "start": OOS_START,
            "end": OOS_END,
            "risk_pct_per_leg": FROZEN_RISK_PCT,
            "unlock_reason": UNLOCK_REASON,
        },
        metrics=metrics,
        tag=tag,
        script_hash=script_hash,
    )
    return True


def _fmt_pf(val: float | None) -> str:
    if val is None or not math.isfinite(val):
        return "inf"
    return f"{val:.3f}"


def _write_markdown(out_path: Path, data: dict[str, Any]) -> None:
    sc = data["oos_scorecard"]
    lines = [
        "# QT-Specialist v2.1 — Single-Shot `2025–2026` Locked OOS & 7-Year (`2020–2026`) Audit",
        "",
        f"- **OOS Scorecard Verdict (`5%/10%` Swing Scope):** **`{sc['verdict']}`**",
        f"- **Checks:** `{json.dumps(sc['checks'])}`",
        "- **Account Currency:** `USD` (`$100,000` start, frozen `0.50%/leg`, zero parameter changes)",
        f"- **Registries:** `v1` untouched (`OOS=0`), `v3` untouched (`OOS=0`), `v2` selection=`{data['registries_after']['v2']['selection_trials']}` (`OOS={data['registries_after']['v2']['oos_runs']}` diagnostic rows)",
        "",
        "## 1. Locked OOS (`2025-01-01..2026-12-20`) Real-Tick Performance (`USD`)",
        "",
        "| Broker | Leg / Portfolio | Trades | WR (`1×`) | PF Raw | PF `1×` | PF `2×` | Net Raw (`USD`) | Net `1×` (`USD`) | Net `2×` (`USD`) | SR (`1×`) | DD (`1×`) | `±5m` News |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | ---: | ---: | ---: | ---: | ---: | :---: |",
    ]
    for bid in ("icmarkets", "pepperstone"):
        b = data["brokers"][bid]
        for label, row in (
            ("`ES QT-Q1X v1`", b["es_q1x_oos"]),
            ("`NQ NY-AMDX v8`", b["nq_amdx_v8_oos"]),
            ("**Combined (`0.50%/leg`)**", b["portfolio_oos_050"]),
        ):
            nw = (
                f"ES={b['per_leg_news_counts_oos'][v21.LEG_ES]}, NQ={b['per_leg_news_counts_oos'][v21.LEG_NQ]}"
                if "Combined" in label
                else str(row["news_violations"])
            )
            lines.append(
                f"| {b['broker_label']} | {label} | {row['total_trades']} "
                f"| {row['win_rate_1x']*100:.1f}% | {_fmt_pf(row['pf_raw'])} "
                f"| {_fmt_pf(row['pf_1x'])} | {_fmt_pf(row['pf_2x'])} "
                f"| `${row['net_raw_usd']:+,.2f}` | `${row['net_1x_usd']:+,.2f}` "
                f"| `${row['net_2x_usd']:+,.2f}` | {row['sharpe_1x']:+.3f} "
                f"| {row['max_dd_1x_pct']:.2f}% | {nw} |"
            )

    lines.extend(
        [
            "",
            "## 2. Full 7-Year (`2020-01-01..2026-12-20`) Real-Tick Performance (`USD`)",
            "",
            "| Broker | Leg / Portfolio | Trades | PF Raw | PF `1×` | PF `2×` | Net `1×` (`USD`) | SR (`1×`) | DD (`1×`) | Pos Yrs | `30d` Inact |",
            "| :--- | :--- | :---: | :---: | :---: | :---: | ---: | ---: | ---: | :---: | :---: |",
        ]
    )
    for bid in ("icmarkets", "pepperstone"):
        b = data["brokers"][bid]
        for label, row in (
            ("`ES QT-Q1X v1`", b["es_q1x_7y"]),
            ("`NQ NY-AMDX v8`", b["nq_amdx_v8_7y"]),
            ("**Combined (`0.50%/leg`)**", b["portfolio_7y_050"]),
        ):
            inact = f"{row['inactivity']['p_inactivity_breach']*100:.2f}%"
            lines.append(
                f"| {b['broker_label']} | {label} | {row['total_trades']} "
                f"| {_fmt_pf(row['pf_raw'])} | {_fmt_pf(row['pf_1x'])} | {_fmt_pf(row['pf_2x'])} "
                f"| `${row['net_1x_usd']:+,.2f}` | {row['sharpe_1x']:+.3f} "
                f"| {row['max_dd_1x_pct']:.2f}% | {row['pos_years']}/7 | {inact} |"
            )

    lines.extend(
        [
            "",
            "## 3. 7-Year PSR / MinTRL / DSR (`2020–2026`, `0.50%/leg`, `1×` Costs)",
            "",
            "| Broker | Leg | SR (Ann) | PSR (`N=1`) | MinTRL (`N=1`) | DSR (`N_eff=4`) | DSR (`N_v2=17`) | DSR (`N=87`) |",
            "| :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for bid in ("icmarkets", "pepperstone"):
        for leg in ("combined", "es_q1x_v1", "nq_amdx_v8"):
            x = data["brokers"][bid]["psr_mintrl_7y"][leg]
            mt = "inf" if x["n_1"]["min_trl_years"] is None else f"{x['n_1']['min_trl_years']:.2f}y"
            lines.append(
                f"| {bid} | `{leg}` | {x['n_1']['sr_annual']:.3f} | {x['n_1']['psr_or_dsr']:.4f} "
                f"| {mt} | {x['n_eff']['psr_or_dsr']:.4f} | {x['n_v2_17']['psr_or_dsr']:.4f} "
                f"| {x['n_pooled_87']['psr_or_dsr']:.4f} |"
            )

    lines.extend(
        [
            "",
            "## 4. 7-Year Block/Fat-Tail Stress Prop MC (`10,000` paths, `0.50%/leg`)",
            "",
            "| Broker | Preset | Stress | `500d` Pass / Blow / fBlow (G4) | `1000d` Pass / Blow / fBlow (G4) |",
            "| :--- | :--- | :--- | :---: | :---: |",
        ]
    )
    for bid in ("icmarkets", "pepperstone"):
        for preset, scenarios in data["brokers"][bid]["stress_prop_mc_7y"].items():
            for sc_name, sc in scenarios.items():
                p5 = sc["h_500d"]
                p10 = sc["h_1000d"]
                lines.append(
                    f"| {bid} | `{preset}` | `{sc_name}` "
                    f"| {p5['combined_pass_rate']*100:.1f}% / {p5['blowup_rate']*100:.1f}% / {p5['funded_trailing_blowup_rate']*100:.1f}% ({'PASS' if p5['passes_g4'] else 'FAIL'}) "
                    f"| {p10['combined_pass_rate']*100:.1f}% / {p10['blowup_rate']*100:.1f}% / {p10['funded_trailing_blowup_rate']*100:.1f}% ({'PASS' if p10['passes_g4'] else 'FAIL'}) |"
                )

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    split_oos = assert_range_allowed(
        OOS_START, OOS_END, allow_oos=True, unlock_reason=UNLOCK_REASON
    )
    split_7y = assert_range_allowed(
        SEVEN_YR_START, SEVEN_YR_END, allow_oos=True, unlock_reason=UNLOCK_REASON
    )
    if split_oos != "OOS" or split_7y != "OOS":
        raise AssertionError(f"Expected OOS split classification, got {split_oos!r}, {split_7y!r}")

    v1_sha_before = _sha256(_V1_REG)
    v3_sha_before = _sha256(_V3_REG)
    v1_reg = ExperimentRegistry(_V1_REG)
    v2_reg = ExperimentRegistry(_V2_REG)
    v3_reg = ExperimentRegistry(_V3_REG)
    assert v1_reg.oos_run_count() == 0
    assert v3_reg.oos_run_count() == 0
    v2_sel_before = v2_reg.selection_trial_count()
    assert v2_sel_before == 17

    pooled_stats = v21.compute_pooled_v1_v2_sr_stats(_V1_REG, _V2_REG)
    emp_std_v2 = pooled_stats["empirical_sr_std_v2"]
    emp_std_pooled = pooled_stats["empirical_sr_std_pooled"]
    n_eff_comb = _load_n_eff_comb()
    script_hash = _script_sha256_prefix()

    stress_matrix = {
        "ftmo_strict": [("iid", 1.0, None), ("block10", 10.0, None), ("block20_t35", 20.0, 3.5)],
        "ftmo_swing": [("iid", 1.0, None), ("block10_t35", 10.0, 3.5)],
        "fundednext_2step": [("iid", 1.0, None), ("block10_t35", 10.0, 3.5)],
    }

    brokers_out: dict[str, Any] = {}
    tearsheet_cache: dict[str, dict[str, Any]] = {}
    tearsheet_files: dict[str, dict[str, str]] = {}

    for broker_id, broker_label, prefix, _title in v21.BROKER_SPECS:
        es_by, es_meta = v21._load_st_year_exports(
            _RUNS_DIR,
            f"st_v2_q1x_{{yr}}_sp500_{broker_id}_trades.json",
            id_prefix=f"ES_Q1X_{prefix}",
            expected_ticker="S&P 500",
            expected_provider=broker_id,
            grade="A+",
            years=SEVEN_YR_YEARS,
        )
        nq_by, nq_meta = v21._load_st_year_exports(
            _RUNS_DIR,
            f"st_i5_d1atr015_{{yr}}_{broker_id}_trades.json",
            id_prefix=f"NQ_AMDX_{prefix}",
            expected_ticker="Nasdaq 100",
            expected_provider=broker_id,
            grade="A+",
            years=SEVEN_YR_YEARS,
        )
        es_raw_oos = v21._concat_years(es_by, years=OOS_YEARS)
        nq_raw_oos = v21._concat_years(nq_by, years=OOS_YEARS)
        es_raw_7y = v21._concat_years(es_by, years=SEVEN_YR_YEARS)
        nq_raw_7y = v21._concat_years(nq_by, years=SEVEN_YR_YEARS)

        es_oos_hygiene = _count_intraday_and_early_close_issues(es_raw_oos)
        es_oos, es_oos_ov1, es_oos_ov2 = v21._summarize_standalone_leg(
            leg_key=v21.LEG_ES,
            symbol="SP500",
            raw_trades=es_raw_oos,
            by_year_raw={y: es_by[y] for y in OOS_YEARS},
            start_date=OOS_START,
            end_date=OOS_END,
            years=OOS_YEARS,
        )
        es_oos["intraday_hygiene"] = es_oos_hygiene

        nq_oos, nq_oos_ov1, nq_oos_ov2 = v21._summarize_standalone_leg(
            leg_key=v21.LEG_NQ,
            symbol="NAS100",
            raw_trades=nq_raw_oos,
            by_year_raw={y: nq_by[y] for y in OOS_YEARS},
            start_date=OOS_START,
            end_date=OOS_END,
            years=OOS_YEARS,
        )

        comb_oos, _, _, _, _ = v21._evaluate_combined_window(
            es_raw=es_raw_oos,
            nq_raw=nq_raw_oos,
            es_ov1=es_oos_ov1,
            nq_ov1=nq_oos_ov1,
            es_ov2=es_oos_ov2,
            nq_ov2=nq_oos_ov2,
            risk_pct=FROZEN_RISK_PCT,
            start_date=OOS_START,
            end_date=OOS_END,
            years=OOS_YEARS,
            pooled_stats=pooled_stats,
            run_prop_mc=False,
        )

        es_7y, es_7y_ov1, es_7y_ov2 = v21._summarize_standalone_leg(
            leg_key=v21.LEG_ES,
            symbol="SP500",
            raw_trades=es_raw_7y,
            by_year_raw=es_by,
            start_date=SEVEN_YR_START,
            end_date=SEVEN_YR_END,
            years=SEVEN_YR_YEARS,
        )
        es_7y["intraday_hygiene"] = _count_intraday_and_early_close_issues(es_raw_7y)
        es_7y["exports_oos"] = {y: es_meta[y] for y in OOS_YEARS}

        nq_7y, nq_7y_ov1, nq_7y_ov2 = v21._summarize_standalone_leg(
            leg_key=v21.LEG_NQ,
            symbol="NAS100",
            raw_trades=nq_raw_7y,
            by_year_raw=nq_by,
            start_date=SEVEN_YR_START,
            end_date=SEVEN_YR_END,
            years=SEVEN_YR_YEARS,
        )
        nq_7y["exports_oos"] = {y: nq_meta[y] for y in OOS_YEARS}

        comb_7y, t_trades_7y, t_m1_7y, t_regimes_7y, t_p500_7y = v21._evaluate_combined_window(
            es_raw=es_raw_7y,
            nq_raw=nq_raw_7y,
            es_ov1=es_7y_ov1,
            nq_ov1=nq_7y_ov1,
            es_ov2=es_7y_ov2,
            nq_ov2=nq_7y_ov2,
            risk_pct=FROZEN_RISK_PCT,
            start_date=SEVEN_YR_START,
            end_date=SEVEN_YR_END,
            years=SEVEN_YR_YEARS,
            pooled_stats=pooled_stats,
            run_prop_mc=True,
        )

        # PSR / MinTRL / DSR on full 7Y real ticks
        port_cfg = PortfolioConfig(
            starting_balance=STARTING_BALANCE,
            per_leg_risk_pct=FROZEN_RISK_PCT,
            max_open_risk_pct=1.50,
            portfolio_daily_breaker_pct=2.0,
            tie_break_order=(v21.LEG_ES, v21.LEG_NQ),
        )
        port_7y = PortfolioSimulator(port_cfg).merge(
            {v21.LEG_ES: es_7y_ov1, v21.LEG_NQ: nq_7y_ov1},
            start_date=SEVEN_YR_START,
            end_date=SEVEN_YR_END,
        )
        leg_series = {
            "combined": port_7y.daily_returns,
            "es_q1x_v1": build_daily_returns_from_trades(
                es_7y_ov1, STARTING_BALANCE, start_date=SEVEN_YR_START, end_date=SEVEN_YR_END
            ),
            "nq_amdx_v8": build_daily_returns_from_trades(
                nq_7y_ov1, STARTING_BALANCE, start_date=SEVEN_YR_START, end_date=SEVEN_YR_END
            ),
        }
        psr_7y = {}
        for leg_name, ser in leg_series.items():
            arr = ser.to_numpy(dtype=np.float64)
            psr_7y[leg_name] = {
                "n_1": min_track_record_length(arr, n_trials=1, confidence=0.95),
                "n_eff": min_track_record_length(
                    arr, n_trials=n_eff_comb, confidence=0.95, sr_trials_std=emp_std_v2
                ),
                "n_v2_17": min_track_record_length(
                    arr,
                    n_trials=int(pooled_stats["n_v2_selection"]),
                    confidence=0.95,
                    sr_trials_std=emp_std_v2,
                ),
                "n_pooled_87": min_track_record_length(
                    arr,
                    n_trials=int(pooled_stats["n_total_selection"]),
                    confidence=0.95,
                    sr_trials_std=emp_std_pooled,
                ),
            }

        # Stress Prop MC across presets on 7Y real ticks
        stress_out: dict[str, Any] = {}
        for preset_name, scenarios in stress_matrix.items():
            sim = PropSimulator(prop_config_preset(preset_name, n_simulations=10_000, seed=42))  # type: ignore[arg-type]
            sc_out: dict[str, Any] = {}
            for sc_name, blk, df in scenarios:
                s500 = sim.simulate_from_trades(
                    port_7y.trades,
                    risk_pcts=(FROZEN_RISK_PCT,),
                    cost_jitter_r=0.05,
                    max_challenge_days=500,
                    conservative_missing_mae=True,
                    aggregate_overlapping_mae=True,
                    block_length=blk,
                    fat_tail_df=df,
                )[0]
                s1000 = sim.simulate_from_trades(
                    port_7y.trades,
                    risk_pcts=(FROZEN_RISK_PCT,),
                    cost_jitter_r=0.05,
                    max_challenge_days=1000,
                    conservative_missing_mae=True,
                    aggregate_overlapping_mae=True,
                    block_length=blk,
                    fat_tail_df=df,
                )[0]
                sc_out[sc_name] = {
                    "block_length": blk,
                    "fat_tail_df": df,
                    "h_500d": v21._prop_summary_dict(s500),
                    "h_1000d": v21._prop_summary_dict(s1000),
                }
            stress_out[preset_name] = sc_out

        tearsheet_cache[broker_id] = {
            "broker_label": broker_label,
            "trades": t_trades_7y,
            "metrics": t_m1_7y,
            "regimes": t_regimes_7y,
            "prop_sweep": t_p500_7y,
            "prop_best": t_p500_7y[0],
        }

        brokers_out[broker_id] = {
            "broker_id": broker_id,
            "broker_label": broker_label,
            "es_q1x_oos": es_oos,
            "nq_amdx_v8_oos": nq_oos,
            "portfolio_oos_050": comb_oos,
            "per_leg_news_counts_oos": {
                v21.LEG_ES: int(es_oos["news_violations"]),
                v21.LEG_NQ: int(nq_oos["news_violations"]),
            },
            "es_q1x_7y": es_7y,
            "nq_amdx_v8_7y": nq_7y,
            "portfolio_7y_050": comb_7y,
            "per_leg_news_counts_7y": {
                v21.LEG_ES: int(es_7y["news_violations"]),
                v21.LEG_NQ: int(nq_7y["news_violations"]),
            },
            "psr_mintrl_7y": psr_7y,
            "stress_prop_mc_7y": stress_out,
        }

        _log_oos_diagnostic_if_missing(
            registry=v2_reg,
            tag=f"v2_1_oos_2025_2026_{broker_id}",
            broker_id=broker_id,
            oos_block=comb_oos,
            seven_yr_block=comb_7y,
            es_news=int(es_oos["news_violations"]),
            nq_news=int(nq_oos["news_violations"]),
            script_hash=script_hash,
        )

    ic = brokers_out["icmarkets"]
    pep = brokers_out["pepperstone"]

    g6_oos = v21.evaluate_g6_multi_broker_parity(
        ic_trades=int(ic["portfolio_oos_050"]["total_trades"]),
        ic_pf_1x=float(ic["portfolio_oos_050"]["pf_1x"]),
        pep_trades=int(pep["portfolio_oos_050"]["total_trades"]),
        pep_pf_1x=float(pep["portfolio_oos_050"]["pf_1x"]),
        min_pf_1x=1.15,
    )
    g6_7y = v21.evaluate_g6_multi_broker_parity(
        ic_trades=int(ic["portfolio_7y_050"]["total_trades"]),
        ic_pf_1x=float(ic["portfolio_7y_050"]["pf_1x"]),
        pep_trades=int(pep["portfolio_7y_050"]["total_trades"]),
        pep_pf_1x=float(pep["portfolio_7y_050"]["pf_1x"]),
        min_pf_1x=1.25,
    )

    for broker_id, broker_label, _, _ in v21.BROKER_SPECS:
        tc = tearsheet_cache[broker_id]
        bd = brokers_out[broker_id]
        comb_oos = bd["portfolio_oos_050"]
        comb_7y = bd["portfolio_7y_050"]
        ts_gates = evaluate_promotion_gates(
            "WF",
            tc["metrics"],
            tc["prop_best"],
            float(comb_7y["pf_2x"]),
            plateau_pass_rate=1.0,
            broker_parity=g6_7y,
            regimes=tc["regimes"],
            combined_is_wf_trades=len(tc["trades"]),
            is_strategytune=True,
        )
        ts_title = f"QT-Specialist v2.1 {broker_label} 7yr 2020-2026"
        h_path, m_path = generate_tearsheet(
            ts_title,
            _REPORTS_DIR,
            trades=tc["trades"],
            metrics=tc["metrics"],
            prop_summaries=tc["prop_sweep"],
            regimes=tc["regimes"],
            gates=ts_gates,
        )
        v21._inject_tearsheet_disclosure(
            h_path,
            m_path,
            notes=[
                "Single-shot authorized 2025-2026 Locked OOS appended to 2020-2024 on frozen ES QT-Q1X v1 + NQ NY-AMDX v8 (0.50%/leg, USD).",
                f"2025-2026 OOS Combined: {comb_oos['total_trades']}t, 1x PF={comb_oos['pf_1x']:.3f}, Net=${comb_oos['net_1x_usd']:+,.2f} USD.",
                f"ES news violations (2025-2026): {bd['es_q1x_oos']['news_violations']}; NQ v8 news overlaps (2025-2026): {bd['nq_amdx_v8_oos']['news_violations']} (Swing/news-permissive tier only).",
            ],
        )
        tearsheet_files[broker_id] = {"html": h_path.name, "md": m_path.name}
    scorecard = evaluate_oos_scorecard(
        ic_oos_pf_1x=float(ic["portfolio_oos_050"]["pf_1x"]),
        pep_oos_pf_1x=float(pep["portfolio_oos_050"]["pf_1x"]),
        broker_count_diff_pct=float(g6_oos["trade_diff_pct"]),
        ic_es_news=int(ic["per_leg_news_counts_oos"][v21.LEG_ES]),
        pep_es_news=int(pep["per_leg_news_counts_oos"][v21.LEG_ES]),
        ic_inact_30d=float(ic["portfolio_oos_050"]["inactivity"]["p_inactivity_breach"]),
        pep_inact_30d=float(pep["portfolio_oos_050"]["inactivity"]["p_inactivity_breach"]),
    )

    assert _sha256(_V1_REG) == v1_sha_before, "v1 registry modified!"
    assert _sha256(_V3_REG) == v3_sha_before, "v3 registry modified!"
    assert v1_reg.oos_run_count() == 0
    assert v3_reg.oos_run_count() == 0
    assert v2_reg.selection_trial_count() == v2_sel_before

    registries_after = {
        "v1": {"sha256": _sha256(_V1_REG), "selection_trials": v1_reg.selection_trial_count(), "oos_runs": v1_reg.oos_run_count()},
        "v2": {"sha256": _sha256(_V2_REG), "selection_trials": v2_reg.selection_trial_count(), "oos_runs": v2_reg.oos_run_count()},
        "v3": {"sha256": _sha256(_V3_REG), "selection_trials": v3_reg.selection_trial_count(), "oos_runs": v3_reg.oos_run_count()},
    }

    payload = v21._sanitize_json(
        {
            "audit_name": "qt_specialist_v2_1_oos_2025_2026_audit",
            "unlock_reason": UNLOCK_REASON,
            "oos_window": f"{OOS_START}..{OOS_END}",
            "seven_yr_window": f"{SEVEN_YR_START}..{SEVEN_YR_END}",
            "account_currency": "USD",
            "starting_balance_usd": STARTING_BALANCE,
            "frozen_risk_pct_per_leg": FROZEN_RISK_PCT,
            "script_hash": script_hash,
            "n_eff_comb_used": n_eff_comb,
            "registries_after": registries_after,
            "g6_oos_parity": g6_oos,
            "g6_7y_parity": g6_7y,
            "oos_scorecard": scorecard,
            "tearsheets": tearsheet_files,
            "brokers": brokers_out,
        }
    )

    json_path = _REPORTS_DIR / "qt_specialist_v2_1_oos_2025_2026_audit.json"
    md_path = _REPORTS_DIR / "qt_specialist_v2_1_oos_2025_2026_audit.md"
    json_path.write_text(json.dumps(payload, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    _write_markdown(md_path, payload)

    print(f"OOS Scorecard Verdict: {scorecard['verdict']} | checks={scorecard['checks']}")
    print(f"Saved: {json_path.name}, {md_path.name}")
    print(f"Tearsheets: {tearsheet_files}")


if __name__ == "__main__":
    main()
