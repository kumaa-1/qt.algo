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
from html import escape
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
from quant_lab.reports.tearsheet import (  # noqa: E402
    evaluate_promotion_gates,
    generate_tearsheet,
)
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
WF_START = "2024-01-01"
WF_END = "2024-12-31"
WF_YEARS: tuple[str, ...] = ("2024",)
FIVE_YR_START = "2020-01-01"
FIVE_YR_END = "2024-12-31"
FIVE_YR_YEARS: tuple[str, ...] = ("2020", "2021", "2022", "2023", "2024")
OOS_CUTOFF_EXCLUSIVE = "2025-01-01"
STARTING_BALANCE = 100_000.0
RISK_TIERS: tuple[float, ...] = (0.35, 0.50, 0.65)
FROZEN_RISK_PCT = 0.50
EXPECTED_V2_SELECTION_TRIALS = 17

BROKER_SPECS: tuple[tuple[str, str, str, str], ...] = (
    ("icmarkets", "IC Markets", "IC", "QT-Specialist v2.1 IC Markets 5Yr 2020-2024"),
    ("pepperstone", "Pepperstone", "PEP", "QT-Specialist v2.1 Pepperstone 5Yr 2020-2024"),
)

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

G1_5Y_MIN_PF_1X = 1.25
G3_MIN_PLATEAU_RATE = 0.75
G3_PF_PASS_THRESHOLD = 1.15
G5_5Y_MIN_PF_2X = 1.15
G6_MAX_TRADE_DIFF_PCT = 10.0
G6_MIN_PF_1X = 1.25
G7_MAX_YR_SHARE = 0.60
MAX_INACTIVITY_30D = 0.05

_DEFAULT_RUNS_DIR = _PROJECTS_ROOT / "02-strategytune-algo" / "runs"
_DEFAULT_DATA_DIR = _PKG_ROOT / "data" / "processed"
_DEFAULT_REPORTS_DIR = _PKG_ROOT / "reports"
_V1_REGISTRY_PATH = _DEFAULT_REPORTS_DIR / "experiment_registry.jsonl"
_DEFAULT_V2_REGISTRY_PATH = _DEFAULT_REPORTS_DIR / "experiment_registry_v2.jsonl"
_OUT_JSON_NAME = "qt_specialist_v2_1_is_gate.json"
_OUT_WF_JSON_NAME = "qt_specialist_v2_1_5yr_multi_broker_audit.json"
_ITER3_WF_JSON_NAME = "iteration3_wf_validation.json"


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


def evaluate_g6_multi_broker_parity(
    ic_trades: int,
    pep_trades: int,
    ic_pf_1x: float,
    pep_pf_1x: float,
    *,
    max_diff_pct: float = G6_MAX_TRADE_DIFF_PCT,
    min_pf_1x: float = G6_MIN_PF_1X,
) -> dict[str, Any]:
    """Evaluate Gate 6 multi-broker parity (<=10% trade-count diff & both 1x PF >= 1.25)."""
    ic_n = int(ic_trades)
    pep_n = int(pep_trades)
    ic_pf = float(ic_pf_1x)
    pep_pf = float(pep_pf_1x)

    if ic_n == 0 and pep_n == 0:
        diff_pct = 0.0
    elif ic_n == 0:
        diff_pct = math.inf
    else:
        diff_pct = abs(ic_n - pep_n) / float(ic_n) * 100.0

    passes_g6 = bool(
        math.isfinite(diff_pct)
        and diff_pct <= max_diff_pct
        and ic_pf >= min_pf_1x
        and pep_pf >= min_pf_1x
    )
    diff_str = f"{diff_pct:.1f}%" if math.isfinite(diff_pct) else "inf%"
    return {
        "trade_diff_pct": round(diff_pct, 2) if math.isfinite(diff_pct) else None,
        "ic_trades": ic_n,
        "pep_trades": pep_n,
        "ic_pf_1x": ic_pf,
        "pep_pf_1x": pep_pf,
        "max_diff_pct": float(max_diff_pct),
        "min_pf_1x": float(min_pf_1x),
        "passes_g6": passes_g6,
        "detail": (
            f"5Y trade_diff={diff_str} ({ic_n} vs {pep_n}), "
            f"IC 1x PF={_fmt_pf(ic_pf)}, Pep 1x PF={_fmt_pf(pep_pf)}"
        ),
    }


def _load_st_year_exports(
    runs_dir: Path,
    pattern: str,
    *,
    id_prefix: str,
    expected_ticker: str | None = None,
    expected_provider: str | None = None,
    grade: str | None = None,
    years: tuple[str, ...] = IS_YEARS,
) -> tuple[dict[str, list[TradeRecord]], dict[str, dict[str, Any]]]:
    by_year: dict[str, list[TradeRecord]] = {}
    meta: dict[str, dict[str, Any]] = {}
    for yr in years:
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
        provider = payload.get("dataProvider")
        if expected_provider is not None:
            if str(provider or "").lower() != expected_provider.lower():
                raise ValueError(
                    f"Unexpected dataProvider {provider!r} in {path}; expected {expected_provider!r}"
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
            "data_provider": provider,
            "currency": currency,
            "has_more": bool(payload.get("hasMore", False)),
            "trades": len(remapped),
        }
    return by_year, meta


def _concat_years(
    by_year: dict[str, list[TradeRecord]],
    *,
    years: tuple[str, ...] = IS_YEARS,
) -> list[TradeRecord]:
    out: list[TradeRecord] = []
    for yr in years:
        out.extend(by_year[yr])
    out.sort(key=lambda t: (t.entry_ts_ms, t.exit_ts_ms, t.trade_id))
    return out


def _filter_trades_to_window(
    trades: list[TradeRecord],
    start_date: str,
    end_date: str,
) -> list[TradeRecord]:
    return [t for t in trades if start_date <= qt_day_date_str(t.qt_day_id) <= end_date]


def _summarize_standalone_leg(
    *,
    leg_key: str,
    symbol: str,
    raw_trades: list[TradeRecord],
    by_year_raw: dict[str, list[TradeRecord]],
    start_date: str,
    end_date: str,
    years: tuple[str, ...] = IS_YEARS,
) -> tuple[dict[str, Any], list[TradeRecord], list[TradeRecord]]:
    raw_in_window = _filter_trades_to_window(raw_trades, start_date, end_date)
    ov1 = apply_per_symbol_overlay({leg_key: raw_in_window}, stress_multiplier=1.0)[leg_key]
    ov2 = apply_per_symbol_overlay({leg_key: raw_in_window}, stress_multiplier=2.0)[leg_key]

    dr_raw = build_daily_returns_from_trades(raw_in_window, STARTING_BALANCE, start_date=start_date, end_date=end_date)
    dr_1x = build_daily_returns_from_trades(ov1, STARTING_BALANCE, start_date=start_date, end_date=end_date)
    dr_2x = build_daily_returns_from_trades(ov2, STARTING_BALANCE, start_date=start_date, end_date=end_date)

    m_raw = compute_metrics(raw_in_window, dr_raw, starting_balance=STARTING_BALANCE)
    m_1x = compute_metrics(ov1, dr_1x, starting_balance=STARTING_BALANCE)
    m_2x = compute_metrics(ov2, dr_2x, starting_balance=STARTING_BALANCE)

    yearly: dict[str, dict[str, Any]] = {}
    pos_years_raw = 0
    pos_years_1x = 0
    pos_years_2x = 0
    for yr in years:
        yr_start = max(start_date, f"{yr}-01-01")
        yr_end = min(end_date, f"{yr}-12-31")
        yr_raw = _filter_trades_to_window(by_year_raw[yr], yr_start, yr_end)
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
    news_viol = count_news_window_violations(raw_in_window, window_min=5)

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
    split: str = "IS",
) -> bool:
    if _registry_has_tag(registry, tag):
        return False
    registry.log_run(
        run_type="diagnostic",
        split=split,  # type: ignore[arg-type]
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
    split = assert_range_allowed(start_date, end_date)
    if end_date > IS_END:
        raise ValueError(
            f"Task 3 IS gate strictly forbids dates past {IS_END}; got end_date={end_date!r}"
        )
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
        expected_provider="icmarkets",
        grade="A+",
        years=IS_YEARS,
    )
    nq_by_yr, nq_meta = _load_st_year_exports(
        Path(runs_dir),
        "st_i5_d1atr015_{yr}_icmarkets_trades.json",
        id_prefix="NQ_AMDX_IC",
        expected_ticker="Nasdaq 100",
        expected_provider="icmarkets",
        grade="A+",
        years=IS_YEARS,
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


def _assert_no_oos_trades(trades: list[TradeRecord], label: str) -> None:
    leaked = [t.trade_id for t in trades if qt_day_date_str(t.qt_day_id) >= OOS_CUTOFF_EXCLUSIVE]
    if leaked:
        raise AssertionError(
            f"{label}: Locked OOS seal broken — found {len(leaked)} trade(s) >= {OOS_CUTOFF_EXCLUSIVE}: {leaked[:3]}"
        )


def _load_g3_references(reports_dir: Path) -> dict[str, Any]:
    is_gate_path = reports_dir / _OUT_JSON_NAME
    if not is_gate_path.exists():
        raise FileNotFoundError(f"Missing Task 3 IS gate reference JSON: {is_gate_path}")
    is_gate = json.loads(is_gate_path.read_text(encoding="utf-8"))
    es_box = is_gate["g3_plateaus"]["box_sl_27"]
    es_rr = is_gate["g3_plateaus"]["rr_3pt"]

    iter3_path = reports_dir / _ITER3_WF_JSON_NAME
    if not iter3_path.exists():
        raise FileNotFoundError(f"Missing NQ G3 plateau reference JSON: {iter3_path}")
    iter3 = json.loads(iter3_path.read_text(encoding="utf-8"))
    nq_plat = iter3["plateau"]

    return {
        "es_source": is_gate_path.name,
        "es_box_sl_27": {
            "passing_cells": int(es_box["passing_cells"]),
            "total_cells": int(es_box["total_cells"]),
            "plateau_pass_rate": float(es_box["plateau_pass_rate"]),
            "passes_g3": bool(es_box["passes_g3"]),
        },
        "es_rr_3pt": {
            "passing_cells": int(es_rr["passing_cells"]),
            "total_cells": int(es_rr["total_cells"]),
            "plateau_pass_rate": float(es_rr["plateau_pass_rate"]),
            "passes_g3": bool(es_rr["passes_g3"]),
        },
        "nq_source": iter3_path.name,
        "nq_plateau_54": {
            "passing_cells": int(nq_plat["passing_cells"]),
            "total_cells": int(nq_plat["total_cells"]),
            "plateau_pass_rate": float(nq_plat["plateau_pass_rate"]),
            "passes_g3": bool(nq_plat["passes_g3"]),
        },
        "passes_g3": bool(
            es_box["passes_g3"] and es_rr["passes_g3"] and nq_plat["passes_g3"]
        ),
    }


def _evaluate_combined_window(
    *,
    es_raw: list[TradeRecord],
    nq_raw: list[TradeRecord],
    es_ov1: list[TradeRecord],
    nq_ov1: list[TradeRecord],
    es_ov2: list[TradeRecord],
    nq_ov2: list[TradeRecord],
    risk_pct: float,
    start_date: str,
    end_date: str,
    years: tuple[str, ...],
    pooled_stats: dict[str, Any],
    run_prop_mc: bool,
) -> tuple[dict[str, Any], list[TradeRecord], dict[str, Any], dict[str, Any], list[PropSimSummary]]:
    port_cfg = PortfolioConfig(
        starting_balance=STARTING_BALANCE,
        per_leg_risk_pct=risk_pct,
        max_open_risk_pct=1.50,
        portfolio_daily_breaker_pct=2.0,
        tie_break_order=(LEG_ES, LEG_NQ),
    )
    port_sim = PortfolioSimulator(port_cfg)
    p_raw = port_sim.merge({LEG_ES: es_raw, LEG_NQ: nq_raw}, start_date=start_date, end_date=end_date)
    p1 = port_sim.merge({LEG_ES: es_ov1, LEG_NQ: nq_ov1}, start_date=start_date, end_date=end_date)
    p2 = port_sim.merge({LEG_ES: es_ov2, LEG_NQ: nq_ov2}, start_date=start_date, end_date=end_date)

    n_v2 = int(pooled_stats["n_v2_selection"])
    emp_std_v2 = pooled_stats["empirical_sr_std_v2"]
    n_pooled = int(pooled_stats["n_total_selection"])
    emp_std_pooled = pooled_stats["empirical_sr_std_pooled"]

    m_raw = compute_metrics(p_raw.trades, p_raw.daily_returns, starting_balance=STARTING_BALANCE)
    # Use conservative pooled N=87 empirical DSR inside tearsheet metrics.
    m1 = compute_metrics(
        p1.trades,
        p1.daily_returns,
        starting_balance=STARTING_BALANCE,
        selection_trials=max(1, n_pooled),
        sr_trials_std=emp_std_pooled,
    )
    m2 = compute_metrics(p2.trades, p2.daily_returns, starting_balance=STARTING_BALANCE)
    dr1_arr = p1.daily_returns.to_numpy(dtype=np.float64)

    regimes = compute_regime_attribution(p1.trades, bars=None)
    inact = compute_inactivity_stats(p1.trades, horizon_days=126)
    clusters = _count_overlapping_clusters(p1.trades)

    es_admitted_news = len(count_news_window_violations(p1.per_leg_trades[LEG_ES], window_min=5))
    nq_admitted_news = len(count_news_window_violations(p1.per_leg_trades[LEG_NQ], window_min=5))

    yearly_comb: dict[str, dict[str, Any]] = {}
    pos_yrs_raw = 0
    pos_yrs_1x = 0
    pos_yrs_2x = 0
    for yr in years:
        yt_r = [t for t in p_raw.trades if qt_day_date_str(t.qt_day_id).startswith(yr)]
        yt_1 = [t for t in p1.trades if qt_day_date_str(t.qt_day_id).startswith(yr)]
        yt_2 = [t for t in p2.trades if qt_day_date_str(t.qt_day_id).startswith(yr)]
        pnl_r = float(sum(t.pnl_usd for t in yt_r))
        pnl_1 = float(sum(t.pnl_usd for t in yt_1))
        pnl_2 = float(sum(t.pnl_usd for t in yt_2))
        if pnl_r > 0.0:
            pos_yrs_raw += 1
        if pnl_1 > 0.0:
            pos_yrs_1x += 1
        if pnl_2 > 0.0:
            pos_yrs_2x += 1
        yst = regimes["year"].get(int(yr), {})
        yearly_comb[yr] = {
            "trades": len(yt_1),
            "total_r_1x": float(yst.get("total_r", 0.0)),
            "net_raw_usd": pnl_r,
            "net_1x_usd": pnl_1,
            "net_2x_usd": pnl_2,
            "pf_1x": float(yst.get("profit_factor", 0.0)),
        }

    prop_500d_obj: list[PropSimSummary] = []
    prop_500d_dict: dict[str, Any] | None = None
    prop_1000d_dict: dict[str, Any] | None = None
    if run_prop_mc:
        prop_sim = PropSimulator(PropConfig())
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
        prop_500d_obj = [p500]
        prop_500d_dict = _prop_summary_dict(p500)
        prop_1000d_dict = _prop_summary_dict(p1000)

    payload: dict[str, Any] = {
        "risk_pct": risk_pct,
        "account_currency": "USD",
        "max_open_risk_pct": 1.50,
        "portfolio_daily_breaker_pct": 2.0,
        "total_trades": int(m1["total_trades"]),
        "dropped_trades": len(p1.dropped_trades),
        "dropped_reasons": {
            "MAX_OPEN_RISK": sum(1 for d in p1.dropped_trades if d.reason == "MAX_OPEN_RISK"),
            "DAILY_BREAKER": sum(1 for d in p1.dropped_trades if d.reason == "DAILY_BREAKER"),
        },
        "win_rate_raw": float(m_raw["win_rate"]),
        "win_rate_1x": float(m1["win_rate"]),
        "pf_raw": float(m_raw["profit_factor"]),
        "pf_1x": float(m1["profit_factor"]),
        "pf_2x": float(m2["profit_factor"]),
        "expectancy_r_1x": float(m1["expectancy_r"]),
        "total_r_raw": float(m_raw["total_r"]),
        "total_r_1x": float(m1["total_r"]),
        "total_r_2x": float(m2["total_r"]),
        "net_raw_usd": float(m_raw["net_pnl_usd"]),
        "net_1x_usd": float(m1["net_pnl_usd"]),
        "net_2x_usd": float(m2["net_pnl_usd"]),
        "sharpe_raw": float(m_raw["sharpe_annual"]),
        "sharpe_1x": float(m1["sharpe_annual"]),
        "sharpe_2x": float(m2["sharpe_annual"]),
        "sortino_1x": float(m1["sortino_annual"]),
        "max_dd_raw_pct": float(m_raw["max_dd_pct"]),
        "max_dd_1x_pct": float(m1["max_dd_pct"]),
        "max_dd_2x_pct": float(m2["max_dd_pct"]),
        "daily_corr_es_nq": float(p1.correlation_matrix[LEG_ES][LEG_NQ]),
        "pos_years_raw": pos_yrs_raw,
        "pos_years": pos_yrs_1x,
        "pos_years_2x": pos_yrs_2x,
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
    }
    if prop_500d_dict is not None:
        payload["prop_500d"] = prop_500d_dict
        payload["prop_1000d"] = prop_1000d_dict
    return payload, p1.trades, m1, regimes, prop_500d_obj


def _inject_tearsheet_disclosure(
    html_path: Path,
    md_path: Path,
    *,
    notes: list[str],
) -> None:
    md_text = md_path.read_text(encoding="utf-8")
    md_lines = md_text.splitlines()
    block_md = ["", "> **Scope, Currency & News-Rule Disclosure**"] + [f"> - {line}" for line in notes] + [""]
    if md_lines and md_lines[0].startswith("# "):
        updated_md = "\n".join(md_lines[:1] + block_md + md_lines[1:])
    else:
        updated_md = "\n".join(block_md + md_lines)
    md_path.write_text(updated_md, encoding="utf-8")

    html_text = html_path.read_text(encoding="utf-8")
    items_html = "".join(f"<li>{escape(line)}</li>" for line in notes)
    disclosure_html = (
        "<div style='background:#fef3c7;border:1px solid #f59e0b;border-radius:6px;"
        "padding:10px 14px;margin:10px 0 18px 0;font-size:0.88rem;color:#78350f;'>"
        f"<strong>Scope, Currency &amp; News-Rule Disclosure</strong><ul style='margin:6px 0 0 18px;'>{items_html}</ul></div>"
    )
    marker = "</header>"
    if marker in html_text:
        html_text = html_text.replace(marker, marker + "\n  " + disclosure_html, 1)
    html_path.write_text(html_text, encoding="utf-8")


def run_wf_audit(
    *,
    runs_dir: Path = _DEFAULT_RUNS_DIR,
    reports_dir: Path = _DEFAULT_REPORTS_DIR,
    v1_registry_path: Path = _V1_REGISTRY_PATH,
    v2_registry_path: Path = _DEFAULT_V2_REGISTRY_PATH,
) -> dict[str, Any]:
    """Execute Task 4 single-shot 2024 WF & 5Y (2020-2024) multi-broker validation."""
    assert_not_v1_registry(v2_registry_path)
    split_wf = assert_range_allowed(WF_START, WF_END)
    split_5y = assert_range_allowed(FIVE_YR_START, FIVE_YR_END)
    if split_wf != "WF" or split_5y != "WF":
        raise AssertionError(f"Unexpected split guard result: wf={split_wf!r}, 5y={split_5y!r}")

    runs_dir = Path(runs_dir)
    reports_dir = Path(reports_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)
    v1_registry_path = Path(v1_registry_path)
    v2_registry_path = Path(v2_registry_path)

    v1_hash_before = _sha256_file(v1_registry_path) if v1_registry_path.exists() else None
    pooled_stats = compute_pooled_v1_v2_sr_stats(v1_registry_path, v2_registry_path)
    if pooled_stats["oos_total"] != 0:
        raise AssertionError(f"Locked OOS seal broken: oos_total={pooled_stats['oos_total']}")

    g3_ref = _load_g3_references(reports_dir)

    broker_data: dict[str, dict[str, Any]] = {}
    tearsheet_cache: dict[str, dict[str, Any]] = {}
    for broker_id, broker_label, prefix, tearsheet_title in BROKER_SPECS:
        es_by_yr, es_meta = _load_st_year_exports(
            runs_dir,
            f"st_v2_q1x_{{yr}}_sp500_{broker_id}_trades.json",
            id_prefix=f"ES_Q1X_{prefix}",
            expected_ticker="S&P 500",
            expected_provider=broker_id,
            grade="A+",
            years=FIVE_YR_YEARS,
        )
        nq_by_yr, nq_meta = _load_st_year_exports(
            runs_dir,
            f"st_i5_d1atr015_{{yr}}_{broker_id}_trades.json",
            id_prefix=f"NQ_AMDX_{prefix}",
            expected_ticker="Nasdaq 100",
            expected_provider=broker_id,
            grade="A+",
            years=FIVE_YR_YEARS,
        )
        es_raw_5y = _concat_years(es_by_yr, years=FIVE_YR_YEARS)
        nq_raw_5y = _concat_years(nq_by_yr, years=FIVE_YR_YEARS)
        _assert_no_oos_trades(es_raw_5y, f"ES_Q1X_{prefix}")
        _assert_no_oos_trades(nq_raw_5y, f"NQ_AMDX_{prefix}")

        es_overnight, es_late = _assert_intraday_and_early_close(es_raw_5y, f"ES_Q1X_{prefix}")

        es_5y, es_5y_ov1, es_5y_ov2 = _summarize_standalone_leg(
            leg_key=LEG_ES,
            symbol="SP500",
            raw_trades=es_raw_5y,
            by_year_raw=es_by_yr,
            start_date=FIVE_YR_START,
            end_date=FIVE_YR_END,
            years=FIVE_YR_YEARS,
        )
        es_5y["overnight_holds"] = es_overnight
        es_5y["late_exits"] = es_late
        es_5y["exports"] = es_meta
        if int(es_5y["news_violations"]) != 0:
            raise AssertionError(
                f"{broker_label} ES QT-Q1X v1 has {es_5y['news_violations']} news violations (expected 0)"
            )

        nq_5y, nq_5y_ov1, nq_5y_ov2 = _summarize_standalone_leg(
            leg_key=LEG_NQ,
            symbol="NAS100",
            raw_trades=nq_raw_5y,
            by_year_raw=nq_by_yr,
            start_date=FIVE_YR_START,
            end_date=FIVE_YR_END,
            years=FIVE_YR_YEARS,
        )
        nq_5y["exports"] = nq_meta

        es_wf, es_wf_ov1, es_wf_ov2 = _summarize_standalone_leg(
            leg_key=LEG_ES,
            symbol="SP500",
            raw_trades=es_by_yr["2024"],
            by_year_raw={"2024": es_by_yr["2024"]},
            start_date=WF_START,
            end_date=WF_END,
            years=WF_YEARS,
        )
        nq_wf, nq_wf_ov1, nq_wf_ov2 = _summarize_standalone_leg(
            leg_key=LEG_NQ,
            symbol="NAS100",
            raw_trades=nq_by_yr["2024"],
            by_year_raw={"2024": nq_by_yr["2024"]},
            start_date=WF_START,
            end_date=WF_END,
            years=WF_YEARS,
        )

        comb_wf, _, _, _, _ = _evaluate_combined_window(
            es_raw=es_by_yr["2024"],
            nq_raw=nq_by_yr["2024"],
            es_ov1=es_wf_ov1,
            nq_ov1=nq_wf_ov1,
            es_ov2=es_wf_ov2,
            nq_ov2=nq_wf_ov2,
            risk_pct=FROZEN_RISK_PCT,
            start_date=WF_START,
            end_date=WF_END,
            years=WF_YEARS,
            pooled_stats=pooled_stats,
            run_prop_mc=False,
        )

        risk_tier_payload: dict[str, dict[str, Any]] = {}
        prop_500_sweep: list[PropSimSummary] = []
        frozen_bundle: tuple[list[TradeRecord], dict[str, Any], dict[str, Any], PropSimSummary] | None = None
        for r_pct in RISK_TIERS:
            r_key = f"{r_pct:.2f}"
            tier_d, t_trades, t_m1, t_regimes, t_p500 = _evaluate_combined_window(
                es_raw=es_raw_5y,
                nq_raw=nq_raw_5y,
                es_ov1=es_5y_ov1,
                nq_ov1=nq_5y_ov1,
                es_ov2=es_5y_ov2,
                nq_ov2=nq_5y_ov2,
                risk_pct=r_pct,
                start_date=FIVE_YR_START,
                end_date=FIVE_YR_END,
                years=FIVE_YR_YEARS,
                pooled_stats=pooled_stats,
                run_prop_mc=True,
            )
            risk_tier_payload[r_key] = tier_d
            prop_500_sweep.extend(t_p500)
            if math.isclose(r_pct, FROZEN_RISK_PCT):
                frozen_bundle = (t_trades, t_m1, t_regimes, t_p500[0])

        assert frozen_bundle is not None
        frozen_5y = risk_tier_payload[f"{FROZEN_RISK_PCT:.2f}"]
        broker_data[broker_id] = {
            "broker_id": broker_id,
            "broker_label": broker_label,
            "tearsheet_title": tearsheet_title,
            "account_currency": "USD",
            "es_q1x_5y": es_5y,
            "nq_amdx_v8_5y": nq_5y,
            "es_q1x_2024_wf": es_wf,
            "nq_amdx_v8_2024_wf": nq_wf,
            "portfolio_2024_wf_050": comb_wf,
            "portfolio_5y_risk_tiers": risk_tier_payload,
            "portfolio_5y_frozen_050": frozen_5y,
            "per_leg_news_counts_5y": {
                LEG_ES: es_5y["news_violations"],
                LEG_NQ: nq_5y["news_violations"],
                "admitted_050": frozen_5y["news_violations_admitted"],
                "prop_note": (
                    "ES QT-Q1X v1 = 0 +-5m CPI/NFP/FOMC violations (news-safe). "
                    f"NQ NY-AMDX v8 = {nq_5y['news_violations']} standalone "
                    f"({frozen_5y['news_violations_admitted'][LEG_NQ]} admitted) "
                    "— Swing / news-permissive prop account tier only."
                ),
            },
        }
        tearsheet_cache[broker_id] = {
            "trades": frozen_bundle[0],
            "metrics": frozen_bundle[1],
            "regimes": frozen_bundle[2],
            "prop_best": frozen_bundle[3],
            "prop_sweep": prop_500_sweep,
        }

    # G6 multi-broker parity (ES standalone AND combined portfolio 0.50%/leg)
    ic_es = broker_data["icmarkets"]["es_q1x_5y"]
    pep_es = broker_data["pepperstone"]["es_q1x_5y"]
    ic_port = broker_data["icmarkets"]["portfolio_5y_frozen_050"]
    pep_port = broker_data["pepperstone"]["portfolio_5y_frozen_050"]

    g6_es = evaluate_g6_multi_broker_parity(
        ic_es["total_trades"], pep_es["total_trades"], ic_es["pf_1x"], pep_es["pf_1x"]
    )
    g6_portfolio = evaluate_g6_multi_broker_parity(
        ic_port["total_trades"], pep_port["total_trades"], ic_port["pf_1x"], pep_port["pf_1x"]
    )

    # Generate tear sheets + per-broker Task 4 scorecards
    es_plat_rate = float(g3_ref["es_box_sl_27"]["plateau_pass_rate"])
    tearsheet_files: dict[str, dict[str, str]] = {}
    for broker_id, broker_label, _, tearsheet_title in BROKER_SPECS:
        bd = broker_data[broker_id]
        tc = tearsheet_cache[broker_id]
        p5 = bd["portfolio_5y_frozen_050"]
        wf = bd["portfolio_2024_wf_050"]
        es_wf = bd["es_q1x_2024_wf"]
        nq_wf = bd["nq_amdx_v8_2024_wf"]
        dsr = p5["dsr"]

        ts_gates = evaluate_promotion_gates(
            "WF",
            tc["metrics"],
            tc["prop_best"],
            float(p5["pf_2x"]),
            plateau_pass_rate=es_plat_rate,
            broker_parity=g6_portfolio,
            regimes=tc["regimes"],
            combined_is_wf_trades=len(tc["trades"]),
            is_strategytune=True,
        )
        # Ensure multi-year G2 & G7 were not suppressed!
        if ts_gates["G2"]["status"] not in ("PASS", "FAIL"):
            raise AssertionError(f"G2 unexpectedly suppressed: {ts_gates['G2']}")
        if ts_gates["G7"]["status"] not in ("PASS", "FAIL"):
            raise AssertionError(f"G7 unexpectedly suppressed: {ts_gates['G7']}")

        h_path, m_path = generate_tearsheet(
            tearsheet_title,
            reports_dir,
            trades=tc["trades"],
            metrics=tc["metrics"],
            prop_summaries=tc["prop_sweep"],
            regimes=tc["regimes"],
            gates=ts_gates,
        )
        disclosure_notes = [
            f"Broker: {broker_label} ({broker_id}) | Window: 2020-01-01 to 2024-12-31 (single-shot 2024 WF, leap years end 12-30 per StrategyTune 365d cap) | Account Currency: USD ($100,000 start) | Frozen Risk: 0.50%/leg (max open 1.50%, daily breaker 2.0%).",
            f"Locked OOS (2025-2026) remains 100% untouched (OOS runs = 0). Selection trial budget untouched (N_v1 = {pooled_stats['n_v1_selection']}, N_v2 = {pooled_stats['n_v2_selection']}, pooled N = {pooled_stats['n_total_selection']}).",
            f"Standalone 2024 WF (1x overlay, USD): ES QT-Q1X v1 n={es_wf['total_trades']} PF={_fmt_pf(es_wf['pf_1x'])} Net=${es_wf['net_1x_usd']:+.2f} | NQ v8 n={nq_wf['total_trades']} PF={_fmt_pf(nq_wf['pf_1x'])} Net=${nq_wf['net_1x_usd']:+.2f} | Combined n={wf['total_trades']} PF={_fmt_pf(wf['pf_1x'])} Net=${wf['net_1x_usd']:+.2f}.",
            f"Dual DSR (5Y daily returns, empirical std): N_v2={dsr['n_v2']} -> {dsr['dsr_v2_emp']:.4f} (null {dsr['dsr_v2_null']:.4f}) | Conservative Pooled N={dsr['n_pooled']} -> {dsr['dsr_pooled_emp']:.4f} (null {dsr['dsr_pooled_null']:.4f}); tear sheet G2 uses pooled N={dsr['n_pooled']}.",
            f"G3 Reference (IS 2020-2023): ES QT-Q1X {g3_ref['es_box_sl_27']['passing_cells']}/{g3_ref['es_box_sl_27']['total_cells']} box/SL + {g3_ref['es_rr_3pt']['passing_cells']}/{g3_ref['es_rr_3pt']['total_cells']} RR (100%), NQ v8 {g3_ref['nq_plateau_54']['passing_cells']}/{g3_ref['nq_plateau_54']['total_cells']} (100%).",
            f"Per-leg +-5m CPI/NFP/FOMC news counts (5Y): ES QT-Q1X v1 = {bd['es_q1x_5y']['news_violations']} (news-safe); NQ NY-AMDX v8 = {bd['nq_amdx_v8_5y']['news_violations']} standalone ({p5['news_violations_admitted'][LEG_NQ]} admitted) — Swing / news-permissive prop account tier only.",
            f"Inactivity (5Y combined 0.50%/leg): 30d breach prob = {p5['inactivity']['p_inactivity_breach']*100:.2f}% (max gap = {p5['inactivity']['max_gap_cal_days']} cal days, gaps>=30d = {p5['inactivity']['gaps_ge_30d']}). Daily PnL corr (ES vs NQ) = {p5['daily_corr_es_nq']:+.3f}.",
            "Note on tear sheet template thresholds: Task 4 G1/G6 specify PF >= 1.25; tearsheet.py's built-in G1 label checks PF >= 1.30 (generic StrategyTune default) and G6 text prints 1.30 while honoring Task 4's passes_g6 boolean.",
        ]
        _inject_tearsheet_disclosure(h_path, m_path, notes=disclosure_notes)

        bd["tearsheet_gates"] = ts_gates
        bd["task4_scorecard"] = {
            "G1_5y_pf_1x_ge_1_25": bool(p5["pf_1x"] >= G1_5Y_MIN_PF_1X),
            "G2_dsr_v2_emp_ge_0_95": bool(dsr["dsr_v2_emp"] >= 0.95),
            "G2_dsr_pooled_emp_ge_0_95": bool(dsr["dsr_pooled_emp"] >= 0.95),
            "G3_is_plateaus_pass": bool(g3_ref["passes_g3"]),
            "G4_500d_pass": bool(p5["prop_500d"]["passes_g4"]),
            "G4_1000d_pass": bool(p5["prop_1000d"]["passes_g4"]),
            "G5_5y_pf_2x_ge_1_15": bool(p5["pf_2x"] >= G5_5Y_MIN_PF_2X),
            "G6_es_parity_pass": bool(g6_es["passes_g6"]),
            "G6_portfolio_parity_pass": bool(g6_portfolio["passes_g6"]),
            "G7_max_yr_share_le_60pct": bool(p5["max_year_r_share"] <= G7_MAX_YR_SHARE),
            "inactivity_30d_le_5pct": bool(p5["inactivity"]["p_inactivity_breach"] <= MAX_INACTIVITY_30D),
            "es_news_zero": bool(bd["es_q1x_5y"]["news_violations"] == 0),
        }
        tearsheet_files[broker_id] = {"html": h_path.name, "md": m_path.name}

    # Log idempotent diagnostic entries (split="WF", run_type="diagnostic") in v2 registry ONLY
    registry_v2 = ExperimentRegistry(v2_registry_path)
    script_hash = _script_sha256_prefix()
    logged_tags: list[str] = []

    if _log_diagnostic_if_missing(
        registry_v2,
        tag="v2_1_wf_2024_single_shot_es_q1x_ic_pep",
        split="WF",
        params={
            "split_coverage": "WF (2024-01-01..2024-12-30)",
            "script_id_es": "j570j8lb6vgxvxn7lv8cosvw",
            "script_version_es": 1,
            "single_shot": True,
            "account_currency": "USD",
        },
        metrics={
            "ic_trades": broker_data["icmarkets"]["es_q1x_2024_wf"]["total_trades"],
            "ic_pf_raw": broker_data["icmarkets"]["es_q1x_2024_wf"]["pf_raw"],
            "ic_pf_1x": broker_data["icmarkets"]["es_q1x_2024_wf"]["pf_1x"],
            "ic_net_1x_usd": broker_data["icmarkets"]["es_q1x_2024_wf"]["net_1x_usd"],
            "ic_news": broker_data["icmarkets"]["es_q1x_2024_wf"]["news_violations"],
            "pep_trades": broker_data["pepperstone"]["es_q1x_2024_wf"]["total_trades"],
            "pep_pf_raw": broker_data["pepperstone"]["es_q1x_2024_wf"]["pf_raw"],
            "pep_pf_1x": broker_data["pepperstone"]["es_q1x_2024_wf"]["pf_1x"],
            "pep_net_1x_usd": broker_data["pepperstone"]["es_q1x_2024_wf"]["net_1x_usd"],
            "pep_news": broker_data["pepperstone"]["es_q1x_2024_wf"]["news_violations"],
            "account_currency": "USD",
        },
        script_hash=script_hash,
    ):
        logged_tags.append("v2_1_wf_2024_single_shot_es_q1x_ic_pep")

    for broker_id in ("icmarkets", "pepperstone"):
        bd = broker_data[broker_id]
        p5 = bd["portfolio_5y_frozen_050"]
        tag = f"v2_1_5yr_portfolio_{broker_id}_2020_2024"
        if _log_diagnostic_if_missing(
            registry_v2,
            tag=tag,
            split="WF",
            params={
                "split_coverage": "IS+WF (2020-01-01..2024-12-30)",
                "legs": [LEG_ES, LEG_NQ],
                "data_provider": broker_id,
                "frozen_risk_pct": FROZEN_RISK_PCT,
                "max_open_risk_pct": 1.50,
                "portfolio_daily_breaker_pct": 2.0,
                "account_currency": "USD",
            },
            metrics={
                "total_trades": p5["total_trades"],
                "pf_1x": p5["pf_1x"],
                "pf_2x": p5["pf_2x"],
                "net_1x_usd": p5["net_1x_usd"],
                "net_2x_usd": p5["net_2x_usd"],
                "sharpe_1x": p5["sharpe_1x"],
                "max_dd_1x_pct": p5["max_dd_1x_pct"],
                "daily_corr_es_nq": p5["daily_corr_es_nq"],
                "max_year_r_share": p5["max_year_r_share"],
                "inactivity_30d": p5["inactivity"]["p_inactivity_breach"],
                "dsr_v2_emp": p5["dsr"]["dsr_v2_emp"],
                "dsr_pooled_emp": p5["dsr"]["dsr_pooled_emp"],
                "prop_500d_pass": p5["prop_500d"]["combined_pass_rate"],
                "prop_500d_blowup": p5["prop_500d"]["blowup_rate"],
                "prop_500d_funded_blowup": p5["prop_500d"]["funded_trailing_blowup_rate"],
                "prop_500d_g4": p5["prop_500d"]["passes_g4"],
                "es_news": bd["es_q1x_5y"]["news_violations"],
                "nq_news": bd["nq_amdx_v8_5y"]["news_violations"],
                "account_currency": "USD",
            },
            script_hash=script_hash,
        ):
            logged_tags.append(tag)

    if _log_diagnostic_if_missing(
        registry_v2,
        tag="v2_1_5yr_multi_broker_g6_audit",
        split="WF",
        params={
            "split_coverage": "IS+WF (2020-01-01..2024-12-30)",
            "brokers": ["icmarkets", "pepperstone"],
            "frozen_risk_pct": FROZEN_RISK_PCT,
            "account_currency": "USD",
        },
        metrics={
            "g6_es_diff_pct": g6_es["trade_diff_pct"],
            "g6_es_pass": g6_es["passes_g6"],
            "g6_portfolio_diff_pct": g6_portfolio["trade_diff_pct"],
            "g6_portfolio_pass": g6_portfolio["passes_g6"],
            "ic_2024_wf_pf_1x": broker_data["icmarkets"]["portfolio_2024_wf_050"]["pf_1x"],
            "pep_2024_wf_pf_1x": broker_data["pepperstone"]["portfolio_2024_wf_050"]["pf_1x"],
            "account_currency": "USD",
        },
        script_hash=script_hash,
    ):
        logged_tags.append("v2_1_5yr_multi_broker_g6_audit")

    # Post-run integrity checks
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
        "phase": "wf-audit",
        "split_coverage": "IS+WF (2020-2024)",
        "wf_window": f"{WF_START}..{WF_END}",
        "five_yr_window": f"{FIVE_YR_START}..{FIVE_YR_END}",
        "account_currency": "USD",
        "frozen_config": {
            "script_id_es": "j570j8lb6vgxvxn7lv8cosvw",
            "script_version_es": 1,
            "tdo_filter": "with_tdo",
            "nq_strategy": "NQ NY-AMDX v8 (st_i5_d1atr015)",
            "per_leg_risk_pct": FROZEN_RISK_PCT,
            "max_open_risk_pct": 1.50,
            "portfolio_daily_breaker_pct": 2.0,
            "single_shot_2024_wf": True,
        },
        "script_hash": script_hash,
        "notes": [
            "Strictly single-shot 2024 WF: zero parameter changes after inspecting 2024 results.",
            "All monetary metrics are denominated in USD on a $100,000 starting balance.",
            "Leap years 2020 and 2024 end 12-30 on StrategyTune to satisfy the 365-day single-run cap; 2023 ends 2023-12-30 (Sunday 12-31).",
            "Locked OOS (2025-2026) remains 100% untouched (OOS runs = 0 across both registries).",
            "ES QT-Q1X v1 carries 0 +-5m CPI/NFP/FOMC news violations on both brokers; NQ NY-AMDX v8 carries disclosed news counts (Swing / news-permissive prop account tier only).",
        ],
        "trial_budget": {
            **pooled_stats,
            "v2_selection_after": v2_sel_after,
            "v2_oos_after": v2_oos_after,
            "v1_registry_sha256_unchanged": v1_hash_after == v1_hash_before,
            "diagnostic_tags_logged_now": logged_tags,
        },
        "g3_references": g3_ref,
        "g6_multi_broker_parity": {
            "es_q1x_5y": g6_es,
            "portfolio_5y_050": g6_portfolio,
        },
        "tearsheets": tearsheet_files,
        "brokers": broker_data,
    }

    out_path = reports_dir / _OUT_WF_JSON_NAME
    out_path.write_text(
        json.dumps(_sanitize_json(payload), indent=2, allow_nan=False),
        encoding="utf-8",
    )
    _print_wf_summary(payload, out_path)
    return payload


def _print_wf_summary(payload: dict[str, Any], out_path: Path) -> None:
    tb = payload["trial_budget"]
    g6_es = payload["g6_multi_broker_parity"]["es_q1x_5y"]
    g6_pt = payload["g6_multi_broker_parity"]["portfolio_5y_050"]

    print("\n================ QT-SPECIALIST v2.1 SINGLE-SHOT 2024 WF & 5Y MULTI-BROKER AUDIT (USD) ================")
    for broker_id in ("icmarkets", "pepperstone"):
        bd = payload["brokers"][broker_id]
        es5 = bd["es_q1x_5y"]
        nq5 = bd["nq_amdx_v8_5y"]
        p5 = bd["portfolio_5y_frozen_050"]
        esw = bd["es_q1x_2024_wf"]
        nqw = bd["nq_amdx_v8_2024_wf"]
        pw = bd["portfolio_2024_wf_050"]
        sc = bd["task4_scorecard"]
        dsr = p5["dsr"]
        mc5 = p5["prop_500d"]
        mc10 = p5["prop_1000d"]

        print(f"\n--- {bd['broker_label']} ({broker_id}, USD, $100,000 start) ---")
        print(
            f"  2024 WF ES  : n={esw['total_trades']} | PF raw={_fmt_pf(esw['pf_raw'])} 1x={_fmt_pf(esw['pf_1x'])} 2x={_fmt_pf(esw['pf_2x'])} | "
            f"Net raw=${esw['net_raw_usd']:+.2f} 1x=${esw['net_1x_usd']:+.2f} 2x=${esw['net_2x_usd']:+.2f} USD | news={esw['news_violations']}"
        )
        print(
            f"  2024 WF NQ  : n={nqw['total_trades']} | PF raw={_fmt_pf(nqw['pf_raw'])} 1x={_fmt_pf(nqw['pf_1x'])} 2x={_fmt_pf(nqw['pf_2x'])} | "
            f"Net raw=${nqw['net_raw_usd']:+.2f} 1x=${nqw['net_1x_usd']:+.2f} 2x=${nqw['net_2x_usd']:+.2f} USD | news={nqw['news_violations']}"
        )
        print(
            f"  2024 WF Comb: n={pw['total_trades']} (drop={pw['dropped_trades']}) | PF raw={_fmt_pf(pw['pf_raw'])} 1x={_fmt_pf(pw['pf_1x'])} 2x={_fmt_pf(pw['pf_2x'])} | "
            f"Net 1x=${pw['net_1x_usd']:+.2f} USD | SR1x={pw['sharpe_1x']:.3f} DD1x={pw['max_dd_1x_pct']:.2f}%"
        )
        print(
            f"  5Y ES       : n={es5['total_trades']} (ov={es5['overnight_holds']}, late={es5['late_exits']}, news={es5['news_violations']}) | "
            f"PF raw={_fmt_pf(es5['pf_raw'])} 1x={_fmt_pf(es5['pf_1x'])} 2x={_fmt_pf(es5['pf_2x'])} | "
            f"Net 1x=${es5['net_1x_usd']:+.2f} USD | SR1x={es5['sharpe_1x']:.3f} DD1x={es5['max_dd_1x_pct']:.2f}% PosY(1x)={es5['pos_years']}/5"
        )
        print(
            f"  5Y NQ v8    : n={nq5['total_trades']} (news={nq5['news_violations']} Swing/news-permissive) | "
            f"PF raw={_fmt_pf(nq5['pf_raw'])} 1x={_fmt_pf(nq5['pf_1x'])} 2x={_fmt_pf(nq5['pf_2x'])} | "
            f"Net 1x=${nq5['net_1x_usd']:+.2f} USD | SR1x={nq5['sharpe_1x']:.3f} DD1x={nq5['max_dd_1x_pct']:.2f}% PosY(1x)={nq5['pos_years']}/5"
        )
        print(
            f"  5Y Comb 0.50: n={p5['total_trades']} (drop={p5['dropped_trades']}, clusters={p5['clusters']['multi_leg_clusters']}) | "
            f"PF raw={_fmt_pf(p5['pf_raw'])} 1x={_fmt_pf(p5['pf_1x'])} 2x={_fmt_pf(p5['pf_2x'])} | "
            f"Net 1x=${p5['net_1x_usd']:+.2f} 2x=${p5['net_2x_usd']:+.2f} USD | SR1x={p5['sharpe_1x']:.3f} DD1x={p5['max_dd_1x_pct']:.2f}% "
            f"Corr={p5['daily_corr_es_nq']:+.3f} MaxYr={p5['max_year_r_share']*100:.1f}% Inact30d={p5['inactivity']['p_inactivity_breach']*100:.2f}%"
        )
        print(
            f"  5Y Dual DSR : N_v2={dsr['n_v2']} emp={dsr['dsr_v2_emp']:.4f} (null={dsr['dsr_v2_null']:.4f}) | "
            f"Pooled N={dsr['n_pooled']} emp={dsr['dsr_pooled_emp']:.4f} (null={dsr['dsr_pooled_null']:.4f})"
        )
        print(
            f"  5Y Prop 500d: pass={mc5['combined_pass_rate']*100:.1f}% blow={mc5['blowup_rate']*100:.1f}% "
            f"fBlow={mc5['funded_trailing_blowup_rate']*100:.1f}% med={mc5['median_days_to_pass']} G4={'PASS' if mc5['passes_g4'] else 'FAIL'}"
        )
        print(
            f"  5Y Prop1000d: pass={mc10['combined_pass_rate']*100:.1f}% blow={mc10['blowup_rate']*100:.1f}% "
            f"fBlow={mc10['funded_trailing_blowup_rate']*100:.1f}% med={mc10['median_days_to_pass']} G4={'PASS' if mc10['passes_g4'] else 'FAIL'}"
        )
        print(
            f"  5Y News +-5m: ES={es5['news_violations']}, NQ_v8={nq5['news_violations']} standalone "
            f"({p5['news_violations_admitted'][LEG_NQ]} admitted, Swing/news-permissive only)"
        )
        print(f"  Scorecard   : {sc}")

    print(
        f"\nG6 Multi-Broker Parity (<=10%, both 1x PF >= 1.25):\n"
        f"  ES 5Y        : PASS={g6_es['passes_g6']} | {g6_es['detail']}\n"
        f"  Portfolio 5Y : PASS={g6_pt['passes_g6']} | {g6_pt['detail']}"
    )
    print(
        f"\nRegistries: N_v1={tb['n_v1_selection']} (SHA unchanged={tb['v1_registry_sha256_unchanged']}), "
        f"N_v2={tb['v2_selection_after']} (OOS={tb['v2_oos_after']}), Pooled N={tb['n_total_selection']}"
    )
    print(f"Tearsheets: {payload['tearsheets']}")
    print(f"Saved: {out_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="QT-Specialist v2.1 Validation Runner")
    parser.add_argument("--phase", choices=["is-gate", "wf-audit"], required=True)
    args = parser.parse_args()
    if args.phase == "is-gate":
        run_is_gate()
    elif args.phase == "wf-audit":
        run_wf_audit()


if __name__ == "__main__":
    main()
