"""QT-Specialist v2.1 validation runner (`--phase is-gate`).

Evaluates strictly `2020-01-01..2023-12-31` In-Sample (IS) evidence:
1. Authoritative 4-year IC Markets `S&P 500` real-tick audit of `QT-Q1X Strategy v1`
   (`script_id="j570j8lb6vgxvxn7lv8cosvw"`, `USD` account currency).
2. Gate 3 `±20%` IS parameter sensitivity plateaus on `ES QT-Q1X` (`bars_15m_sp500.parquet`
   sliced strictly `< 2024-01-01`): 27-cell box/SL grid + 3-point continuous RR check.
3. Combined real-tick IS portfolio (`ES QT-Q1X v1 + NQ NY-AMDX v8` IC Markets) with
   per-symbol cost overlays applied BEFORE merging (`include_spread=False` on 1x,
   `include_spread=True` on 2x), concurrent-MAE + leg-scaled cost jitter Prop MC
   (500d & 1000d, 10,000 paths), daily correlation, G7 concentration, 30d inactivity,
   per-leg ±5m news counts, and both `N_v2 = 17` and pooled `N = 87` empirical DSR.

Hard guardrails:
- NEVER runs or slices `2024` WF or `2025–2026` Locked OOS in `--phase is-gate`.
- NEVER writes or alters `reports/experiment_registry.jsonl` (archived v1).
- NEVER appends `selection` trials to `reports/experiment_registry_v2.jsonl`
  (`selection_trial_count()` stays strictly `17`, `oos_run_count() == 0`).
- Writes strictly RFC 8259 JSON (`allow_nan=False`).
"""

from __future__ import annotations

import argparse
from dataclasses import replace
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys
from typing import Any

import numpy as np
import pandas as pd

_SCRIPT_DIR = Path(__file__).resolve().parent
_PKG_ROOT = _SCRIPT_DIR.parent
_PROJECTS_ROOT = _PKG_ROOT.parent
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from quant_lab.config import (  # noqa: E402
    PortfolioConfig,
    PropConfig,
    QtQ1xConfig,
    cost_config_for_symbol,
)
from quant_lab.engine.cost_model import CostModel  # noqa: E402
from quant_lab.engine.data_loader import normalize_bars_df  # noqa: E402
from quant_lab.engine.macro_calendar import count_news_window_violations  # noqa: E402
from quant_lab.engine.portfolio import PortfolioSimulator  # noqa: E402
from quant_lab.engine.sessions import (  # noqa: E402
    US_EARLY_CLOSE_DATES,
    civil_from_days,
    date_to_utc_ms,
    get_us_eastern_offset,
    qt_day_date_str,
)
from quant_lab.engine.strategytune_importer import import_strategytune_trades  # noqa: E402
from quant_lab.strategies.base import TradeRecord  # noqa: E402
from quant_lab.strategies.qt_q1x import run_qt_q1x_backtest  # noqa: E402
from quant_lab.validation.data_splits import assert_range_allowed  # noqa: E402
from quant_lab.validation.metrics import (  # noqa: E402
    build_daily_returns_from_trades,
    compute_metrics,
    deflated_sharpe_ratio,
)
from quant_lab.validation.prop_simulator import (  # noqa: E402
    PropSimSummary,
    PropSimulator,
    compute_inactivity_stats,
)
from quant_lab.validation.regimes import compute_regime_attribution  # noqa: E402
from quant_lab.validation.registry import ExperimentRegistry  # noqa: E402
from quant_lab.validation.sensitivity import run_sensitivity_grid  # noqa: E402

IS_START = "2020-01-01"
IS_END = "2023-12-31"
IS_CUTOFF_EXCLUSIVE = "2024-01-01"
IS_YEARS: tuple[str, ...] = ("2020", "2021", "2022", "2023")
STARTING_BALANCE = 100_000.0
RISK_TIERS: tuple[float, ...] = (0.35, 0.50, 0.65)
EXPECTED_V2_SELECTION_TRIALS = 17

LEG_ES = "ES_Q1X:SP500"
LEG_NQ = "NQ_AMDX:NAS100"
_LEG_SYMBOL_MAP: dict[str, str] = {
    LEG_ES: "SP500",
    LEG_NQ: "NAS100",
}

ES_MIN_PF_1X = 1.25
ES_MIN_PF_2X = 1.10
ES_MIN_POS_YEARS = 3
ES_MIN_TRADES = 200
ES_MAX_NEWS_VIOLATIONS = 0

G3_MIN_PLATEAU_RATE = 0.75
G3_PF_PASS_THRESHOLD = 1.15
G7_MAX_YR_SHARE = 0.60
MAX_INACTIVITY_30D = 0.05

_DEFAULT_RUNS_DIR = _PROJECTS_ROOT / "02-strategytune-algo" / "runs"
_DEFAULT_DATA_DIR = _PKG_ROOT / "data" / "processed"
_DEFAULT_REPORTS_DIR = _PKG_ROOT / "reports"
_V1_REGISTRY_PATH = _DEFAULT_REPORTS_DIR / "experiment_registry.jsonl"
_DEFAULT_V2_REGISTRY_PATH = _DEFAULT_REPORTS_DIR / "experiment_registry_v2.jsonl"
_OUT_JSON_NAME = "qt_specialist_v2_1_is_gate.json"


def _sanitize_json(obj: Any) -> Any:
    """Recursively replace non-finite floats with None and unwrap NumPy scalars/Paths."""
    if isinstance(obj, np.generic):
        return _sanitize_json(obj.item())
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_json(v) for v in obj]
    if isinstance(obj, Path):
        return str(obj)
    return obj


def _fmt_pf(val: float | None) -> str:
    if val is None or not math.isfinite(val):
        return "inf"
    return f"{val:.3f}"


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _script_sha256_prefix() -> str:
    hasher = hashlib.sha256()
    for path in (
        _PKG_ROOT / "quant_lab" / "strategies" / "qt_q1x.py",
        _PKG_ROOT / "quant_lab" / "engine" / "portfolio.py",
        _PKG_ROOT / "quant_lab" / "validation" / "prop_simulator.py",
        Path(__file__).resolve(),
    ):
        if path.exists():
            hasher.update(path.name.encode("utf-8"))
            hasher.update(path.read_bytes())
    return hasher.hexdigest()[:16]


def assert_not_v1_registry(registry_path: Path) -> None:
    """Refuse to write or alter the archived v1 experiment registry."""
    if Path(registry_path).resolve() == _V1_REGISTRY_PATH.resolve():
        raise ValueError(
            f"Refusing to modify archived v1 registry: {registry_path}. "
            "Use experiment_registry_v2.jsonl for diagnostic logs."
        )


def _load_jsonl_readonly(path: Path) -> list[dict[str, Any]]:
    p = Path(path)
    if not p.exists():
        return []
    rows: list[dict[str, Any]] = []
    with p.open("r", encoding="utf-8") as fh:
        for line in fh:
            stripped = line.strip()
            if stripped:
                rows.append(json.loads(stripped))
    return rows


def _extract_finite_selection_sharpes(rows: list[dict[str, Any]]) -> list[float]:
    srs: list[float] = []
    for row in rows:
        if row.get("run_type") != "selection":
            continue
        val = (row.get("metrics") or {}).get("sharpe_annual")
        if not isinstance(val, bool) and isinstance(val, (int, float)) and math.isfinite(float(val)):
            srs.append(float(val))
    return srs


def _sr_std_from_annual_sharpes(srs: list[float]) -> float | None:
    if len(srs) < 2:
        return None
    std_ann = statistics.stdev(srs)
    if not math.isfinite(std_ann) or std_ann <= 0.0:
        return None
    return std_ann / math.sqrt(252.0)


def compute_pooled_v1_v2_sr_stats(v1_path: Path, v2_path: Path) -> dict[str, Any]:
    """Read v1 and v2 registries read-only and compute pooled selection DSR dispersion."""
    v1_rows = _load_jsonl_readonly(v1_path)
    v2_rows = _load_jsonl_readonly(v2_path)

    n_v1_sel = sum(1 for row in v1_rows if row.get("run_type") == "selection")
    n_v2_sel = sum(1 for row in v2_rows if row.get("run_type") == "selection")
    oos_v1 = sum(1 for row in v1_rows if row.get("split") == "OOS")
    oos_v2 = sum(1 for row in v2_rows if row.get("split") == "OOS")

    v1_srs = _extract_finite_selection_sharpes(v1_rows)
    v2_srs = _extract_finite_selection_sharpes(v2_rows)
    pooled_srs = v1_srs + v2_srs

    return {
        "n_v1_selection": n_v1_sel,
        "n_v2_selection": n_v2_sel,
        "n_total_selection": n_v1_sel + n_v2_sel,
        "n_v1_finite_sr": len(v1_srs),
        "n_v2_finite_sr": len(v2_srs),
        "n_pooled_finite_sr": len(pooled_srs),
        "empirical_sr_std_v2": _sr_std_from_annual_sharpes(v2_srs),
        "empirical_sr_std_pooled": _sr_std_from_annual_sharpes(pooled_srs),
        "oos_v1": oos_v1,
        "oos_v2": oos_v2,
        "oos_total": oos_v1 + oos_v2,
    }


def apply_per_symbol_overlay(
    leg_trades: dict[str, list[TradeRecord]],
    *,
    stress_multiplier: float,
) -> dict[str, list[TradeRecord]]:
    """Apply per-symbol cost overlay BEFORE portfolio merge without double-charging 1x spread."""
    include_spread = stress_multiplier > 1.0
    out: dict[str, list[TradeRecord]] = {}
    for leg_key, trades in leg_trades.items():
        symbol = _LEG_SYMBOL_MAP.get(leg_key)
        if symbol is None:
            raise ValueError(
                f"Unsupported leg key {leg_key!r}; expected one of {tuple(_LEG_SYMBOL_MAP)}"
            )
        cfg = cost_config_for_symbol(symbol, stress_multiplier=stress_multiplier)  # type: ignore[arg-type]
        out[leg_key] = CostModel(cfg).apply_cost_overlay_to_trades(
            trades, include_spread=include_spread
        )
    return out


def slice_bars_is(bars: pd.DataFrame) -> pd.DataFrame:
    """Normalize bars and slice strictly `< 2024-01-01 00:00 UTC` (retains 2019 warmup)."""
    cutoff_ms = date_to_utc_ms(IS_CUTOFF_EXCLUSIVE)
    norm = normalize_bars_df(bars)
    sliced = norm.loc[norm["ts_ms"] < cutoff_ms].reset_index(drop=True)
    if not sliced.empty and int(sliced["ts_ms"].max()) >= cutoff_ms:
        raise RuntimeError(f"IS bar slice leaked timestamp >= {IS_CUTOFF_EXCLUSIVE}")
    return sliced


def evaluate_es_is_standalone_gate(es_stats: dict[str, Any]) -> dict[str, Any]:
    """Evaluate standalone ES QT-Q1X v1 IC Markets 2020-2023 IS gate."""
    pf_1x = float(es_stats["pf_1x"])
    pf_2x = float(es_stats["pf_2x"])
    pos_years = int(es_stats["pos_years"])
    total_trades = int(es_stats["total_trades"])
    news_violations = int(es_stats["news_violations"])

    checks = {
        "pf_1x": pf_1x >= ES_MIN_PF_1X,
        "pf_2x": pf_2x >= ES_MIN_PF_2X,
        "pos_years": pos_years >= ES_MIN_POS_YEARS,
        "total_trades": total_trades >= ES_MIN_TRADES,
        "news_violations": news_violations == ES_MAX_NEWS_VIOLATIONS,
    }
    failed: list[str] = []
    if not checks["pf_1x"]:
        failed.append(f"ES pf_1x={pf_1x:.4f} < {ES_MIN_PF_1X:.2f}")
    if not checks["pf_2x"]:
        failed.append(f"ES pf_2x={pf_2x:.4f} < {ES_MIN_PF_2X:.2f}")
    if not checks["pos_years"]:
        failed.append(f"ES pos_years={pos_years} < {ES_MIN_POS_YEARS}")
    if not checks["total_trades"]:
        failed.append(f"ES total_trades={total_trades} < {ES_MIN_TRADES}")
    if not checks["news_violations"]:
        failed.append(f"ES news_violations={news_violations} != {ES_MAX_NEWS_VIOLATIONS}")

    return {"pass": len(failed) == 0, "checks": checks, "failed_reasons": failed}


def evaluate_is_portfolio_gate(
    *,
    es_standalone_pass: bool,
    g3_box_sl_pass: float,
    g3_rr_pass: float,
    g4_500d_pass: bool,
    g7_max_yr_share: float,
    inactivity_30d: float,
    es_news_violations: int,
) -> dict[str, Any]:
    """Combine all binding Task 3 IS gate conditions into a single WF go/no-go verdict."""
    checks = {
        "es_standalone_pass": bool(es_standalone_pass),
        "g3_box_sl_pass": float(g3_box_sl_pass) >= G3_MIN_PLATEAU_RATE,
        "g3_rr_pass": float(g3_rr_pass) >= G3_MIN_PLATEAU_RATE,
        "g4_500d_pass": bool(g4_500d_pass),
        "g7_max_yr_share": float(g7_max_yr_share) <= G7_MAX_YR_SHARE,
        "inactivity_30d": float(inactivity_30d) <= MAX_INACTIVITY_30D,
        "es_news_violations": int(es_news_violations) == ES_MAX_NEWS_VIOLATIONS,
    }
    failed: list[str] = []
    if not checks["es_standalone_pass"]:
        failed.append("es_standalone_pass is False")
    if not checks["g3_box_sl_pass"]:
        failed.append(f"g3_box_sl_pass={float(g3_box_sl_pass):.4f} < {G3_MIN_PLATEAU_RATE:.2f}")
    if not checks["g3_rr_pass"]:
        failed.append(f"g3_rr_pass={float(g3_rr_pass):.4f} < {G3_MIN_PLATEAU_RATE:.2f}")
    if not checks["g4_500d_pass"]:
        failed.append("g4_500d_pass is False at frozen risk tier")
    if not checks["g7_max_yr_share"]:
        failed.append(f"g7_max_yr_share={float(g7_max_yr_share):.4f} > {G7_MAX_YR_SHARE:.2f}")
    if not checks["inactivity_30d"]:
        failed.append(f"inactivity_30d={float(inactivity_30d):.4f} > {MAX_INACTIVITY_30D:.2f}")
    if not checks["es_news_violations"]:
        failed.append(f"es_news_violations={int(es_news_violations)} != {ES_MAX_NEWS_VIOLATIONS}")

    return {
        "checks": checks,
        "failed_reasons": failed,
        "all_is_gates_pass": len(failed) == 0,
    }


def _ny_clock(ts_ms: int) -> tuple[int, str, int, int]:
    ts_sec = ts_ms // 1000
    offset = get_us_eastern_offset(ts_sec)
    ny_sec = ts_sec + offset * 3600
    y, m, d = civil_from_days(ny_sec // 86400)
    sec_in_day = ny_sec % 86400
    qt_day_id = (ny_sec + 21600) // 86400
    return qt_day_id, f"{y:04d}-{m:02d}-{d:02d}", sec_in_day // 60, sec_in_day % 60


def _assert_intraday_and_early_close(trades: list[TradeRecord], label: str) -> tuple[int, int]:
    overnight = 0
    late_exits = 0
    for t in trades:
        en_day, _, _, _ = _ny_clock(t.entry_ts_ms)
        ex_day, ex_date, ex_min, ex_sec = _ny_clock(t.exit_ts_ms)
        if en_day != ex_day:
            overnight += 1
        max_exit_min = 785 if ex_date in US_EARLY_CLOSE_DATES else 965
        if ex_min > max_exit_min or (
            ex_min == max_exit_min and (ex_sec > 0 or t.exit_ts_ms % 1000 > 0)
        ):
            late_exits += 1
    if overnight or late_exits:
        raise RuntimeError(
            f"{label}: intraday/early-close violation(s): overnight={overnight}, late_exits={late_exits}"
        )
    return overnight, late_exits


def _load_st_year_exports(
    runs_dir: Path,
    pattern: str,
    *,
    id_prefix: str,
    expected_ticker: str | None = None,
    grade: str | None = None,
) -> tuple[dict[str, list[TradeRecord]], dict[str, dict[str, Any]]]:
    by_year: dict[str, list[TradeRecord]] = {}
    meta: dict[str, dict[str, Any]] = {}
    for yr in IS_YEARS:
        path = runs_dir / pattern.format(yr=yr)
        if not path.exists():
            raise FileNotFoundError(f"Missing StrategyTune trade export: {path}")
        payload = json.loads(path.read_text(encoding="utf-8"))
        if payload.get("hasMore") is True:
            raise RuntimeError(f"Truncated StrategyTune export (hasMore=true): {path}")
        currency = payload.get("currency")
        if currency != "USD":
            raise RuntimeError(f"Unexpected account currency {currency!r} in {path}; expected 'USD'")
        if expected_ticker is not None and payload.get("ticker") != expected_ticker:
            raise RuntimeError(
                f"Unexpected ticker {payload.get('ticker')!r} in {path}; expected {expected_ticker!r}"
            )
        raw_trades = import_strategytune_trades(path, starting_balance=STARTING_BALANCE)
        remapped = [
            replace(
                t,
                trade_id=f"{id_prefix}_{yr}_{t.trade_id}",
                grade=grade if grade is not None else t.grade,  # type: ignore[arg-type]
            )
            for t in raw_trades
        ]
        by_year[yr] = remapped
        meta[yr] = {
            "file": path.name,
            "record_id": payload.get("recordId"),
            "name": payload.get("name"),
            "ticker": payload.get("ticker"),
            "data_provider": payload.get("dataProvider"),
            "currency": currency,
            "has_more": bool(payload.get("hasMore", False)),
            "trades": len(remapped),
        }
    return by_year, meta


def _concat_years(by_year: dict[str, list[TradeRecord]]) -> list[TradeRecord]:
    out: list[TradeRecord] = []
    for yr in IS_YEARS:
        out.extend(by_year[yr])
    out.sort(key=lambda t: (t.entry_ts_ms, t.exit_ts_ms, t.trade_id))
    return out


def _summarize_standalone_leg(
    *,
    leg_key: str,
    symbol: str,
    raw_trades: list[TradeRecord],
    by_year_raw: dict[str, list[TradeRecord]],
    start_date: str,
    end_date: str,
) -> tuple[dict[str, Any], list[TradeRecord], list[TradeRecord]]:
    ov1 = apply_per_symbol_overlay({leg_key: raw_trades}, stress_multiplier=1.0)[leg_key]
    ov2 = apply_per_symbol_overlay({leg_key: raw_trades}, stress_multiplier=2.0)[leg_key]

    dr_raw = build_daily_returns_from_trades(raw_trades, STARTING_BALANCE, start_date=start_date, end_date=end_date)
    dr_1x = build_daily_returns_from_trades(ov1, STARTING_BALANCE, start_date=start_date, end_date=end_date)
    dr_2x = build_daily_returns_from_trades(ov2, STARTING_BALANCE, start_date=start_date, end_date=end_date)

    m_raw = compute_metrics(raw_trades, dr_raw, starting_balance=STARTING_BALANCE)
    m_1x = compute_metrics(ov1, dr_1x, starting_balance=STARTING_BALANCE)
    m_2x = compute_metrics(ov2, dr_2x, starting_balance=STARTING_BALANCE)

    yearly: dict[str, dict[str, Any]] = {}
    pos_years_raw = 0
    pos_years_1x = 0
    pos_years_2x = 0
    for yr in IS_YEARS:
        yr_start = f"{yr}-01-01"
        yr_end = f"{yr}-12-31"
        yr_raw = by_year_raw[yr]
        yr_1x = apply_per_symbol_overlay({leg_key: yr_raw}, stress_multiplier=1.0)[leg_key]
        yr_2x = apply_per_symbol_overlay({leg_key: yr_raw}, stress_multiplier=2.0)[leg_key]

        my_r = compute_metrics(
            yr_raw,
            build_daily_returns_from_trades(yr_raw, STARTING_BALANCE, start_date=yr_start, end_date=yr_end),
            starting_balance=STARTING_BALANCE,
        )
        my_1 = compute_metrics(
            yr_1x,
            build_daily_returns_from_trades(yr_1x, STARTING_BALANCE, start_date=yr_start, end_date=yr_end),
            starting_balance=STARTING_BALANCE,
        )
        my_2 = compute_metrics(
            yr_2x,
            build_daily_returns_from_trades(yr_2x, STARTING_BALANCE, start_date=yr_start, end_date=yr_end),
            starting_balance=STARTING_BALANCE,
        )
        if float(my_r["net_pnl_usd"]) > 0.0:
            pos_years_raw += 1
        if float(my_1["net_pnl_usd"]) > 0.0:
            pos_years_1x += 1
        if float(my_2["net_pnl_usd"]) > 0.0:
            pos_years_2x += 1

        yr_news = count_news_window_violations(yr_raw, window_min=5)
        yearly[yr] = {
            "trades": int(my_r["total_trades"]),
            "wins_raw": int(my_r["wins"]),
            "losses_raw": int(my_r["losses"]),
            "wr_raw": float(my_r["win_rate"]),
            "wr_1x": float(my_1["win_rate"]),
            "pf_raw": float(my_r["profit_factor"]),
            "pf_1x": float(my_1["profit_factor"]),
            "pf_2x": float(my_2["profit_factor"]),
            "net_raw_usd": float(my_r["net_pnl_usd"]),
            "net_1x_usd": float(my_1["net_pnl_usd"]),
            "net_2x_usd": float(my_2["net_pnl_usd"]),
            "total_r_raw": float(my_r["total_r"]),
            "total_r_1x": float(my_1["total_r"]),
            "max_dd_raw_pct": float(my_r["max_dd_pct"]),
            "max_dd_1x_pct": float(my_1["max_dd_pct"]),
            "news_violations": len(yr_news),
        }

    regimes = compute_regime_attribution(ov1, bars=None)
    inact = compute_inactivity_stats(ov1, horizon_days=126)
    news_viol = count_news_window_violations(raw_trades, window_min=5)

    summary: dict[str, Any] = {
        "leg_key": leg_key,
        "symbol": symbol,
        "account_currency": "USD",
        "total_trades": int(m_1x["total_trades"]),
        "win_rate_raw": float(m_raw["win_rate"]),
        "win_rate_1x": float(m_1x["win_rate"]),
        "pf_raw": float(m_raw["profit_factor"]),
        "pf_1x": float(m_1x["profit_factor"]),
        "pf_2x": float(m_2x["profit_factor"]),
        "expectancy_r_1x": float(m_1x["expectancy_r"]),
        "total_r_raw": float(m_raw["total_r"]),
        "total_r_1x": float(m_1x["total_r"]),
        "total_r_2x": float(m_2x["total_r"]),
        "net_raw_usd": float(m_raw["net_pnl_usd"]),
        "net_1x_usd": float(m_1x["net_pnl_usd"]),
        "net_2x_usd": float(m_2x["net_pnl_usd"]),
        "sharpe_raw": float(m_raw["sharpe_annual"]),
        "sharpe_1x": float(m_1x["sharpe_annual"]),
        "sharpe_2x": float(m_2x["sharpe_annual"]),
        "max_dd_raw_pct": float(m_raw["max_dd_pct"]),
        "max_dd_1x_pct": float(m_1x["max_dd_pct"]),
        "max_dd_2x_pct": float(m_2x["max_dd_pct"]),
        "avg_sl_pts": float(m_1x["avg_sl_pts"]),
        "pos_years_raw": pos_years_raw,
        "pos_years": pos_years_1x,
        "pos_years_2x": pos_years_2x,
        "max_year_r_share": float(regimes["max_year_r_share"]),
        "passes_g7": bool(regimes["passes_g7"]),
        "inactivity": inact,
        "news_violations": len(news_viol),
        "news_violation_details": [
            {"trade_id": v["trade_id"], "release_type": v["release_type"], "ny_date": v["ny_date"]}
            for v in news_viol
        ],
        "yearly": yearly,
    }
    return summary, ov1, ov2


def _prop_summary_dict(s: PropSimSummary) -> dict[str, Any]:
    return {
        "risk_pct": float(s.risk_pct),
        "p1_pass_rate": float(s.p1_pass_rate),
        "p2_pass_rate": float(s.p2_pass_rate),
        "combined_pass_rate": float(s.combined_pass_rate),
        "blowup_rate": float(s.blowup_rate),
        "pass_rate_60d": float(s.pass_rate_60d),
        "median_days_to_pass": float(s.median_days_to_pass) if math.isfinite(s.median_days_to_pass) else None,
        "funded_trailing_blowup_rate": float(s.funded_trailing_blowup_rate),
        "funded_median_return_pct": float(s.funded_median_return_pct),
        "passes_g4": bool(s.passes_g4),
    }


def _count_overlapping_clusters(trades: list[TradeRecord]) -> dict[str, int]:
    """Count intraday concurrent overlapping clusters (>1 simultaneous open legs)."""
    by_day: dict[int, list[TradeRecord]] = {}
    for t in trades:
        by_day.setdefault(int(t.qt_day_id), []).append(t)

    multi_leg_clusters = 0
    max_cluster_size = 0
    trades_in_clusters = 0
    for day_trades in by_day.values():
        ordered = sorted(day_trades, key=lambda t: (t.entry_ts_ms, t.exit_ts_ms, t.trade_id))
        cur_end = -1
        cur_size = 0
        for t in ordered:
            if cur_size == 0:
                cur_end = t.exit_ts_ms
                cur_size = 1
            elif t.entry_ts_ms < cur_end:
                cur_end = max(cur_end, t.exit_ts_ms)
                cur_size += 1
            else:
                if cur_size > 1:
                    multi_leg_clusters += 1
                    trades_in_clusters += cur_size
                max_cluster_size = max(max_cluster_size, cur_size)
                cur_end = t.exit_ts_ms
                cur_size = 1
        if cur_size > 1:
            multi_leg_clusters += 1
            trades_in_clusters += cur_size
        max_cluster_size = max(max_cluster_size, cur_size)

    return {
        "multi_leg_clusters": multi_leg_clusters,
        "trades_in_multi_leg_clusters": trades_in_clusters,
        "max_cluster_size": max_cluster_size,
    }


def _choose_frozen_risk_tier(tiers: dict[str, dict[str, Any]]) -> float:
    passing_keys = [k for k, v in tiers.items() if v["prop_500d"]["passes_g4"]]
    if "0.50" in passing_keys:
        return 0.50
    pool_keys = passing_keys if passing_keys else list(tiers.keys())

    def sort_key(k: str) -> tuple[float, float, float, float]:
        p = tiers[k]["prop_500d"]
        med = p["median_days_to_pass"]
        return (
            -float(p["combined_pass_rate"]),
            float(p["blowup_rate"]),
            float(med) if med is not None else 1e9,
            float(k),
        )

    best_key = sorted(pool_keys, key=sort_key)[0]
    return float(best_key)


def _registry_has_tag(registry: ExperimentRegistry, tag: str) -> bool:
    return any(row.get("tag") == tag for row in registry.load_all())


def _log_diagnostic_if_missing(
    registry: ExperimentRegistry,
    *,
    tag: str,
    params: dict[str, Any],
    metrics: dict[str, Any],
    script_hash: str,
) -> bool:
    if _registry_has_tag(registry, tag):
        return False
    registry.log_run(
        run_type="diagnostic",
        split="IS",
        params=params,
        metrics=metrics,
        tag=tag,
        script_hash=script_hash,
    )
    return True


def run_is_gate(
    *,
    runs_dir: Path = _DEFAULT_RUNS_DIR,
    data_dir: Path = _DEFAULT_DATA_DIR,
    reports_dir: Path = _DEFAULT_REPORTS_DIR,
    v1_registry_path: Path = _V1_REGISTRY_PATH,
    v2_registry_path: Path = _DEFAULT_V2_REGISTRY_PATH,
    start_date: str = IS_START,
    end_date: str = IS_END,
) -> dict[str, Any]:
    """Execute Task 3 authoritative 2020-2023 IC Markets IS audit, G3 plateaus & portfolio gate."""
    assert_not_v1_registry(v2_registry_path)
    if end_date > IS_END:
        raise ValueError(
            f"Task 3 IS gate strictly forbids dates past {IS_END}; got end_date={end_date!r}"
        )
    split = assert_range_allowed(start_date, end_date)
    if split != "IS":
        raise ValueError(f"Expected split 'IS', got {split!r}")

    v1_registry_path = Path(v1_registry_path)
    v2_registry_path = Path(v2_registry_path)
    reports_dir = Path(reports_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)

    v1_hash_before = _sha256_file(v1_registry_path) if v1_registry_path.exists() else None
    pooled_stats = compute_pooled_v1_v2_sr_stats(v1_registry_path, v2_registry_path)

    if pooled_stats["oos_total"] != 0:
        raise AssertionError(f"Locked OOS seal broken: oos_total={pooled_stats['oos_total']}")

    # 1. Load 2020-2023 IC Markets real-tick exports (USD)
    es_by_yr, es_meta = _load_st_year_exports(
        Path(runs_dir),
        "st_v2_q1x_{yr}_sp500_icmarkets_trades.json",
        id_prefix="ES_Q1X_IC",
        expected_ticker="S&P 500",
        grade="A+",
    )
    nq_by_yr, nq_meta = _load_st_year_exports(
        Path(runs_dir),
        "st_i5_d1atr015_{yr}_icmarkets_trades.json",
        id_prefix="NQ_AMDX_IC",
        expected_ticker="Nasdaq 100",
        grade="A+",
    )
    es_raw_all = _concat_years(es_by_yr)
    nq_raw_all = _concat_years(nq_by_yr)

    es_overnight, es_late = _assert_intraday_and_early_close(es_raw_all, "ES_Q1X_IC")

    es_summary, es_ov1, es_ov2 = _summarize_standalone_leg(
        leg_key=LEG_ES,
        symbol="SP500",
        raw_trades=es_raw_all,
        by_year_raw=es_by_yr,
        start_date=start_date,
        end_date=end_date,
    )
    es_summary["overnight_holds"] = es_overnight
    es_summary["late_exits"] = es_late
    es_summary["exports"] = es_meta
    es_gate = evaluate_es_is_standalone_gate(es_summary)
    es_summary["standalone_gate"] = es_gate

    nq_summary, nq_ov1, nq_ov2 = _summarize_standalone_leg(
        leg_key=LEG_NQ,
        symbol="NAS100",
        raw_trades=nq_raw_all,
        by_year_raw=nq_by_yr,
        start_date=start_date,
        end_date=end_date,
    )
    nq_summary["exports"] = nq_meta

    # 2. Load SP500 M15 parquet sliced strictly < 2024-01-01 for G3 plateaus + PY parity check
    sp500_parquet = Path(data_dir) / "bars_15m_sp500.parquet"
    if not sp500_parquet.exists():
        raise FileNotFoundError(f"Missing SP500 parquet: {sp500_parquet}")
    bars_sp500_is = slice_bars_is(pd.read_parquet(sp500_parquet))
    if bars_sp500_is.empty:
        raise RuntimeError("SP500 IS bar slice is empty")
    es_cost_1x = cost_config_for_symbol("SP500", stress_multiplier=1.0)
    es_base_cfg = QtQ1xConfig(
        box_bars=2,
        min_box_atr=0.06,
        max_box_atr=0.35,
        tdo_filter="with_tdo",
        sl_anchor="box_opposite",
        sl_buffer_atr=0.005,
        min_sl_atr=0.03,
        max_sl_atr=0.30,
        exit_mode="rr_2_0",
        management_mode="set_and_forget",
        base_risk_pct=0.50,
        max_trades_per_day=1,
        entry_end_min_ny=720,
        eod_flat_min_ny=945,
        early_close_eod=True,
        macro_blackout_mode="window_flat",
    )

    py_es_res = run_qt_q1x_backtest(bars_sp500_is, es_base_cfg, es_cost_1x, starting_balance=STARTING_BALANCE)
    py_es_is = [t for t in py_es_res.trades if start_date <= qt_day_date_str(t.qt_day_id) <= end_date]
    py_es_by_yr = {yr: sum(1 for t in py_es_is if qt_day_date_str(t.qt_day_id).startswith(yr)) for yr in IS_YEARS}
    py_es_dr = build_daily_returns_from_trades(py_es_is, STARTING_BALANCE, start_date=start_date, end_date=end_date)
    py_es_m = compute_metrics(py_es_is, py_es_dr, starting_balance=STARTING_BALANCE)
    py_es_summary = {
        "total_trades": int(py_es_m["total_trades"]),
        "by_year_trades": py_es_by_yr,
        "pf_1x": float(py_es_m["profit_factor"]),
        "net_1x_usd": float(py_es_m["net_pnl_usd"]),
        "total_r_1x": float(py_es_m["total_r"]),
        "note": "Python reference includes 2020-12-31 (+3.316R); StrategyTune free-plan 2020 run covers 365 days ending 2020-12-30.",
    }

    def _q1x_sim(cfg: QtQ1xConfig, bars_upto: pd.DataFrame | None) -> list[TradeRecord]:
        assert bars_upto is not None
        return run_qt_q1x_backtest(
            bars_upto, cfg, es_cost_1x, starting_balance=STARTING_BALANCE
        ).trades

    g3_box_sl = run_sensitivity_grid(
        bars_sp500_is,
        es_base_cfg,
        es_cost_1x,
        start=start_date,
        end=end_date,
        param_axes={
            "min_box_atr": [0.048, 0.060, 0.072],
            "max_box_atr": [0.28, 0.35, 0.42],
            "max_sl_atr": [0.24, 0.30, 0.36],
        },
        starting_balance=STARTING_BALANCE,
        registry=None,
        simulator_fn=_q1x_sim,
        pf_pass_threshold=G3_PF_PASS_THRESHOLD,
    )
    g3_rr = run_sensitivity_grid(
        bars_sp500_is,
        es_base_cfg,
        es_cost_1x,
        start=start_date,
        end=end_date,
        param_axes={"target_rr_override": [1.6, 2.0, 2.4]},
        starting_balance=STARTING_BALANCE,
        registry=None,
        simulator_fn=_q1x_sim,
        pf_pass_threshold=G3_PF_PASS_THRESHOLD,
    )

    g3_payload = {
        "pf_pass_threshold": G3_PF_PASS_THRESHOLD,
        "min_plateau_rate": G3_MIN_PLATEAU_RATE,
        "box_sl_27": {
            "total_cells": int(g3_box_sl["total_cells"]),
            "passing_cells": int(g3_box_sl["passing_cells"]),
            "plateau_pass_rate": float(g3_box_sl["plateau_pass_rate"]),
            "passes_g3": bool(g3_box_sl["passes_g3"]),
            "min_pf": float(g3_box_sl["grid_df"]["profit_factor"].min()),
            "median_pf": float(g3_box_sl["grid_df"]["profit_factor"].median()),
            "max_pf": float(g3_box_sl["grid_df"]["profit_factor"].max()),
            "cells": g3_box_sl["grid_df"].to_dict(orient="records"),
        },
        "rr_3pt": {
            "total_cells": int(g3_rr["total_cells"]),
            "passing_cells": int(g3_rr["passing_cells"]),
            "plateau_pass_rate": float(g3_rr["plateau_pass_rate"]),
            "passes_g3": bool(g3_rr["passes_g3"]),
            "cells": g3_rr["grid_df"].to_dict(orient="records"),
        },
    }

    # 3. Combined real-tick IS portfolio merge (per-symbol overlays already applied!)
    prop_sim = PropSimulator(PropConfig())
    n_v2 = int(pooled_stats["n_v2_selection"])
    emp_std_v2 = pooled_stats["empirical_sr_std_v2"]
    n_pooled = int(pooled_stats["n_total_selection"])
    emp_std_pooled = pooled_stats["empirical_sr_std_pooled"]

    portfolio_tiers: dict[str, dict[str, Any]] = {}
    for risk_pct in RISK_TIERS:
        tier_key = f"{risk_pct:.2f}"
        port_cfg = PortfolioConfig(
            starting_balance=STARTING_BALANCE,
            per_leg_risk_pct=risk_pct,
            max_open_risk_pct=1.50,
            portfolio_daily_breaker_pct=2.0,
            tie_break_order=(LEG_ES, LEG_NQ),
        )
        port_sim = PortfolioSimulator(port_cfg)
        p1 = port_sim.merge({LEG_ES: es_ov1, LEG_NQ: nq_ov1}, start_date=start_date, end_date=end_date)
        p2 = port_sim.merge({LEG_ES: es_ov2, LEG_NQ: nq_ov2}, start_date=start_date, end_date=end_date)

        m1 = compute_metrics(p1.trades, p1.daily_returns, starting_balance=STARTING_BALANCE)
        m2 = compute_metrics(p2.trades, p2.daily_returns, starting_balance=STARTING_BALANCE)
        dr1_arr = p1.daily_returns.to_numpy(dtype=np.float64)

        regimes = compute_regime_attribution(p1.trades, bars=None)
        inact = compute_inactivity_stats(p1.trades, horizon_days=126)
        clusters = _count_overlapping_clusters(p1.trades)

        p500 = prop_sim.simulate_from_trades(
            p1.trades,
            risk_pcts=(risk_pct,),
            cost_jitter_r=0.05,
            max_challenge_days=500,
            conservative_missing_mae=True,
            aggregate_overlapping_mae=True,
        )[0]
        p1000 = prop_sim.simulate_from_trades(
            p1.trades,
            risk_pcts=(risk_pct,),
            cost_jitter_r=0.05,
            max_challenge_days=1000,
            conservative_missing_mae=True,
            aggregate_overlapping_mae=True,
        )[0]

        es_admitted_news = len(count_news_window_violations(p1.per_leg_trades[LEG_ES], window_min=5))
        nq_admitted_news = len(count_news_window_violations(p1.per_leg_trades[LEG_NQ], window_min=5))

        yearly_comb: dict[str, dict[str, Any]] = {}
        pos_yrs_comb = 0
        for yr in IS_YEARS:
            yt = [t for t in p1.trades if qt_day_date_str(t.qt_day_id).startswith(yr)]
            pnl_y = float(sum(t.pnl_usd for t in yt))
            if pnl_y > 0.0:
                pos_yrs_comb += 1
            yst = regimes["year"].get(int(yr), {})
            yearly_comb[yr] = {
                "trades": len(yt),
                "total_r": float(yst.get("total_r", 0.0)),
                "net_1x_usd": pnl_y,
                "profit_factor": float(yst.get("profit_factor", 0.0)),
            }

        portfolio_tiers[tier_key] = {
            "risk_pct": risk_pct,
            "max_open_risk_pct": 1.50,
            "portfolio_daily_breaker_pct": 2.0,
            "total_trades": int(m1["total_trades"]),
            "dropped_trades": len(p1.dropped_trades),
            "dropped_reasons": {
                "MAX_OPEN_RISK": sum(1 for d in p1.dropped_trades if d.reason == "MAX_OPEN_RISK"),
                "DAILY_BREAKER": sum(1 for d in p1.dropped_trades if d.reason == "DAILY_BREAKER"),
            },
            "win_rate_1x": float(m1["win_rate"]),
            "pf_1x": float(m1["profit_factor"]),
            "pf_2x": float(m2["profit_factor"]),
            "expectancy_r_1x": float(m1["expectancy_r"]),
            "total_r_1x": float(m1["total_r"]),
            "total_r_2x": float(m2["total_r"]),
            "net_1x_usd": float(m1["net_pnl_usd"]),
            "net_2x_usd": float(m2["net_pnl_usd"]),
            "sharpe_1x": float(m1["sharpe_annual"]),
            "sortino_1x": float(m1["sortino_annual"]),
            "max_dd_1x_pct": float(m1["max_dd_pct"]),
            "max_dd_2x_pct": float(m2["max_dd_pct"]),
            "daily_corr_es_nq": float(p1.correlation_matrix[LEG_ES][LEG_NQ]),
            "pos_years": pos_yrs_comb,
            "max_year_r_share": float(regimes["max_year_r_share"]),
            "passes_g7": bool(regimes["passes_g7"]),
            "yearly": yearly_comb,
            "inactivity": inact,
            "clusters": clusters,
            "per_leg_summary": p1.per_leg_summary,
            "news_violations_admitted": {
                LEG_ES: es_admitted_news,
                LEG_NQ: nq_admitted_news,
            },
            "dsr": {
                "n_v2": n_v2,
                "dsr_v2_null": float(deflated_sharpe_ratio(dr1_arr, max(1, n_v2), sr_trials_std=None)),
                "dsr_v2_emp": float(deflated_sharpe_ratio(dr1_arr, max(1, n_v2), sr_trials_std=emp_std_v2)),
                "n_pooled": n_pooled,
                "dsr_pooled_null": float(deflated_sharpe_ratio(dr1_arr, max(1, n_pooled), sr_trials_std=None)),
                "dsr_pooled_emp": float(deflated_sharpe_ratio(dr1_arr, max(1, n_pooled), sr_trials_std=emp_std_pooled)),
            },
            "prop_500d": _prop_summary_dict(p500),
            "prop_1000d": _prop_summary_dict(p1000),
        }

    frozen_risk_pct = _choose_frozen_risk_tier(portfolio_tiers)
    frozen = portfolio_tiers[f"{frozen_risk_pct:.2f}"]

    gate = evaluate_is_portfolio_gate(
        es_standalone_pass=bool(es_gate["pass"]),
        g3_box_sl_pass=float(g3_payload["box_sl_27"]["plateau_pass_rate"]),
        g3_rr_pass=float(g3_payload["rr_3pt"]["plateau_pass_rate"]),
        g4_500d_pass=bool(frozen["prop_500d"]["passes_g4"]),
        g7_max_yr_share=float(frozen["max_year_r_share"]),
        inactivity_30d=float(frozen["inactivity"]["p_inactivity_breach"]),
        es_news_violations=int(es_summary["news_violations"]),
    )

    # 4. Log concise idempotent diagnostic entries into v2 registry ONLY
    registry_v2 = ExperimentRegistry(v2_registry_path)
    script_hash = _script_sha256_prefix()

    logged_tags: list[str] = []
    if _log_diagnostic_if_missing(
        registry_v2,
        tag="v2_1_is_es_q1x_icmarkets_2020_2023",
        params={
            "script_id": "j570j8lb6vgxvxn7lv8cosvw",
            "script_version": 1,
            "ticker": "S&P 500",
            "data_provider": "icmarkets",
            "account_currency": "USD",
            "start": start_date,
            "end": end_date,
            "base_risk_pct": 0.50,
            "tdo_filter": "with_tdo",
        },
        metrics={
            "total_trades": es_summary["total_trades"],
            "pf_raw": es_summary["pf_raw"],
            "pf_1x": es_summary["pf_1x"],
            "pf_2x": es_summary["pf_2x"],
            "net_raw_usd": es_summary["net_raw_usd"],
            "net_1x_usd": es_summary["net_1x_usd"],
            "net_2x_usd": es_summary["net_2x_usd"],
            "sharpe_1x": es_summary["sharpe_1x"],
            "pos_years": es_summary["pos_years"],
            "news_violations": es_summary["news_violations"],
            "standalone_pass": es_gate["pass"],
            "account_currency": "USD",
        },
        script_hash=script_hash,
    ):
        logged_tags.append("v2_1_is_es_q1x_icmarkets_2020_2023")

    if _log_diagnostic_if_missing(
        registry_v2,
        tag="v2_1_is_g3_es_q1x_plateaus",
        params={
            "symbol": "SP500",
            "data_source": "bars_15m_sp500.parquet",
            "cutoff_exclusive": IS_CUTOFF_EXCLUSIVE,
            "pf_pass_threshold": G3_PF_PASS_THRESHOLD,
            "box_sl_axes": {
                "min_box_atr": [0.048, 0.060, 0.072],
                "max_box_atr": [0.28, 0.35, 0.42],
                "max_sl_atr": [0.24, 0.30, 0.36],
            },
            "rr_axis": [1.6, 2.0, 2.4],
        },
        metrics={
            "box_sl_total_cells": g3_payload["box_sl_27"]["total_cells"],
            "box_sl_passing_cells": g3_payload["box_sl_27"]["passing_cells"],
            "box_sl_plateau_rate": g3_payload["box_sl_27"]["plateau_pass_rate"],
            "box_sl_passes_g3": g3_payload["box_sl_27"]["passes_g3"],
            "rr_total_cells": g3_payload["rr_3pt"]["total_cells"],
            "rr_passing_cells": g3_payload["rr_3pt"]["passing_cells"],
            "rr_plateau_rate": g3_payload["rr_3pt"]["plateau_pass_rate"],
            "rr_passes_g3": g3_payload["rr_3pt"]["passes_g3"],
        },
        script_hash=script_hash,
    ):
        logged_tags.append("v2_1_is_g3_es_q1x_plateaus")

    if _log_diagnostic_if_missing(
        registry_v2,
        tag="v2_1_is_portfolio_es_q1x_nq_v8_icmarkets",
        params={
            "legs": [LEG_ES, LEG_NQ],
            "data_provider": "icmarkets",
            "account_currency": "USD",
            "start": start_date,
            "end": end_date,
            "frozen_risk_pct": frozen_risk_pct,
            "max_open_risk_pct": 1.50,
            "portfolio_daily_breaker_pct": 2.0,
            "prop_concurrent_mae_agg": True,
            "prop_cost_jitter_r": 0.05,
        },
        metrics={
            "total_trades": frozen["total_trades"],
            "dropped_trades": frozen["dropped_trades"],
            "pf_1x": frozen["pf_1x"],
            "pf_2x": frozen["pf_2x"],
            "net_1x_usd": frozen["net_1x_usd"],
            "sharpe_1x": frozen["sharpe_1x"],
            "max_dd_1x_pct": frozen["max_dd_1x_pct"],
            "daily_corr_es_nq": frozen["daily_corr_es_nq"],
            "max_year_r_share": frozen["max_year_r_share"],
            "inactivity_30d": frozen["inactivity"]["p_inactivity_breach"],
            "prop_500d_pass": frozen["prop_500d"]["combined_pass_rate"],
            "prop_500d_blowup": frozen["prop_500d"]["blowup_rate"],
            "prop_500d_funded_blowup": frozen["prop_500d"]["funded_trailing_blowup_rate"],
            "prop_500d_g4": frozen["prop_500d"]["passes_g4"],
            "es_news_violations": es_summary["news_violations"],
            "nq_v8_news_violations": nq_summary["news_violations"],
            "dsr_v2_emp": frozen["dsr"]["dsr_v2_emp"],
            "dsr_pooled_emp": frozen["dsr"]["dsr_pooled_emp"],
            "all_is_gates_pass": gate["all_is_gates_pass"],
            "account_currency": "USD",
        },
        script_hash=script_hash,
    ):
        logged_tags.append("v2_1_is_portfolio_es_q1x_nq_v8_icmarkets")

    # 5. Post-run integrity checks
    v2_sel_after = registry_v2.selection_trial_count()
    v2_oos_after = registry_v2.oos_run_count()
    if v2_registry_path.resolve() == _DEFAULT_V2_REGISTRY_PATH.resolve():
        if v2_sel_after != EXPECTED_V2_SELECTION_TRIALS:
            raise AssertionError(
                f"v2 selection trial count mutated: {v2_sel_after} != {EXPECTED_V2_SELECTION_TRIALS}"
            )
    if v2_oos_after != 0:
        raise AssertionError(f"v2 Locked OOS seal broken: oos_run_count={v2_oos_after}")

    v1_hash_after = _sha256_file(v1_registry_path) if v1_registry_path.exists() else None
    if v1_hash_after != v1_hash_before:
        raise AssertionError("Archived v1 experiment_registry.jsonl was modified!")

    payload: dict[str, Any] = {
        "phase": "is-gate",
        "split": "IS",
        "account_currency": "USD",
        "data_provider": "icmarkets",
        "start_date": start_date,
        "end_date": end_date,
        "cutoff_exclusive": IS_CUTOFF_EXCLUSIVE,
        "script_id_es": "j570j8lb6vgxvxn7lv8cosvw",
        "script_version_es": 1,
        "script_hash": script_hash,
        "sp500_is_bars": {
            "rows": int(len(bars_sp500_is)),
            "min_utc": pd.Timestamp(int(bars_sp500_is["ts_ms"].min()), unit="ms", tz="UTC").isoformat(),
            "max_utc": pd.Timestamp(int(bars_sp500_is["ts_ms"].max()), unit="ms", tz="UTC").isoformat(),
        },
        "notes": [
            "All monetary metrics are denominated in USD on a $100,000 starting balance.",
            "StrategyTune free-plan cap (365 days/run) ends leap-year 2020 on 2020-12-30 (omits 2020-12-31, where Python QT-Q1X took a +3.316R Long trade) and ends 2023 on 2023-12-30 (2023-12-31 is a Sunday).",
            "Per-leg +-5m CPI/NFP/FOMC news counts: ES QT-Q1X v1 = 0 (news-safe); NQ NY-AMDX v8 = disclosed count for news-permissive/Swing prop accounts only.",
            "2024 WF, 2025-2026 Locked OOS, and Pepperstone were NOT run in Task 3.",
        ],
        "trial_budget": {
            **pooled_stats,
            "v2_selection_after": v2_sel_after,
            "v2_oos_after": v2_oos_after,
            "v1_registry_sha256_unchanged": v1_hash_after == v1_hash_before,
            "diagnostic_tags_logged_now": logged_tags,
        },
        "per_leg_news_counts": {
            LEG_ES: es_summary["news_violations"],
            LEG_NQ: nq_summary["news_violations"],
            "prop_note": "ES QT-Q1X v1 is news-safe (0 violations); NQ NY-AMDX v8 carries disclosed +-5m macro overlaps (news-permissive/Swing accounts only).",
        },
        "es_q1x_icmarkets_is": es_summary,
        "es_q1x_python_is_reference": py_es_summary,
        "nq_amdx_v8_icmarkets_is": nq_summary,
        "g3_plateaus": g3_payload,
        "portfolio_risk_tiers": portfolio_tiers,
        "frozen_risk_pct": frozen_risk_pct,
        "is_gate": gate,
    }

    out_path = reports_dir / _OUT_JSON_NAME
    out_path.write_text(
        json.dumps(_sanitize_json(payload), indent=2, allow_nan=False),
        encoding="utf-8",
    )
    _print_is_summary(payload, out_path)
    return payload


def _print_is_summary(payload: dict[str, Any], out_path: Path) -> None:
    es = payload["es_q1x_icmarkets_is"]
    nq = payload["nq_amdx_v8_icmarkets_is"]
    g3 = payload["g3_plateaus"]
    tb = payload["trial_budget"]
    gate = payload["is_gate"]
    frozen_key = f"{payload['frozen_risk_pct']:.2f}"

    print("\n================ QT-SPECIALIST v2.1 IS GATE (2020-2023, IC MARKETS, USD) ================")
    print(
        f"ES QT-Q1X v1 (n={es['total_trades']}, overnight={es['overnight_holds']}, late={es['late_exits']}, news={es['news_violations']}): "
        f"PF raw={_fmt_pf(es['pf_raw'])} 1x={_fmt_pf(es['pf_1x'])} 2x={_fmt_pf(es['pf_2x'])} | "
        f"Net raw=${es['net_raw_usd']:+.2f} 1x=${es['net_1x_usd']:+.2f} 2x=${es['net_2x_usd']:+.2f} USD | "
        f"SR1x={es['sharpe_1x']:.3f} DD1x={es['max_dd_1x_pct']:.2f}% PosY(1x)={es['pos_years']}/4 | "
        f"Standalone={'PASS' if es['standalone_gate']['pass'] else 'FAIL'}"
    )
    for yr in IS_YEARS:
        y = es["yearly"][yr]
        py_n = payload["es_q1x_python_is_reference"]["by_year_trades"][yr]
        print(
            f"  ES {yr}: ST={y['trades']:3d} (PY={py_n:3d}) | PF raw={_fmt_pf(y['pf_raw'])} 1x={_fmt_pf(y['pf_1x'])} 2x={_fmt_pf(y['pf_2x'])} | "
            f"Net raw=${y['net_raw_usd']:+9.2f} 1x=${y['net_1x_usd']:+9.2f} 2x=${y['net_2x_usd']:+9.2f} USD | news={y['news_violations']}"
        )

    print(
        f"\nNQ NY-AMDX v8 (n={nq['total_trades']}, news={nq['news_violations']} disclosed for Swing/news-permissive): "
        f"PF raw={_fmt_pf(nq['pf_raw'])} 1x={_fmt_pf(nq['pf_1x'])} 2x={_fmt_pf(nq['pf_2x'])} | "
        f"Net 1x=${nq['net_1x_usd']:+.2f} USD | SR1x={nq['sharpe_1x']:.3f} PosY(1x)={nq['pos_years']}/4"
    )
    print(
        f"\nG3 Plateaus (SP500 IS < 2024-01-01, PF >= {G3_PF_PASS_THRESHOLD:.2f}):\n"
        f"  box/SL 27-cell: {g3['box_sl_27']['passing_cells']}/{g3['box_sl_27']['total_cells']} "
        f"({g3['box_sl_27']['plateau_pass_rate']*100:.1f}%) PASS={g3['box_sl_27']['passes_g3']} "
        f"[min={_fmt_pf(g3['box_sl_27']['min_pf'])}, med={_fmt_pf(g3['box_sl_27']['median_pf'])}, max={_fmt_pf(g3['box_sl_27']['max_pf'])}]\n"
        f"  RR 3-pt       : {g3['rr_3pt']['passing_cells']}/{g3['rr_3pt']['total_cells']} "
        f"({g3['rr_3pt']['plateau_pass_rate']*100:.1f}%) PASS={g3['rr_3pt']['passes_g3']} "
        f"{[(c['target_rr_override'], round(c['profit_factor'], 3), c['passed']) for c in g3['rr_3pt']['cells']]}"
    )

    print("\nCombined Real-Tick IS Portfolio (ES QT-Q1X v1 + NQ NY-AMDX v8, per-symbol 1x/2x overlay):")
    for rk in ("0.35", "0.50", "0.65"):
        t = payload["portfolio_risk_tiers"][rk]
        p5 = t["prop_500d"]
        p10 = t["prop_1000d"]
        mark = " <-- FROZEN" if rk == frozen_key else ""
        print(
            f"  {rk}%/leg{mark} | n={t['total_trades']} (drop={t['dropped_trades']}, clusters={t['clusters']['multi_leg_clusters']}) | "
            f"PF 1x={_fmt_pf(t['pf_1x'])} 2x={_fmt_pf(t['pf_2x'])} Net1x=${t['net_1x_usd']:+.2f} USD "
            f"SR1x={t['sharpe_1x']:.3f} DD1x={t['max_dd_1x_pct']:.2f}% Corr={t['daily_corr_es_nq']:+.3f} "
            f"MaxYr={t['max_year_r_share']*100:.1f}% Inact30d={t['inactivity']['p_inactivity_breach']*100:.2f}%"
        )
        print(
            f"    500d MC : pass={p5['combined_pass_rate']*100:5.1f}% blow={p5['blowup_rate']*100:4.1f}% "
            f"fBlow={p5['funded_trailing_blowup_rate']*100:4.1f}% med={p5['median_days_to_pass']} G4={'PASS' if p5['passes_g4'] else 'FAIL'}"
        )
        print(
            f"    1000d MC: pass={p10['combined_pass_rate']*100:5.1f}% blow={p10['blowup_rate']*100:4.1f}% "
            f"fBlow={p10['funded_trailing_blowup_rate']*100:4.1f}% med={p10['median_days_to_pass']} G4={'PASS' if p10['passes_g4'] else 'FAIL'}"
        )
        print(
            f"    DSR     : N_v2={t['dsr']['n_v2']} (null={t['dsr']['dsr_v2_null']:.4f}, emp={t['dsr']['dsr_v2_emp']:.4f}) | "
            f"Pooled N={t['dsr']['n_pooled']} (null={t['dsr']['dsr_pooled_null']:.4f}, emp={t['dsr']['dsr_pooled_emp']:.4f})"
        )

    print(
        f"\nRegistries: N_v1={tb['n_v1_selection']} (SHA unchanged={tb['v1_registry_sha256_unchanged']}), "
        f"N_v2={tb['v2_selection_after']} (OOS={tb['v2_oos_after']}), "
        f"Pooled N={tb['n_total_selection']} (emp_std_v2={tb['empirical_sr_std_v2']:.5f}, "
        f"emp_std_pooled={tb['empirical_sr_std_pooled']:.5f})"
    )
    print(f"Per-leg +-5m news violations: ES={es['news_violations']}, NQ_v8={nq['news_violations']}")
    print(f"\nIS GATE VERDICT: {'PASS' if gate['all_is_gates_pass'] else 'FAIL'}")
    if gate["failed_reasons"]:
        print("  Failed reasons:", "; ".join(gate["failed_reasons"]))
    print(f"Saved: {out_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="QT-Specialist v2.1 Validation Runner")
    parser.add_argument("--phase", choices=["is-gate"], required=True)
    args = parser.parse_args()
    if args.phase == "is-gate":
        run_is_gate()


if __name__ == "__main__":
    main()
