"""Promotion Gate G1-G7 evaluator and standalone interactive HTML + Markdown tear sheets."""

from html import escape
import math
from pathlib import Path
import re
from typing import Any

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from quant_lab.strategies.base import TradeRecord
from quant_lab.validation.data_splits import SplitName
from quant_lab.validation.prop_simulator import PropSimSummary

_PLATEAU_METRIC_COLS = {
    "total_trades",
    "win_rate",
    "profit_factor",
    "expectancy_r",
    "total_r",
    "net_pnl_usd",
    "sharpe_annual",
    "max_dd_pct",
    "passed",
}


def _slugify(title: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", title.strip().lower()).strip("_")
    return slug or "tearsheet"


def _fmt_num(val: Any, decimals: int = 2) -> str:
    if val is None:
        return "—"
    try:
        f = float(val)
    except (TypeError, ValueError):
        return str(val)
    if math.isnan(f):
        return "—"
    if math.isinf(f):
        return "inf" if f > 0 else "-inf"
    return f"{f:.{decimals}f}"


def _fmt_pct(val: Any, decimals: int = 1, *, scale_100: bool = True) -> str:
    if val is None:
        return "—"
    try:
        f = float(val)
    except (TypeError, ValueError):
        return str(val)
    if not math.isfinite(f):
        return "—"
    if scale_100:
        f *= 100.0
    return f"{f:.{decimals}f}%"


def _evaluate_broker_parity(broker_parity: dict[str, Any]) -> tuple[bool, str]:
    if isinstance(broker_parity.get("passes_g6"), bool):
        passed = bool(broker_parity["passes_g6"])
        detail = str(broker_parity.get("detail") or ("Broker parity PASS" if passed else "Broker parity FAIL"))
        return passed, detail
    if isinstance(broker_parity.get("passed"), bool):
        passed = bool(broker_parity["passed"])
        detail = str(broker_parity.get("detail") or ("Broker parity PASS" if passed else "Broker parity FAIL"))
        return passed, detail

    diff_pct = abs(float(broker_parity.get("trade_diff_pct", math.inf)))
    ic_pf = float(broker_parity.get("ic_pf", 0.0))
    pep_pf = float(broker_parity.get("pep_pf", 0.0))
    passed = diff_pct <= 10.0 and ic_pf >= 1.30 and pep_pf >= 1.30
    detail = f"trade_diff={diff_pct:.1f}%, IC PF={_fmt_num(ic_pf)}, Pep PF={_fmt_num(pep_pf)}"
    return passed, detail


def evaluate_promotion_gates(
    split: SplitName,
    metrics: dict[str, Any],
    prop_best: PropSimSummary,
    stress2x_pf: float,
    *,
    plateau_pass_rate: float | None = None,
    broker_parity: dict[str, Any] | None = None,
    regimes: dict[str, Any] | None = None,
    combined_is_wf_trades: int | None = None,
    is_strategytune: bool = False,
) -> dict[str, dict[str, Any]]:
    """Evaluate the exact Spec Section 7.3 per-split promotion gate matrix (G1-G7)."""
    if split not in ("IS", "WF", "OOS"):
        raise ValueError(f"Unknown split {split!r}; expected one of ('IS', 'WF', 'OOS')")

    # G1. Expectancy & PF
    pf = float(metrics.get("profit_factor", 0.0))
    pf_threshold = 1.30 if is_strategytune else (1.25 if split == "WF" else 1.40)
    by_grade = metrics.get("by_grade", {}) or {}
    aplus = by_grade.get("A+", {}) or {}
    aplus_trades = int(aplus.get("total_trades", 0))
    aplus_exp = float(aplus.get("expectancy_r", 0.0)) if aplus_trades > 0 else None
    aplus_ok = True if aplus_trades == 0 else (aplus_exp is not None and aplus_exp > 0.0)
    trades_ok = True if combined_is_wf_trades is None else (int(combined_is_wf_trades) >= 100)
    g1_pass = (pf >= pf_threshold) and aplus_ok and trades_ok
    g1_parts = [f"PF={_fmt_num(pf)}"]
    if aplus_exp is not None:
        g1_parts.append(f"A+ E[R]={_fmt_num(aplus_exp, 3)} (n={aplus_trades})")
    if combined_is_wf_trades is not None:
        g1_parts.append(f"IS+WF trades={int(combined_is_wf_trades)}")
    g1 = {
        "name": "Expectancy & PF",
        "status": "PASS" if g1_pass else "FAIL",
        "actual": _fmt_num(pf),
        "threshold": f"PF >= {pf_threshold:.2f}, A+ E[R] > 0, IS+WF >= 100",
        "detail": ", ".join(g1_parts),
    }

    # Multi-year detection so multi-year StrategyTune audits never suppress G2/G7
    by_year_map = None
    if isinstance(regimes, dict):
        by_year_map = regimes.get("year") or regimes.get("by_year")
    is_multi_year_regimes = isinstance(by_year_map, dict) and len(by_year_map) >= 2

    # G2. Deflated Sharpe Ratio
    dsr = float(metrics.get("deflated_sharpe_ratio", 0.0))
    if split == "IS" or (is_strategytune and not is_multi_year_regimes):
        g2_status = "DIAGNOSTIC"
    else:
        g2_status = "PASS" if dsr >= 0.95 else "FAIL"
    g2 = {
        "name": "Deflated Sharpe",
        "status": g2_status,
        "actual": _fmt_num(dsr, 3),
        "threshold": "DSR >= 0.95",
        "detail": (
            "Diagnostic only on IS / single-year StrategyTune"
            if g2_status == "DIAGNOSTIC"
            else f"DSR={_fmt_num(dsr, 3)}"
        ),
    }

    # G3. Parameter Plateau (FORBIDDEN unconditionally on Locked OOS)
    if split == "OOS":
        g3_status = "FORBIDDEN"
        g3_actual = "FORBIDDEN"
        g3_detail = "OOS lock: parameter sweeps forbidden on 2025-2026"
    elif is_strategytune or split == "WF" or plateau_pass_rate is None:
        g3_status = "N/A"
        g3_actual = "—" if plateau_pass_rate is None else _fmt_pct(plateau_pass_rate)
        g3_detail = "Evaluated on IS only" if (is_strategytune or split == "WF") else "Not computed"
    else:
        rate = float(plateau_pass_rate)
        g3_status = "PASS" if rate >= 0.75 else "FAIL"
        g3_actual = _fmt_pct(rate)
        g3_detail = f"plateau_pass_rate={_fmt_pct(rate)}"
    g3 = {
        "name": "Parameter Plateau",
        "status": g3_status,
        "actual": g3_actual,
        "threshold": ">= 75% cells PF >= 1.20",
        "detail": g3_detail,
    }

    # G4. Prop Monte Carlo
    g4 = {
        "name": "Prop Monte Carlo",
        "status": "PASS" if prop_best.passes_g4 else "FAIL",
        "actual": (
            f"Pass {_fmt_pct(prop_best.combined_pass_rate)} / "
            f"Blowup {_fmt_pct(prop_best.blowup_rate)} / "
            f"Funded {_fmt_pct(prop_best.funded_trailing_blowup_rate)}"
        ),
        "threshold": "Pass >= 85%, Blowup <= 15%, Funded < 15%",
        "detail": (
            f"Best risk={prop_best.risk_pct:.2f}%, 60d={_fmt_pct(prop_best.pass_rate_60d)}, "
            f"med_days={_fmt_num(prop_best.median_days_to_pass, 0)}"
        ),
    }

    # G5. Cost Stress (2x)
    s2_pf = float(stress2x_pf)
    g5 = {
        "name": "Cost Stress (2x)",
        "status": "PASS" if s2_pf >= 1.15 else "FAIL",
        "actual": _fmt_num(s2_pf),
        "threshold": "2x Stress PF >= 1.15",
        "detail": f"stress2x_pf={_fmt_num(s2_pf)}",
    }

    # G6. Broker Parity
    if (not is_strategytune and split == "IS") or broker_parity is None:
        g6_status = "N/A"
        g6_actual = "—"
        g6_detail = "N/A on IS" if (not is_strategytune and split == "IS") else "Parity data not provided"
    else:
        g6_ok, g6_detail = _evaluate_broker_parity(broker_parity)
        g6_status = "PASS" if g6_ok else "FAIL"
        g6_actual = "Match" if g6_ok else "Mismatch"
    g6 = {
        "name": "Broker Parity",
        "status": g6_status,
        "actual": g6_actual,
        "threshold": "+/-10% trades, both PF >= 1.30",
        "detail": g6_detail,
    }

    # G7. Regime Stability
    raw_share = regimes.get("max_year_r_share") if regimes is not None else None
    share = float(raw_share) if raw_share is not None else None
    if (is_strategytune or split == "WF") and not is_multi_year_regimes:
        g7_status = "ATTRIBUTION"
        g7_actual = _fmt_pct(share) if share is not None else "N/A"
        g7_detail = "Attribution only on single-year WF / StrategyTune"
    elif regimes is None:
        g7_status = "N/A"
        g7_actual = "—"
        g7_detail = "Regime attribution not provided"
    else:
        g7_ok = bool(regimes.get("passes_g7", False))
        g7_status = "PASS" if g7_ok else "FAIL"
        g7_actual = _fmt_pct(share) if share is not None else "N/A"
        g7_detail = f"max_year_r_share={g7_actual}"
    g7 = {
        "name": "Regime Stability",
        "status": g7_status,
        "actual": g7_actual,
        "threshold": "Multi-year max year <= 60% net R",
        "detail": g7_detail,
    }

    return {"G1": g1, "G2": g2, "G3": g3, "G4": g4, "G5": g5, "G6": g6, "G7": g7}


def _ordered_trades(trades: list[TradeRecord]) -> list[TradeRecord]:
    return sorted(trades, key=lambda t: (t.exit_ts_ms, t.entry_ts_ms, t.trade_id))


def _build_equity_figure(trades: list[TradeRecord]) -> go.Figure:
    ordered = _ordered_trades(trades)
    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.08,
        row_heights=[0.68, 0.32],
        subplot_titles=("Cumulative P&L ($) & Total R", "Drawdown ($)"),
    )
    if not ordered:
        fig.add_annotation(
            text="No trades in selected period",
            xref="paper",
            yref="paper",
            x=0.5,
            y=0.5,
            showarrow=False,
        )
    else:
        x_vals = [pd.Timestamp(t.exit_ts_ms, unit="ms", tz="UTC") for t in ordered]
        pnl = np.cumsum([float(t.pnl_usd) for t in ordered])
        peak = np.maximum.accumulate(np.maximum(0.0, pnl))
        dd = pnl - peak
        fig.add_trace(
            go.Scatter(
                x=x_vals,
                y=pnl,
                mode="lines+markers",
                name="Cumulative P&L ($)",
                line=dict(color="#2563eb", width=2),
                marker=dict(size=4),
            ),
            row=1,
            col=1,
        )
        fig.add_trace(
            go.Scatter(
                x=x_vals,
                y=dd,
                mode="lines",
                fill="tozeroy",
                name="Drawdown ($)",
                line=dict(color="#dc2626", width=1.5),
                fillcolor="rgba(220, 38, 38, 0.18)",
            ),
            row=2,
            col=1,
        )
    fig.update_layout(
        template="plotly_white",
        height=460,
        margin=dict(l=55, r=25, t=45, b=40),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
    )
    fig.update_yaxes(title_text="USD", row=1, col=1)
    fig.update_yaxes(title_text="USD", row=2, col=1)
    return fig


def _build_prop_figure(prop_summaries: list[PropSimSummary]) -> go.Figure:
    fig = go.Figure()
    if prop_summaries:
        labels = [f"{s.risk_pct:.2f}%" for s in prop_summaries]
        fig.add_trace(
            go.Bar(
                name="Combined Pass %",
                x=labels,
                y=[s.combined_pass_rate * 100.0 for s in prop_summaries],
                marker_color="#16a34a",
            )
        )
        fig.add_trace(
            go.Bar(
                name="Challenge Blowup %",
                x=labels,
                y=[s.blowup_rate * 100.0 for s in prop_summaries],
                marker_color="#dc2626",
            )
        )
        fig.add_trace(
            go.Bar(
                name="Funded 126d Trailing Blowup %",
                x=labels,
                y=[s.funded_trailing_blowup_rate * 100.0 for s in prop_summaries],
                marker_color="#f59e0b",
            )
        )
        fig.add_hline(y=85.0, line_dash="dash", line_color="#15803d", annotation_text="85% Pass Target")
        fig.add_hline(y=15.0, line_dash="dash", line_color="#b91c1c", annotation_text="15% Blowup Cap")
    fig.update_layout(
        title="Prop-Firm Monte Carlo Risk Sweep",
        barmode="group",
        template="plotly_white",
        height=360,
        margin=dict(l=55, r=25, t=55, b=40),
        yaxis_title="Probability (%)",
        yaxis_range=[0, 105],
        xaxis_title="Fixed Risk per 1R (% of Starting Balance)",
    )
    return fig


def _build_plateau_figure(plateau_df: pd.DataFrame) -> go.Figure | None:
    if plateau_df is None or plateau_df.empty:
        return None
    param_cols = [c for c in plateau_df.columns if c not in _PLATEAU_METRIC_COLS]
    if "profit_factor" not in plateau_df.columns or not param_cols:
        return None

    fig = go.Figure()
    if len(param_cols) >= 2:
        row_col, col_col = param_cols[0], param_cols[1]
        piv = plateau_df.pivot_table(
            index=row_col,
            columns=col_col,
            values="profit_factor",
            aggfunc="mean",
        )
        fig.add_trace(
            go.Heatmap(
                z=piv.to_numpy(dtype=float),
                x=[str(c) for c in piv.columns],
                y=[str(r) for r in piv.index],
                colorscale="RdYlGn",
                zmid=1.20,
                text=[[f"{v:.2f}" if math.isfinite(v) else "—" for v in row] for row in piv.to_numpy(dtype=float)],
                texttemplate="%{text}",
                colorbar=dict(title="PF"),
            )
        )
        fig.update_layout(
            title=f"Parameter Plateau Heatmap ({row_col} vs {col_col} — Profit Factor)",
            xaxis_title=col_col,
            yaxis_title=row_col,
        )
    else:
        col = param_cols[0]
        ordered = plateau_df.sort_values(col)
        fig.add_trace(
            go.Bar(
                x=[str(v) for v in ordered[col]],
                y=ordered["profit_factor"].to_numpy(dtype=float),
                marker_color="#2563eb",
            )
        )
        fig.add_hline(y=1.20, line_dash="dash", line_color="#16a34a", annotation_text="PF 1.20")
        fig.update_layout(
            title=f"Parameter Sensitivity ({col} — Profit Factor)",
            xaxis_title=col,
            yaxis_title="Profit Factor",
        )
    fig.update_layout(template="plotly_white", height=360, margin=dict(l=65, r=30, t=55, b=45))
    return fig


def _render_md_table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return "_No records._"
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")
    return "\n".join(lines)


def _render_html_table(headers: list[str], rows: list[list[str]], *, status_col: int | None = None) -> str:
    if not rows:
        return "<p class='muted'>No records.</p>"
    head_html = "".join(f"<th>{escape(h)}</th>" for h in headers)
    body_rows: list[str] = []
    for row in rows:
        cells: list[str] = []
        for idx, cell in enumerate(row):
            if status_col is not None and idx == status_col:
                cls = re.sub(r"[^a-z]+", "-", cell.lower()).strip("-")
                cells.append(f"<td><span class='badge badge-{escape(cls)}'>{escape(cell)}</span></td>")
            else:
                cells.append(f"<td>{escape(cell)}</td>")
        body_rows.append("<tr>" + "".join(cells) + "</tr>")
    return f"<table><thead><tr>{head_html}</tr></thead><tbody>{''.join(body_rows)}</tbody></table>"


def _subset_rows(mapping: dict[Any, dict[str, Any]]) -> list[list[str]]:
    rows: list[list[str]] = []
    for label, stats in mapping.items():
        rows.append(
            [
                str(label),
                str(int(stats.get("total_trades", 0))),
                _fmt_pct(stats.get("win_rate", 0.0)),
                _fmt_num(stats.get("profit_factor", 0.0)),
                _fmt_num(stats.get("expectancy_r", 0.0), 3),
                _fmt_num(stats.get("total_r", 0.0)),
                _fmt_num(stats.get("net_pnl_usd", 0.0)),
                str(int(stats.get("max_consec_losses", 0))),
            ]
        )
    return rows


def _regime_rows(mapping: dict[Any, dict[str, Any]]) -> list[list[str]]:
    rows: list[list[str]] = []
    for label, stats in mapping.items():
        rows.append(
            [
                str(label),
                str(int(stats.get("count", 0))),
                _fmt_pct(stats.get("win_rate", 0.0)),
                _fmt_num(stats.get("profit_factor", 0.0)),
                _fmt_num(stats.get("total_r", 0.0)),
                _fmt_num(stats.get("expectancy_r", 0.0), 3),
            ]
        )
    return rows


def generate_tearsheet(
    title: str,
    out_dir: Path,
    *,
    trades: list[TradeRecord],
    metrics: dict[str, Any],
    prop_summaries: list[PropSimSummary],
    regimes: dict[str, Any],
    gates: dict[str, dict[str, Any]],
    plateau_df: pd.DataFrame | None = None,
) -> tuple[Path, Path]:
    """Generate standalone interactive HTML and Markdown quant tear sheets."""
    target_dir = Path(out_dir)
    target_dir.mkdir(parents=True, exist_ok=True)
    slug = _slugify(title)
    html_path = target_dir / f"{slug}.html"
    md_path = target_dir / f"{slug}.md"

    # Prepare table rows
    gate_headers = ["Gate", "Name", "Status", "Actual", "Threshold", "Detail"]
    gate_rows = [
        [
            gid,
            str(g.get("name", "")),
            str(g.get("status", "")),
            str(g.get("actual", "")),
            str(g.get("threshold", "")),
            str(g.get("detail", "")),
        ]
        for gid, g in gates.items()
    ]

    subset_headers = ["Bucket", "Trades", "Win Rate", "PF", "E[R]", "Total R", "Net PnL ($)", "Max Loss Streak"]
    grade_rows = _subset_rows(metrics.get("by_grade", {}))
    session_rows = _subset_rows(metrics.get("by_session", {}))
    trade_num_rows = _subset_rows(metrics.get("by_trade_num", {}))

    prop_headers = [
        "Risk %",
        "P1 Pass",
        "P2 Pass (cond.)",
        "Combined Pass",
        "Blowup",
        "60d Pass",
        "Median Days",
        "Funded 126d Blowup",
        "Funded Med Return",
        "G4",
    ]
    prop_rows = [
        [
            f"{s.risk_pct:.2f}%",
            _fmt_pct(s.p1_pass_rate),
            _fmt_pct(s.p2_pass_rate),
            _fmt_pct(s.combined_pass_rate),
            _fmt_pct(s.blowup_rate),
            _fmt_pct(s.pass_rate_60d),
            _fmt_num(s.median_days_to_pass, 0),
            _fmt_pct(s.funded_trailing_blowup_rate),
            f"{_fmt_num(s.funded_median_return_pct)}%",
            "PASS" if s.passes_g4 else "FAIL",
        ]
        for s in prop_summaries
    ]

    kpi_items = [
        ("Trades", str(int(metrics.get("total_trades", len(trades))))),
        ("Win Rate", _fmt_pct(metrics.get("win_rate", 0.0))),
        ("Profit Factor", _fmt_num(metrics.get("profit_factor", 0.0))),
        ("Expectancy (R)", _fmt_num(metrics.get("expectancy_r", 0.0), 3)),
        ("Total R", _fmt_num(metrics.get("total_r", 0.0))),
        ("Net PnL ($)", _fmt_num(metrics.get("net_pnl_usd", 0.0))),
        ("Return %", f"{_fmt_num(metrics.get('return_pct', 0.0))}%"),
        ("Sharpe (Ann.)", _fmt_num(metrics.get("sharpe_annual", 0.0))),
        ("Sortino (Ann.)", _fmt_num(metrics.get("sortino_annual", 0.0))),
        ("Max DD %", f"{_fmt_num(metrics.get('max_dd_pct', 0.0))}%"),
        ("Calmar", _fmt_num(metrics.get("calmar", 0.0))),
        ("Ulcer Index", _fmt_num(metrics.get("ulcer_index", 0.0))),
        ("DSR", _fmt_num(metrics.get("deflated_sharpe_ratio", 0.0), 3)),
        ("Max Loss Streak", str(int(metrics.get("max_consec_losses", 0)))),
    ]

    regime_headers = ["Regime", "Trades", "Win Rate", "PF", "Total R", "E[R]"]
    regime_sections: list[tuple[str, list[list[str]]]] = []
    for key, label in (
        ("year", "By Calendar Year"),
        ("session_block", "By Session Block"),
        ("day_of_week", "By Day of Week"),
        ("grade", "By Setup Grade"),
        ("trade_num_in_day", "By Trade Number in Day"),
        ("atr_tercile", "By H1 ATR(14) Tercile"),
        ("h4_regime", "By H4 Trend / Range Regime"),
    ):
        if key in regimes and isinstance(regimes[key], dict) and regimes[key]:
            regime_sections.append((label, _regime_rows(regimes[key])))

    g7_label = str(gates.get("G7", {}).get("status", "N/A"))
    raw_max_share = regimes.get("max_year_r_share") if regimes is not None else None
    max_share_text = _fmt_pct(raw_max_share) if raw_max_share is not None else "N/A"

    # Markdown report
    md_parts = [
        f"# {title}",
        "",
        "## Headline Metrics",
        "",
        _render_md_table(["Metric", "Value"], [[k, v] for k, v in kpi_items]),
        "",
        "## Promotion Gate Scorecard (G1-G7)",
        "",
        _render_md_table(gate_headers, gate_rows),
        "",
        "## Separated Performance Breakdown",
        "",
        "### A+ (5/5) vs B (4/5)",
        "",
        _render_md_table(subset_headers, grade_rows),
        "",
        "### NY AM vs NY PM",
        "",
        _render_md_table(subset_headers, session_rows),
        "",
        "### Trade #1 vs Trade #2",
        "",
        _render_md_table(subset_headers, trade_num_rows),
        "",
        "## Prop-Firm Monte Carlo Risk Sweep",
        "",
        _render_md_table(prop_headers, prop_rows),
        "",
        "## Regime Attribution",
        "",
        f"- **Max Year R Share:** {max_share_text} (G7 Multi-Year Check: {g7_label})",
        "",
    ]
    for label, rows in regime_sections:
        md_parts.extend([f"### {label}", "", _render_md_table(regime_headers, rows), ""])

    if plateau_df is not None and not plateau_df.empty:
        p_headers = list(plateau_df.columns)
        p_rows = [
            [_fmt_num(v) if isinstance(v, (float, np.floating)) else str(v) for v in row]
            for row in plateau_df.itertuples(index=False, name=None)
        ]
        md_parts.extend(["## Parameter Plateau Grid", "", _render_md_table(p_headers, p_rows), ""])

    md_path.write_text("\n".join(md_parts), encoding="utf-8")

    # HTML report with Plotly charts
    eq_div = _build_equity_figure(trades).to_html(full_html=False, include_plotlyjs=False)
    prop_div = _build_prop_figure(prop_summaries).to_html(full_html=False, include_plotlyjs=False)
    plateau_fig = _build_plateau_figure(plateau_df) if plateau_df is not None else None
    plateau_div = (
        plateau_fig.to_html(full_html=False, include_plotlyjs=False)
        if plateau_fig is not None
        else ""
    )

    kpi_cards = "".join(
        f"<div class='kpi'><div class='kpi-label'>{escape(k)}</div><div class='kpi-value'>{escape(v)}</div></div>"
        for k, v in kpi_items
    )
    regime_html_blocks = "".join(
        f"<h3>{escape(label)}</h3>{_render_html_table(regime_headers, rows)}"
        for label, rows in regime_sections
    )
    plateau_html_block = ""
    if plateau_df is not None and not plateau_df.empty:
        p_headers = list(plateau_df.columns)
        p_rows = [
            [_fmt_num(v) if isinstance(v, (float, np.floating)) else str(v) for v in row]
            for row in plateau_df.itertuples(index=False, name=None)
        ]
        plateau_html_block = (
            "<section><h2>Parameter Plateau</h2>"
            f"{plateau_div}"
            f"{_render_html_table(p_headers, p_rows)}"
            "</section>"
        )

    html_doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>{escape(title)} — Quant Tear Sheet</title>
  <script src="https://cdn.plot.ly/plotly-2.35.2.min.js"></script>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; margin: 0; padding: 24px 32px; background: #f8fafc; color: #0f172a; line-height: 1.45; }}
    h1 {{ margin: 0 0 8px 0; font-size: 1.75rem; }}
    h2 {{ margin: 28px 0 12px 0; font-size: 1.25rem; border-bottom: 1px solid #cbd5e1; padding-bottom: 4px; }}
    h3 {{ margin: 18px 0 8px 0; font-size: 1.02rem; color: #334155; }}
    section {{ background: #ffffff; border: 1px solid #e2e8f0; border-radius: 8px; padding: 16px 20px; margin-bottom: 18px; }}
    .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 10px; }}
    .kpi {{ background: #f1f5f9; border-radius: 6px; padding: 10px 12px; }}
    .kpi-label {{ font-size: 0.78rem; color: #475569; text-transform: uppercase; letter-spacing: 0.03em; }}
    .kpi-value {{ font-size: 1.15rem; font-weight: 600; margin-top: 2px; }}
    table {{ width: 100%; border-collapse: collapse; margin: 8px 0 12px 0; font-size: 0.88rem; }}
    th, td {{ border: 1px solid #e2e8f0; padding: 7px 10px; text-align: left; }}
    th {{ background: #f1f5f9; font-weight: 600; }}
    tr:nth-child(even) td {{ background: #f8fafc; }}
    .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 0.78rem; font-weight: 600; }}
    .badge-pass {{ background: #dcfce7; color: #166534; }}
    .badge-fail {{ background: #fee2e2; color: #991b1b; }}
    .badge-forbidden {{ background: #450a0a; color: #fef2f2; }}
    .badge-diagnostic, .badge-attribution {{ background: #dbeafe; color: #1e40af; }}
    .badge-n-a {{ background: #e2e8f0; color: #475569; }}
    .muted {{ color: #64748b; font-size: 0.9rem; }}
  </style>
</head>
<body>
  <header>
    <h1>{escape(title)}</h1>
    <p class="muted">NY AMDX + Quarterly Theory — Quant Validation Tear Sheet</p>
  </header>
  <section>
    <h2>Headline Metrics</h2>
    <div class="kpi-grid">{kpi_cards}</div>
  </section>
  <section>
    <h2>Promotion Gate Scorecard (G1–G7)</h2>
    {_render_html_table(gate_headers, gate_rows, status_col=2)}
  </section>
  <section>
    <h2>Equity &amp; Drawdown Curve</h2>
    {eq_div}
  </section>
  <section>
    <h2>Separated Performance Breakdown</h2>
    <h3>A+ (5/5) vs B (4/5)</h3>
    {_render_html_table(subset_headers, grade_rows)}
    <h3>NY AM vs NY PM</h3>
    {_render_html_table(subset_headers, session_rows)}
    <h3>Trade #1 vs Trade #2</h3>
    {_render_html_table(subset_headers, trade_num_rows)}
  </section>
  <section>
    <h2>Prop-Firm Monte Carlo Risk Sweep</h2>
    {prop_div}
    {_render_html_table(prop_headers, prop_rows, status_col=9)}
  </section>
  <section>
    <h2>Regime Attribution</h2>
    <p><strong>Max Year R Share:</strong> {escape(max_share_text)}
       (G7 Multi-Year Check: <strong>{escape(g7_label)}</strong>)</p>
    {regime_html_blocks}
  </section>
  {plateau_html_block}
</body>
</html>
"""
    html_path.write_text(html_doc, encoding="utf-8")
    return html_path, md_path
