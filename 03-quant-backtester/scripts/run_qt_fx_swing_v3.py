"""QT-FX-Swing v3 research & validation runner.

Implements `--phase stage1-py` (2020-2023 IS pre-screen across USDJPY, EURUSD,
and GBPUSD on H1 IC Markets bars, <= 9 selection trials, logged exclusively in
`reports/experiment_registry_v3.jsonl`).

Structured cleanly for future phases (`--phase stage2-3-is`, `--phase stage4-wf`)
scheduled in Tasks 6-7.

Hard guardrails:
- NEVER modifies `reports/experiment_registry.jsonl` (v1 archive) or
  `reports/experiment_registry_v2.jsonl` (v2 archive).
- NEVER touches 2024 WF or 2025-2026 Locked OOS in `--phase stage1-py`
  (slices bars strictly `< date_to_utc_ms("2024-01-01")` and filters trades so
  both entry and exit QT days lie in `2020-01-01..2023-12-31`).
- NEVER logs `"deflated_sharpe_ratio"` into `experiment_registry_v3.jsonl`
  (writes `"dsr_single_trial"` instead).
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, fields, replace
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any

import numpy as np
import pandas as pd

_SCRIPT_DIR = Path(__file__).resolve().parent
_PKG_ROOT = _SCRIPT_DIR.parent
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from quant_lab.config import (  # noqa: E402
    CostConfig,
    PortfolioConfig,
    QtFxSwingConfig,
    cost_config_for_symbol,
)
from quant_lab.engine.cost_model import CostModel  # noqa: E402
from quant_lab.engine.data_loader import normalize_bars_df  # noqa: E402
from quant_lab.engine.portfolio import PortfolioSimulator  # noqa: E402
from quant_lab.engine.sessions import (  # noqa: E402
    date_to_utc_ms,
    qt_day_date_str,
    qt_day_id_from_ts_ms,
)
from quant_lab.strategies.base import TradeRecord  # noqa: E402
from quant_lab.strategies.qt_fx_swing import run_qt_fx_swing_backtest  # noqa: E402
from quant_lab.validation.data_splits import assert_range_allowed  # noqa: E402
from quant_lab.validation.metrics import (  # noqa: E402
    build_daily_returns_from_trades,
    compute_metrics,
    deflated_sharpe_ratio,
)
from quant_lab.validation.prop_simulator import compute_inactivity_stats  # noqa: E402
from quant_lab.validation.registry import ExperimentRegistry  # noqa: E402

IS_START = "2020-01-01"
IS_END = "2023-12-31"
IS_CUTOFF_EXCLUSIVE = "2024-01-01"
IS_YEARS: tuple[int, ...] = (2020, 2021, 2022, 2023)
FX_SYMBOLS: tuple[str, ...] = ("USDJPY", "EURUSD", "GBPUSD")
FX_PARQUETS: dict[str, str] = {
    "USDJPY": "bars_1h_usdjpy.parquet",
    "EURUSD": "bars_1h_eurusd.parquet",
    "GBPUSD": "bars_1h_gbpusd.parquet",
}
SLEEVE_KEY = "FX_SWING"
TIE_BREAK_ORDER: tuple[str, ...] = (
    "FX_SWING:USDJPY",
    "FX_SWING:EURUSD",
    "FX_SWING:GBPUSD",
)

STARTING_BALANCE = 100_000.0
PER_LEG_RISK_PCT = 0.25
MAX_OPEN_RISK_PCT = 1.0
PORTFOLIO_DAILY_BREAKER_PCT = 2.0

RULE0_MIN_BASKET_PF_1X = 1.25
RULE0_MIN_BASKET_PF_2X = 1.15
RULE0_MIN_POS_YEARS = 3
RULE0_MIN_TRADES = 150
RULE0_MIN_PAIR_PF_1X_PROFITABLE = 1.10
RULE0_MIN_PROFITABLE_PAIRS = 2
RULE0_MIN_PAIR_PF_1X = 0.90

MAX_SYNTH_CONFIGS = 1
MAX_TOTAL_V3_TRIALS = 9

_DEFAULT_DATA_DIR = _PKG_ROOT / "data" / "processed"
_DEFAULT_REPORTS_DIR = _PKG_ROOT / "reports"
_V1_REGISTRY_PATH = _DEFAULT_REPORTS_DIR / "experiment_registry.jsonl"
_V2_REGISTRY_PATH = _DEFAULT_REPORTS_DIR / "experiment_registry_v2.jsonl"
_DEFAULT_V3_REGISTRY_PATH = _DEFAULT_REPORTS_DIR / "experiment_registry_v3.jsonl"

_SUMMARY_EXCLUDE = frozenset(
    {"by_grade", "by_session", "by_trade_num", "deflated_sharpe_ratio"}
)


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


def _script_sha256_prefix() -> str:
    """Return a 16-char SHA-256 fingerprint across FX strategy, simulator, portfolio, and runner."""
    hasher = hashlib.sha256()
    paths = (
        _PKG_ROOT / "quant_lab" / "strategies" / "qt_fx_swing.py",
        _PKG_ROOT / "quant_lab" / "engine" / "simulator.py",
        _PKG_ROOT / "quant_lab" / "engine" / "portfolio.py",
        _PKG_ROOT / "quant_lab" / "config.py",
        Path(__file__).resolve(),
    )
    for path in paths:
        if path.exists():
            hasher.update(path.name.encode("utf-8"))
            hasher.update(path.read_bytes())
    return hasher.hexdigest()[:16]


def assert_not_v1_or_v2_registry(path: Path) -> None:
    """Refuse to reset or write to archived v1 or v2 experiment registries."""
    resolved = Path(path).resolve()
    if resolved == _V1_REGISTRY_PATH.resolve():
        raise ValueError(
            f"Refusing to modify archived v1 registry: {path}. "
            "Use experiment_registry_v3.jsonl for QT-FX-Swing v3 runs."
        )
    if resolved == _V2_REGISTRY_PATH.resolve():
        raise ValueError(
            f"Refusing to modify archived v2 registry: {path}. "
            "Use experiment_registry_v3.jsonl for QT-FX-Swing v3 runs."
        )


def _registry_has_tag(registry: ExperimentRegistry, tag: str) -> bool:
    return any(row.get("tag") == tag for row in registry.load_all())


def slice_bars_is(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize bars and slice strictly `< 2024-01-01 00:00 UTC`, failing if empty or leaky."""
    cutoff_ms = date_to_utc_ms(IS_CUTOFF_EXCLUSIVE)
    norm = normalize_bars_df(df)
    sliced = norm.loc[norm["ts_ms"] < cutoff_ms].reset_index(drop=True)
    if sliced.empty:
        raise RuntimeError(f"IS bar slice is empty (< {IS_CUTOFF_EXCLUSIVE})")
    max_ts = int(sliced["ts_ms"].max())
    if max_ts >= cutoff_ms:
        raise RuntimeError(
            f"IS bar slice leaked timestamp {max_ts} >= {cutoff_ms} ({IS_CUTOFF_EXCLUSIVE})"
        )
    return sliced


def _load_is_bars(data_dir: Path, filename: str) -> pd.DataFrame:
    path = Path(data_dir) / filename
    if not path.exists():
        raise FileNotFoundError(f"Required FX market data parquet not found: {path}")
    return slice_bars_is(pd.read_parquet(path))


def filter_is_trades(trades: list[TradeRecord]) -> list[TradeRecord]:
    """Keep only trades whose entry AND exit QT days fall strictly in `2020-01-01..2023-12-31`."""
    kept: list[TradeRecord] = []
    for t in trades:
        entry_date = qt_day_date_str(qt_day_id_from_ts_ms(t.entry_ts_ms))
        exit_date = qt_day_date_str(qt_day_id_from_ts_ms(t.exit_ts_ms))
        if IS_START <= entry_date <= IS_END and IS_START <= exit_date <= IS_END:
            kept.append(t)
    return kept


def build_fx_base_configs() -> list[tuple[str, QtFxSwingConfig]]:
    """Return the exact pre-registered QT-FX-Swing v3 anchor + 7 single-factor ablations."""
    anchor = QtFxSwingConfig(
        lookback_days=5,
        open_filter="none",
        sl_atr_mult=0.75,
        exit_mode="trail_2d_hl",
        weekend_flat=False,
    )
    return [
        ("fx_00_anchor", anchor),
        ("fx_01_lb3", replace(anchor, lookback_days=3)),
        ("fx_02_lb10", replace(anchor, lookback_days=10)),
        ("fx_03_with_two", replace(anchor, open_filter="with_two")),
        ("fx_04_trail3d", replace(anchor, exit_mode="trail_3d_hl")),
        ("fx_05_trail_atr", replace(anchor, exit_mode="trail_atr_1_5")),
        ("fx_06_rr30", replace(anchor, exit_mode="rr_3_0")),
        ("fx_07_wknd_flat", replace(anchor, weekend_flat=True)),
    ]


def _cfg_signature(cfg: QtFxSwingConfig) -> tuple[tuple[str, Any], ...]:
    return tuple(sorted(asdict(cfg).items()))


def synthesize_fx_winner(
    anchor_tag: str,
    anchor_cfg: QtFxSwingConfig,
    anchor_sr: float,
    ablation_rows: list[dict[str, Any]],
) -> list[tuple[str, QtFxSwingConfig]]:
    """Synthesize at most 1 combined config (`fx_08_synth1`) from strictly positive winners.

    Rules (Spec §4.3):
    - Every ablation row must contain `tag`, `cfg` (`QtFxSwingConfig`), and `sharpe_annual`.
    - Each ablation must mutate exactly 1 field relative to `anchor_cfg`.
    - A dimension wins ONLY if its ablation achieves BOTH `sr > anchor_sr` AND `sr > 0.0`.
    - Requires >= 2 winning independent factor dimensions; picks the best level per dimension
      (deterministic tie-break by tag name ascending).
    - Emits `[]` if duplicate of any existing config or if total trials would exceed 9.
    """
    if 1 + len(ablation_rows) + MAX_SYNTH_CONFIGS > MAX_TOTAL_V3_TRIALS:
        raise ValueError(
            f"Trial budget exceeded: anchor + {len(ablation_rows)} ablations + "
            f"{MAX_SYNTH_CONFIGS} synth > {MAX_TOTAL_V3_TRIALS}"
        )

    anchor_sr_f = float(anchor_sr)
    if not math.isfinite(anchor_sr_f):
        return []

    seen_sigs = {_cfg_signature(anchor_cfg)}
    winners_by_dim: dict[str, list[tuple[float, str, Any]]] = {}

    for row in ablation_rows:
        tag = str(row["tag"])
        cfg = row["cfg"]
        if not isinstance(cfg, QtFxSwingConfig):
            raise TypeError(f"Expected QtFxSwingConfig for {tag!r}, got {type(cfg).__name__}")
        seen_sigs.add(_cfg_signature(cfg))

        mutated = [
            (f.name, getattr(cfg, f.name))
            for f in fields(anchor_cfg)
            if getattr(cfg, f.name) != getattr(anchor_cfg, f.name)
        ]
        if len(mutated) != 1:
            raise ValueError(
                f"Ablation {tag!r} must mutate exactly 1 field from anchor {anchor_tag!r}, "
                f"found {len(mutated)}: {mutated}"
            )
        dim_name, val = mutated[0]
        raw_sr = row.get("sharpe_annual")
        if raw_sr is None:
            continue
        sr = float(raw_sr)
        if math.isfinite(sr) and sr > anchor_sr_f and sr > 0.0:
            winners_by_dim.setdefault(dim_name, []).append((sr, tag, val))

    if len(winners_by_dim) < 2:
        return []

    for opts in winners_by_dim.values():
        opts.sort(key=lambda item: (-item[0], item[1]))

    synth_overrides = {dim: opts[0][2] for dim, opts in sorted(winners_by_dim.items())}
    synth_cfg = replace(anchor_cfg, **synth_overrides)
    if _cfg_signature(synth_cfg) in seen_sigs:
        return []
    return [("fx_08_synth1", synth_cfg)]


def build_yearly_attribution_exit_day(
    trades: list[TradeRecord],
) -> tuple[dict[str, dict[str, Any]], int, float, bool]:
    """Compute exact 2020-2023 yearly attribution booked strictly on `exit_qt_day_id`."""
    buckets: dict[str, list[TradeRecord]] = {str(yr): [] for yr in IS_YEARS}
    for t in trades:
        exit_yr = qt_day_date_str(qt_day_id_from_ts_ms(t.exit_ts_ms))[:4]
        if exit_yr in buckets:
            buckets[exit_yr].append(t)

    yearly: dict[str, dict[str, Any]] = {}
    pos_years = 0
    year_rs: list[float] = []
    active_years = 0

    for yr in IS_YEARS:
        yr_str = str(yr)
        yr_trades = buckets[yr_str]
        count = len(yr_trades)
        if count > 0:
            active_years += 1
        wins = sum(1 for t in yr_trades if t.pnl_usd > 0.0)
        gross_profit = sum(t.pnl_usd for t in yr_trades if t.pnl_usd > 0.0)
        gross_loss = abs(sum(t.pnl_usd for t in yr_trades if t.pnl_usd < 0.0))
        if gross_loss > 0.0:
            pf = float(gross_profit / gross_loss)
        elif gross_profit > 0.0:
            pf = math.inf
        else:
            pf = 0.0
        total_r = float(sum(t.realized_r for t in yr_trades))
        net_pnl_usd = float(sum(t.pnl_usd for t in yr_trades))
        if net_pnl_usd > 0.0:
            pos_years += 1
        year_rs.append(total_r)
        yearly[yr_str] = {
            "count": count,
            "win_rate": float(wins / count) if count > 0 else 0.0,
            "profit_factor": pf,
            "total_r": total_r,
            "expectancy_r": float(total_r / count) if count > 0 else 0.0,
            "net_pnl_usd": net_pnl_usd,
        }

    total_r_all = float(sum(year_rs))
    pos_year_rs = [r for r in year_rs if r > 0.0]
    if active_years >= 2 and total_r_all > 0.0 and pos_year_rs:
        max_year_r_share = float(max(pos_year_rs) / total_r_all)
    else:
        max_year_r_share = 0.0
    passes_g7 = bool(active_years >= 2 and total_r_all > 0.0 and max_year_r_share <= 0.60)
    return yearly, pos_years, max_year_r_share, passes_g7


def evaluate_cross_pair_rule0(
    basket_1x: dict[str, Any],
    basket_2x: dict[str, Any],
    yearly_pnl: dict[str, float],
    pair_1x_pfs: dict[str, float],
) -> dict[str, Any]:
    """Evaluate standalone FX Cross-Pair Rule 0 across basket + all 3 G10 pairs."""
    if set(pair_1x_pfs.keys()) != set(FX_SYMBOLS):
        raise ValueError(
            f"pair_1x_pfs must contain exactly {FX_SYMBOLS}, got {tuple(sorted(pair_1x_pfs))}"
        )

    pf_1x = float(basket_1x["profit_factor"])
    pf_2x = float(basket_2x["profit_factor"])
    total_trades = int(basket_1x["total_trades"])
    pos_years = sum(1 for yr in IS_YEARS if float(yearly_pnl.get(str(yr), 0.0)) > 0.0)

    pair_vals = [float(pair_1x_pfs[sym]) for sym in FX_SYMBOLS]
    profitable_pairs = sum(
        1 for pf in pair_vals if not math.isnan(pf) and pf >= RULE0_MIN_PAIR_PF_1X_PROFITABLE
    )
    min_pair_pf = math.nan if any(math.isnan(pf) for pf in pair_vals) else min(pair_vals)

    checks = {
        "basket_pf_1x": (not math.isnan(pf_1x)) and pf_1x >= RULE0_MIN_BASKET_PF_1X,
        "basket_pf_2x": (not math.isnan(pf_2x)) and pf_2x >= RULE0_MIN_BASKET_PF_2X,
        "pos_years": pos_years >= RULE0_MIN_POS_YEARS,
        "total_trades": total_trades >= RULE0_MIN_TRADES,
        "profitable_pairs_ge_1_10": profitable_pairs >= RULE0_MIN_PROFITABLE_PAIRS,
        "min_pair_pf_1x": (not math.isnan(min_pair_pf)) and min_pair_pf >= RULE0_MIN_PAIR_PF_1X,
    }

    failed_reasons: list[str] = []
    if not checks["basket_pf_1x"]:
        failed_reasons.append(f"basket_pf_1x={pf_1x:.4f} < {RULE0_MIN_BASKET_PF_1X:.2f}")
    if not checks["basket_pf_2x"]:
        failed_reasons.append(f"basket_pf_2x={pf_2x:.4f} < {RULE0_MIN_BASKET_PF_2X:.2f}")
    if not checks["pos_years"]:
        failed_reasons.append(f"pos_years={pos_years} < {RULE0_MIN_POS_YEARS}")
    if not checks["total_trades"]:
        failed_reasons.append(f"total_trades={total_trades} < {RULE0_MIN_TRADES}")
    if not checks["profitable_pairs_ge_1_10"]:
        failed_reasons.append(
            f"profitable_pairs_ge_1_10={profitable_pairs} < {RULE0_MIN_PROFITABLE_PAIRS}"
        )
    if not checks["min_pair_pf_1x"]:
        failed_reasons.append(f"min_pair_pf_1x={min_pair_pf:.4f} < {RULE0_MIN_PAIR_PF_1X:.2f}")

    return {
        "pass": len(failed_reasons) == 0,
        "checks": checks,
        "values": {
            "basket_pf_1x": pf_1x,
            "basket_pf_2x": pf_2x,
            "pos_years": pos_years,
            "total_trades": total_trades,
            "profitable_pairs_ge_1_10": profitable_pairs,
            "min_pair_pf_1x": min_pair_pf,
        },
        "failed_reasons": failed_reasons,
    }


def _compute_hold_and_swap_stats(
    trades: list[TradeRecord],
    cost_cfg_by_symbol: dict[str, CostConfig],
    *,
    default_symbol: str | None = None,
) -> dict[str, float | int]:
    """Compute exact QT-day rollover nights held and conservative swap drag."""
    if not trades:
        return {
            "total_nights_held": 0,
            "avg_nights_held": 0.0,
            "max_nights_held": 0,
            "total_swap_usd": 0.0,
            "total_swap_r": 0.0,
            "avg_swap_usd_per_trade": 0.0,
            "avg_swap_r_per_trade": 0.0,
        }

    models = {sym: CostModel(cfg) for sym, cfg in cost_cfg_by_symbol.items()}
    nights_list: list[int] = []
    total_swap_usd = 0.0
    total_swap_r = 0.0

    for t in trades:
        sym = (
            default_symbol
            if default_symbol is not None
            else t.trade_id.split("__", 1)[0].split(":", 1)[1]
        )
        nights = max(0, qt_day_id_from_ts_ms(t.exit_ts_ms) - qt_day_id_from_ts_ms(t.entry_ts_ms))
        nights_list.append(nights)
        swap_pts = models[sym].swap_pts(t.entry_price, nights)
        swap_r = (swap_pts / t.sl_points) if t.sl_points > 0.0 else 0.0
        total_swap_r += swap_r
        total_swap_usd += swap_r * float(t.risk_usd)

    n = len(trades)
    total_nights = int(sum(nights_list))
    return {
        "total_nights_held": total_nights,
        "avg_nights_held": float(total_nights / n),
        "max_nights_held": int(max(nights_list)),
        "total_swap_usd": float(total_swap_usd),
        "total_swap_r": float(total_swap_r),
        "avg_swap_usd_per_trade": float(total_swap_usd / n),
        "avg_swap_r_per_trade": float(total_swap_r / n),
    }


def _evaluate_pair_is(
    *,
    symbol: str,
    bars_is: pd.DataFrame,
    cfg: QtFxSwingConfig,
) -> tuple[dict[str, Any], list[TradeRecord], list[TradeRecord]]:
    cost1 = cost_config_for_symbol(symbol, stress_multiplier=1.0)
    cost2 = cost_config_for_symbol(symbol, stress_multiplier=2.0)

    res1 = run_qt_fx_swing_backtest(bars_is, cfg, cost1, starting_balance=STARTING_BALANCE)
    res2 = run_qt_fx_swing_backtest(bars_is, cfg, cost2, starting_balance=STARTING_BALANCE)

    t1 = filter_is_trades(res1.trades)
    t2 = filter_is_trades(res2.trades)

    dr1 = build_daily_returns_from_trades(
        t1, STARTING_BALANCE, start_date=IS_START, end_date=IS_END, book_on_exit_day=True
    )
    dr2 = build_daily_returns_from_trades(
        t2, STARTING_BALANCE, start_date=IS_START, end_date=IS_END, book_on_exit_day=True
    )
    m1 = compute_metrics(t1, dr1, starting_balance=STARTING_BALANCE)
    m2 = compute_metrics(t2, dr2, starting_balance=STARTING_BALANCE)

    yearly, pos_years, max_year_r_share, passes_g7 = build_yearly_attribution_exit_day(t1)
    swap1 = _compute_hold_and_swap_stats(t1, {symbol: cost1}, default_symbol=symbol)
    swap2 = _compute_hold_and_swap_stats(t2, {symbol: cost2}, default_symbol=symbol)
    exit_reasons = dict(sorted(Counter(t.exit_reason for t in t1).items()))

    summary: dict[str, Any] = {
        "symbol": symbol,
        "total_trades": int(m1["total_trades"]),
        "trades_2x": int(m2["total_trades"]),
        "win_rate": float(m1["win_rate"]),
        "pf_1x": float(m1["profit_factor"]),
        "pf_2x": float(m2["profit_factor"]),
        "expectancy_r": float(m1["expectancy_r"]),
        "total_r": float(m1["total_r"]),
        "total_r_2x": float(m2["total_r"]),
        "net_pnl_usd": float(m1["net_pnl_usd"]),
        "net_pnl_usd_2x": float(m2["net_pnl_usd"]),
        "sharpe_annual": float(m1["sharpe_annual"]),
        "max_dd_pct": float(m1["max_dd_pct"]),
        "max_consec_losses": int(m1["max_consec_losses"]),
        "pos_years": pos_years,
        "max_year_r_share": max_year_r_share,
        "passes_g7": passes_g7,
        "yearly": yearly,
        "avg_nights_held": float(swap1["avg_nights_held"]),
        "max_nights_held": int(swap1["max_nights_held"]),
        "total_nights_held": int(swap1["total_nights_held"]),
        "total_swap_usd": float(swap1["total_swap_usd"]),
        "total_swap_r": float(swap1["total_swap_r"]),
        "total_swap_usd_2x": float(swap2["total_swap_usd"]),
        "total_swap_r_2x": float(swap2["total_swap_r"]),
        "exit_reasons_1x": exit_reasons,
        "strategy_stats_1x": res1.stats,
    }
    return summary, t1, t2


def _evaluate_config_fx_basket(
    *,
    tag: str,
    cfg: QtFxSwingConfig,
    bars_by_symbol: dict[str, pd.DataFrame],
) -> tuple[dict[str, Any], np.ndarray]:
    pair_summaries: dict[str, dict[str, Any]] = {}
    leg_t1: dict[str, list[TradeRecord]] = {}
    leg_t2: dict[str, list[TradeRecord]] = {}

    for sym in FX_SYMBOLS:
        pair_summary, t1, t2 = _evaluate_pair_is(
            symbol=sym,
            bars_is=bars_by_symbol[sym],
            cfg=cfg,
        )
        pair_summaries[sym] = pair_summary
        leg_key = f"{SLEEVE_KEY}:{sym}"
        leg_t1[leg_key] = t1
        leg_t2[leg_key] = t2

    port_cfg = PortfolioConfig(
        starting_balance=STARTING_BALANCE,
        per_leg_risk_pct=PER_LEG_RISK_PCT,
        max_open_risk_pct=MAX_OPEN_RISK_PCT,
        portfolio_daily_breaker_pct=PORTFOLIO_DAILY_BREAKER_PCT,
        tie_break_order=TIE_BREAK_ORDER,
        book_on_exit_day=True,
    )
    port_sim = PortfolioSimulator(port_cfg)
    port_1x = port_sim.merge(leg_t1, start_date=IS_START, end_date=IS_END)
    port_2x = port_sim.merge(leg_t2, start_date=IS_START, end_date=IS_END)

    basket_m1 = compute_metrics(port_1x.trades, port_1x.daily_returns, starting_balance=STARTING_BALANCE)
    basket_m2 = compute_metrics(port_2x.trades, port_2x.daily_returns, starting_balance=STARTING_BALANCE)
    basket_yearly, basket_pos_years, basket_max_yr_share, basket_passes_g7 = (
        build_yearly_attribution_exit_day(port_1x.trades)
    )
    basket_inact = compute_inactivity_stats(port_1x.trades, horizon_days=126)

    costs_1x = {sym: cost_config_for_symbol(sym, stress_multiplier=1.0) for sym in FX_SYMBOLS}
    costs_2x = {sym: cost_config_for_symbol(sym, stress_multiplier=2.0) for sym in FX_SYMBOLS}
    swap1 = _compute_hold_and_swap_stats(port_1x.trades, costs_1x)
    swap2 = _compute_hold_and_swap_stats(port_2x.trades, costs_2x)

    pair_corr_matrix: dict[str, dict[str, float]] = {}
    off_diag_corrs: list[float] = []
    for sym_a in FX_SYMBOLS:
        leg_a = f"{SLEEVE_KEY}:{sym_a}"
        row: dict[str, float] = {}
        for sym_b in FX_SYMBOLS:
            leg_b = f"{SLEEVE_KEY}:{sym_b}"
            val = float(port_1x.correlation_matrix[leg_a][leg_b])
            row[sym_b] = val
            if sym_a < sym_b:
                off_diag_corrs.append(val)
        pair_corr_matrix[sym_a] = row

    yearly_pnl_map = {yr: float(stats["net_pnl_usd"]) for yr, stats in basket_yearly.items()}
    pair_1x_pfs = {sym: float(pair_summaries[sym]["pf_1x"]) for sym in FX_SYMBOLS}
    rule0 = evaluate_cross_pair_rule0(basket_m1, basket_m2, yearly_pnl_map, pair_1x_pfs)

    exit_reasons = dict(sorted(Counter(t.exit_reason for t in port_1x.trades).items()))

    basket: dict[str, Any] = {
        "total_trades": int(basket_m1["total_trades"]),
        "trades_2x": int(basket_m2["total_trades"]),
        "dropped_trades_1x": len(port_1x.dropped_trades),
        "dropped_trades_2x": len(port_2x.dropped_trades),
        "win_rate": float(basket_m1["win_rate"]),
        "profit_factor": float(basket_m1["profit_factor"]),
        "stress2x_pf": float(basket_m2["profit_factor"]),
        "expectancy_r": float(basket_m1["expectancy_r"]),
        "total_r": float(basket_m1["total_r"]),
        "total_r_2x": float(basket_m2["total_r"]),
        "net_pnl_usd": float(basket_m1["net_pnl_usd"]),
        "net_pnl_usd_2x": float(basket_m2["net_pnl_usd"]),
        "return_pct": float(basket_m1["return_pct"]),
        "sharpe_annual": float(basket_m1["sharpe_annual"]),
        "sortino_annual": float(basket_m1["sortino_annual"]),
        "max_dd_pct": float(basket_m1["max_dd_pct"]),
        "calmar": float(basket_m1["calmar"]),
        "ulcer_index": float(basket_m1["ulcer_index"]),
        "max_consec_losses": int(basket_m1["max_consec_losses"]),
        "pos_years": basket_pos_years,
        "max_year_r_share": basket_max_yr_share,
        "passes_g7": basket_passes_g7,
        "yearly": basket_yearly,
        "inactivity": basket_inact,
        "avg_nights_held": float(swap1["avg_nights_held"]),
        "max_nights_held": int(swap1["max_nights_held"]),
        "total_nights_held": int(swap1["total_nights_held"]),
        "total_swap_usd": float(swap1["total_swap_usd"]),
        "total_swap_r": float(swap1["total_swap_r"]),
        "avg_swap_usd_per_trade": float(swap1["avg_swap_usd_per_trade"]),
        "total_swap_usd_2x": float(swap2["total_swap_usd"]),
        "total_swap_r_2x": float(swap2["total_swap_r"]),
        "pair_corr_matrix": pair_corr_matrix,
        "max_pairwise_corr": float(max(off_diag_corrs)) if off_diag_corrs else 0.0,
        "mean_pairwise_corr": float(sum(off_diag_corrs) / len(off_diag_corrs)) if off_diag_corrs else 0.0,
        "exit_reasons_1x": exit_reasons,
        "per_leg_summary": port_1x.per_leg_summary,
        "dsr_v3_null": 0.0,
        "dsr_v3_emp": 0.0,
    }

    entry: dict[str, Any] = {
        "tag": tag,
        "sleeve": SLEEVE_KEY,
        "params": asdict(cfg),
        "pairs": pair_summaries,
        "basket": basket,
        "rule0_pass": bool(rule0["pass"]),
        "rule0": rule0,
        "_basket_metrics_1x": basket_m1,
    }
    return entry, port_1x.daily_returns.to_numpy(dtype=np.float64)


def _log_selection_if_missing(
    *,
    registry: ExperimentRegistry,
    entry: dict[str, Any],
    script_hash: str,
) -> bool:
    tag = entry["tag"]
    if _registry_has_tag(registry, tag):
        return False

    basket = entry["basket"]
    pairs = entry["pairs"]
    raw_m = entry["_basket_metrics_1x"]
    flat_metrics = {k: v for k, v in raw_m.items() if k not in _SUMMARY_EXCLUDE}
    if "deflated_sharpe_ratio" in raw_m:
        flat_metrics["dsr_single_trial"] = float(raw_m["deflated_sharpe_ratio"])
    assert "deflated_sharpe_ratio" not in flat_metrics

    flat_metrics.update(
        {
            "sleeve": SLEEVE_KEY,
            "metric_basis": "basket_equal_risk_0.25pct_fx3_exit_day_1x",
            "stress2x_pf": basket["stress2x_pf"],
            "pos_years": basket["pos_years"],
            "avg_nights_held": basket["avg_nights_held"],
            "total_swap_usd": basket["total_swap_usd"],
            "total_swap_r": basket["total_swap_r"],
            "total_swap_usd_2x": basket["total_swap_usd_2x"],
            "total_swap_r_2x": basket["total_swap_r_2x"],
            "max_pairwise_corr": basket["max_pairwise_corr"],
            "usdjpy_pf_1x": pairs["USDJPY"]["pf_1x"],
            "usdjpy_pf_2x": pairs["USDJPY"]["pf_2x"],
            "usdjpy_trades": pairs["USDJPY"]["total_trades"],
            "eurusd_pf_1x": pairs["EURUSD"]["pf_1x"],
            "eurusd_pf_2x": pairs["EURUSD"]["pf_2x"],
            "eurusd_trades": pairs["EURUSD"]["total_trades"],
            "gbpusd_pf_1x": pairs["GBPUSD"]["pf_1x"],
            "gbpusd_pf_2x": pairs["GBPUSD"]["pf_2x"],
            "gbpusd_trades": pairs["GBPUSD"]["total_trades"],
            "rule0_pass": entry["rule0_pass"],
        }
    )
    registry.log_run(
        run_type="selection",
        split="IS",
        params={
            "sleeve": SLEEVE_KEY,
            "symbols": list(FX_SYMBOLS),
            "per_leg_risk_pct": PER_LEG_RISK_PCT,
            "max_open_risk_pct": MAX_OPEN_RISK_PCT,
            "portfolio_daily_breaker_pct": PORTFOLIO_DAILY_BREAKER_PCT,
            "book_on_exit_day": True,
            "start": IS_START,
            "end": IS_END,
            "cutoff_exclusive": IS_CUTOFF_EXCLUSIVE,
            **entry["params"],
        },
        metrics=flat_metrics,
        tag=tag,
        script_hash=script_hash,
    )
    return True


def _sort_key(entry: dict[str, Any]) -> tuple[float, float, str]:
    b = entry["basket"]
    sr = float(b["sharpe_annual"]) if math.isfinite(float(b["sharpe_annual"])) else -1e9
    pf = float(b["profit_factor"]) if math.isfinite(float(b["profit_factor"])) else -1e9
    return (-sr, -pf, entry["tag"])


def _print_leaderboard(entries: list[dict[str, Any]]) -> None:
    print("\n### QT-FX-Swing v3 Stage 1 Python IS (2020-2023, USDJPY+EURUSD+GBPUSD, 0.25%/leg)\n")
    print(
        "| Tag | USDJPY 1x PF (Tr) | EURUSD 1x PF (Tr) | GBPUSD 1x PF (Tr) "
        "| Basket 1x PF | Basket 2x PF | Tr | PosY | AvgN | Swap1x ($) | Swap2x ($) "
        "| SR | DD% | MaxCorr | Rule 0 |"
    )
    print(
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|"
    )
    for e in entries:
        uj = e["pairs"]["USDJPY"]
        eu = e["pairs"]["EURUSD"]
        gu = e["pairs"]["GBPUSD"]
        b = e["basket"]
        verdict = "PASS" if e["rule0_pass"] else "FAIL"
        print(
            f"| `{e['tag']}` "
            f"| {_fmt_pf(uj['pf_1x'])} ({uj['total_trades']}) "
            f"| {_fmt_pf(eu['pf_1x'])} ({eu['total_trades']}) "
            f"| {_fmt_pf(gu['pf_1x'])} ({gu['total_trades']}) "
            f"| {_fmt_pf(b['profit_factor'])} "
            f"| {_fmt_pf(b['stress2x_pf'])} "
            f"| {b['total_trades']} "
            f"| {b['pos_years']}/4 "
            f"| {b['avg_nights_held']:.2f} "
            f"| ${b['total_swap_usd']:.0f} "
            f"| ${b['total_swap_usd_2x']:.0f} "
            f"| {b['sharpe_annual']:.3f} "
            f"| {b['max_dd_pct']:.2f}% "
            f"| {b['max_pairwise_corr']:+.3f} "
            f"| {verdict} |"
        )


def run_stage1_py(
    *,
    data_dir: Path = _DEFAULT_DATA_DIR,
    reports_dir: Path = _DEFAULT_REPORTS_DIR,
    registry_path: Path = _DEFAULT_V3_REGISTRY_PATH,
    reset_v3_registry: bool = False,
) -> dict[str, Any]:
    """Execute Stage 1 standalone FX Python IS pre-screen (2020-2023 ONLY, <= 9 trials)."""
    assert_range_allowed(IS_START, IS_END)
    assert_not_v1_or_v2_registry(registry_path)

    reports_dir = Path(reports_dir)
    reports_dir.mkdir(parents=True, exist_ok=True)
    registry_path = Path(registry_path)
    if reset_v3_registry and registry_path.exists():
        registry_path.unlink()

    registry = ExperimentRegistry(registry_path)
    script_hash = _script_sha256_prefix()

    bars_by_symbol = {sym: _load_is_bars(data_dir, FX_PARQUETS[sym]) for sym in FX_SYMBOLS}
    base_configs = build_fx_base_configs()

    entries: list[dict[str, Any]] = []
    daily_returns_by_tag: dict[str, np.ndarray] = {}
    ablation_rows: list[dict[str, Any]] = []
    anchor_tag, anchor_cfg = base_configs[0]
    anchor_sr = 0.0

    for idx, (tag, cfg) in enumerate(base_configs):
        entry, dr = _evaluate_config_fx_basket(
            tag=tag,
            cfg=cfg,
            bars_by_symbol=bars_by_symbol,
        )
        _log_selection_if_missing(registry=registry, entry=entry, script_hash=script_hash)
        entries.append(entry)
        daily_returns_by_tag[tag] = dr
        sr = float(entry["basket"]["sharpe_annual"])
        if idx == 0:
            anchor_sr = sr
        else:
            ablation_rows.append({"tag": tag, "cfg": cfg, "sharpe_annual": sr})

    synth_configs = synthesize_fx_winner(anchor_tag, anchor_cfg, anchor_sr, ablation_rows)
    for tag, cfg in synth_configs:
        entry, dr = _evaluate_config_fx_basket(
            tag=tag,
            cfg=cfg,
            bars_by_symbol=bars_by_symbol,
        )
        _log_selection_if_missing(registry=registry, entry=entry, script_hash=script_hash)
        entries.append(entry)
        daily_returns_by_tag[tag] = dr

    if len(entries) > MAX_TOTAL_V3_TRIALS:
        raise AssertionError(
            f"QT-FX-Swing v3 exceeded trial cap: {len(entries)} > {MAX_TOTAL_V3_TRIALS}"
        )

    n_v3 = registry.selection_trial_count()
    emp_sr_std = registry.empirical_trial_sr_std()
    oos_count = registry.oos_run_count()
    if n_v3 > MAX_TOTAL_V3_TRIALS:
        raise AssertionError(
            f"experiment_registry_v3 selection trials exceeded cap: {n_v3} > {MAX_TOTAL_V3_TRIALS}"
        )
    if oos_count != 0:
        raise AssertionError(f"Locked OOS seal broken in v3 registry: oos_run_count={oos_count}")

    for entry in entries:
        dr_arr = daily_returns_by_tag[entry["tag"]]
        entry["basket"]["dsr_v3_null"] = float(
            deflated_sharpe_ratio(dr_arr, max(1, n_v3), sr_trials_std=None)
        )
        entry["basket"]["dsr_v3_emp"] = float(
            deflated_sharpe_ratio(dr_arr, max(1, n_v3), sr_trials_std=emp_sr_std)
        )
        entry.pop("_basket_metrics_1x", None)

    passing = sorted([e for e in entries if e["rule0_pass"]], key=_sort_key)
    ranked = sorted(entries, key=_sort_key)
    finalist_tag = passing[0]["tag"] if passing else None
    top_overall_tag = ranked[0]["tag"] if ranked else None

    payload: dict[str, Any] = {
        "phase": "stage1-py",
        "split": "IS",
        "start_date": IS_START,
        "end_date": IS_END,
        "cutoff_exclusive": IS_CUTOFF_EXCLUSIVE,
        "symbols": list(FX_SYMBOLS),
        "data_bars": {
            sym: {
                "rows": int(len(df)),
                "min_utc": pd.Timestamp(int(df["ts_ms"].min()), unit="ms", tz="UTC").isoformat(),
                "max_utc": pd.Timestamp(int(df["ts_ms"].max()), unit="ms", tz="UTC").isoformat(),
            }
            for sym, df in bars_by_symbol.items()
        },
        "cost_configs_1x": {
            sym: asdict(cost_config_for_symbol(sym, stress_multiplier=1.0))
            for sym in FX_SYMBOLS
        },
        "cost_configs_2x": {
            sym: asdict(cost_config_for_symbol(sym, stress_multiplier=2.0))
            for sym in FX_SYMBOLS
        },
        "portfolio_config": {
            "starting_balance": STARTING_BALANCE,
            "per_leg_risk_pct": PER_LEG_RISK_PCT,
            "max_open_risk_pct": MAX_OPEN_RISK_PCT,
            "portfolio_daily_breaker_pct": PORTFOLIO_DAILY_BREAKER_PCT,
            "tie_break_order": list(TIE_BREAK_ORDER),
            "book_on_exit_day": True,
        },
        "registry_path": str(registry_path),
        "n_v3_selection_trials": n_v3,
        "synth_generated": [tag for tag, _ in synth_configs],
        "empirical_trial_sr_std": emp_sr_std,
        "oos_run_count": oos_count,
        "script_hash": script_hash,
        "rule0_thresholds": {
            "min_basket_pf_1x": RULE0_MIN_BASKET_PF_1X,
            "min_basket_pf_2x": RULE0_MIN_BASKET_PF_2X,
            "min_pos_years": RULE0_MIN_POS_YEARS,
            "min_total_trades": RULE0_MIN_TRADES,
            "min_pair_pf_1x_profitable": RULE0_MIN_PAIR_PF_1X_PROFITABLE,
            "min_profitable_pairs": RULE0_MIN_PROFITABLE_PAIRS,
            "min_pair_pf_1x": RULE0_MIN_PAIR_PF_1X,
        },
        "configs": entries,
        "cross_pair_rule0_pass": bool(passing),
        "finalist_tag": finalist_tag,
        "top_overall_by_sharpe": top_overall_tag,
    }

    out_path = reports_dir / "qt_fx_swing_v3_stage1_py_is.json"
    out_path.write_text(
        json.dumps(_sanitize_json(payload), indent=2, allow_nan=False),
        encoding="utf-8",
    )

    _print_leaderboard(entries)
    emp_str = f"{emp_sr_std:.5f}" if emp_sr_std is not None else "None"
    print(
        f"\nRegistry: {registry_path} | N_v3={n_v3} | synth={payload['synth_generated']} | "
        f"emp_sr_std={emp_str} | oos_run_count={oos_count}"
    )
    print(
        f"Cross-Pair Rule 0 verdict -> {'PASS' if passing else 'FAIL'} "
        f"(finalist={finalist_tag}, top_overall={top_overall_tag})"
    )
    print(f"Saved: {out_path}")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(
        description="QT-FX-Swing v3 Multi-Stage Research & Validation Runner"
    )
    parser.add_argument(
        "--phase",
        choices=["stage1-py", "stage2-3-is", "stage4-wf"],
        required=True,
    )
    parser.add_argument("--data-dir", type=Path, default=_DEFAULT_DATA_DIR)
    parser.add_argument("--reports-dir", type=Path, default=_DEFAULT_REPORTS_DIR)
    parser.add_argument("--registry-path", type=Path, default=_DEFAULT_V3_REGISTRY_PATH)
    parser.add_argument("--reset-v3-registry", action="store_true")
    args = parser.parse_args()

    if args.phase == "stage1-py":
        run_stage1_py(
            data_dir=args.data_dir,
            reports_dir=args.reports_dir,
            registry_path=args.registry_path,
            reset_v3_registry=args.reset_v3_registry,
        )
    else:
        raise NotImplementedError(f"Phase {args.phase!r} is scheduled for Tasks 6-7.")


if __name__ == "__main__":
    main()
