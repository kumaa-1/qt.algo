"""Two-tier cross-engine parity verification: Python simulator vs StrategyTune fills."""

import math
from typing import Any

from quant_lab.strategies.base import Side, SignalEvent, TradeRecord


def infer_trade_grade(
    trade: TradeRecord,
    *,
    starting_balance: float = 100_000.0,
    base_risk_pct: float = 0.5,
    b_setup_risk_mult: float = 0.5,
) -> str:
    """Return explicit trade grade or infer A+/B from risk_usd tier."""
    if trade.grade in ("A+", "B"):
        return trade.grade
    if trade.risk_usd <= 0.0:
        return "UNKNOWN"
    base_risk_usd = float(starting_balance) * (float(base_risk_pct) / 100.0)
    b_risk_usd = base_risk_usd * float(b_setup_risk_mult)
    midpoint = 0.5 * (base_risk_usd + b_risk_usd)
    return "A+" if float(trade.risk_usd) >= midpoint else "B"


def _signed_distance(target_price: float, entry_price: float, side: Side) -> float:
    return (target_price - entry_price) if side == "Long" else (entry_price - target_price)


def _check_borderline_rr_shift(
    sig: SignalEvent,
    trade: TradeRecord,
    *,
    min_rr: float,
    tol_pts: float,
    max_borderline_entry_diff_pts: float,
) -> dict[str, Any] | None:
    """Verify whether a TP discrepancy is consistent with a small live-tick entry crossing min_rr.

    Note: `SignalEvent` carries only the selected target rather than the full HTF candidate
    ladder, so next-target optimality cannot be independently proven from `SignalEvent` alone.
    """
    entry_diff = abs(float(trade.entry_price) - float(sig.expected_entry_price))
    if entry_diff <= 0.0 or entry_diff > max_borderline_entry_diff_pts:
        return None

    st_sl_dist = _signed_distance(float(trade.entry_price), float(trade.sl_price), sig.side)
    py_sl_dist = float(sig.sl_points)
    if st_sl_dist <= 0.0 or py_sl_dist <= 0.0:
        return None

    py_tp_dist_at_py = _signed_distance(float(sig.tp_price), float(sig.expected_entry_price), sig.side)
    py_tp_dist_at_st = _signed_distance(float(sig.tp_price), float(trade.entry_price), sig.side)
    st_tp_dist_at_st = _signed_distance(float(trade.tp_price), float(trade.entry_price), sig.side)
    st_tp_dist_at_py = _signed_distance(
        float(trade.tp_price), float(sig.expected_entry_price), sig.side
    )

    py_tp_rr_at_py = py_tp_dist_at_py / py_sl_dist
    py_tp_rr_at_st = py_tp_dist_at_st / st_sl_dist
    st_tp_rr_at_st = st_tp_dist_at_st / st_sl_dist
    st_tp_rr_at_py = st_tp_dist_at_py / py_sl_dist

    py_to_st_tp_advance = _signed_distance(float(trade.tp_price), float(sig.tp_price), sig.side)
    shifted_further = (
        py_to_st_tp_advance > tol_pts
        and py_tp_rr_at_py >= min_rr
        and py_tp_rr_at_st < min_rr <= st_tp_rr_at_st
    )
    shifted_closer = (
        py_to_st_tp_advance < -tol_pts
        and st_tp_rr_at_py < min_rr <= st_tp_rr_at_st
    )
    if not (shifted_further or shifted_closer):
        return None

    return {
        "trade_id": trade.trade_id,
        "entry_ts_ms": trade.entry_ts_ms,
        "side": sig.side,
        "py_expected_entry": float(sig.expected_entry_price),
        "st_entry": float(trade.entry_price),
        "entry_diff_pts": entry_diff,
        "py_tp": float(sig.tp_price),
        "st_tp": float(trade.tp_price),
        "tp_diff_pts": abs(float(trade.tp_price) - float(sig.tp_price)),
        "py_tp_rr_at_py_entry": float(py_tp_rr_at_py),
        "py_tp_rr_at_st_entry": float(py_tp_rr_at_st),
        "st_tp_rr_at_st_entry": float(st_tp_rr_at_st),
        "st_tp_rr_at_py_entry": float(st_tp_rr_at_py),
        "direction": "further" if shifted_further else "closer",
    }


def _profit_factor_and_win_rate(trades: list[TradeRecord]) -> tuple[float, float, float]:
    if not trades:
        return 0.0, 0.0, 0.0
    wins = sum(1 for t in trades if t.pnl_usd > 0.0)
    gross_profit = sum(float(t.pnl_usd) for t in trades if t.pnl_usd > 0.0)
    gross_loss = abs(sum(float(t.pnl_usd) for t in trades if t.pnl_usd < 0.0))
    if gross_loss > 0.0:
        pf = float(gross_profit / gross_loss)
    elif gross_profit > 0.0:
        pf = math.inf
    else:
        pf = 0.0
    net_pnl = float(sum(float(t.pnl_usd) for t in trades))
    return pf, float(wins / len(trades)), net_pnl


def check_tier1_logic_parity(
    py_signals: list[SignalEvent],
    st_trades: list[TradeRecord],
    *,
    tol_pts: float = 0.2,
    tol_ms: int = 900_000,
    bar_interval_ms: int = 900_000,
    min_rr: float = 3.0,
    starting_balance: float = 100_000.0,
    base_risk_pct: float = 0.5,
    b_setup_risk_mult: float = 0.5,
    allow_next_target_on_borderline_rr: bool = True,
    max_borderline_entry_diff_pts: float = 5.0,
) -> dict[str, Any]:
    """Verify exact Tier-1 logic parity between Python SignalEvents and StrategyTune trades.

    Matches Python signal execution timestamps (`sig.ts_ms + bar_interval_ms`) against
    StrategyTune `entry_ts_ms` within `tol_ms` using closest-distance 1-to-1 matching.
    Verifies exact count, side, grade (inferred from `risk_usd` when `grade == "MANUAL"`),
    and SL/TP prices within `tol_pts`. When `allow_next_target_on_borderline_rr=True`,
    a TP difference consistent with a small live-tick entry offset (`<= max_borderline_entry_diff_pts`)
    crossing the `min_rr` threshold is recorded in `borderline_rr_tp_shifts` rather than failing
    parity. Because `SignalEvent` carries only the chosen target and not the full HTF candidate
    ladder, next-target optimality cannot be independently proven from `SignalEvent` alone.
    """
    if tol_pts < 0.0:
        raise ValueError(f"tol_pts must be >= 0, got {tol_pts}")
    if tol_ms < 0:
        raise ValueError(f"tol_ms must be >= 0, got {tol_ms}")
    if max_borderline_entry_diff_pts < 0.0:
        raise ValueError(
            f"max_borderline_entry_diff_pts must be >= 0, got {max_borderline_entry_diff_pts}"
        )

    mismatches: list[str] = []
    count_py = len(py_signals)
    count_st = len(st_trades)
    if count_py != count_st:
        mismatches.append(f"Signal count mismatch: py={count_py}, st={count_st}")

    # Greedy closest-timestamp 1-to-1 matching within tol_ms
    candidates: list[tuple[int, int, int]] = []
    for py_idx, sig in enumerate(py_signals):
        sig_fill_ts = int(sig.ts_ms) + int(bar_interval_ms)
        for st_idx, trade in enumerate(st_trades):
            diff_ms = abs(sig_fill_ts - int(trade.entry_ts_ms))
            if diff_ms <= tol_ms:
                candidates.append((diff_ms, py_idx, st_idx))
    candidates.sort(key=lambda item: (item[0], item[1], item[2]))

    matched_py: set[int] = set()
    matched_st: set[int] = set()
    matched_pairs: list[tuple[int, int, int]] = []
    for diff_ms, py_idx, st_idx in candidates:
        if py_idx in matched_py or st_idx in matched_st:
            continue
        matched_py.add(py_idx)
        matched_st.add(st_idx)
        matched_pairs.append((py_idx, st_idx, diff_ms))
    matched_pairs.sort(key=lambda item: (py_signals[item[0]].ts_ms, item[0]))

    unmatched_py = [i for i in range(count_py) if i not in matched_py]
    unmatched_st = [i for i in range(count_st) if i not in matched_st]
    for py_idx in unmatched_py:
        sig = py_signals[py_idx]
        mismatches.append(
            f"Unmatched Python signal idx={py_idx} fill_ts={int(sig.ts_ms) + int(bar_interval_ms)} "
            f"side={sig.side} grade={sig.grade}"
        )
    for st_idx in unmatched_st:
        trade = st_trades[st_idx]
        mismatches.append(
            f"Unmatched StrategyTune trade {trade.trade_id} entry_ts={trade.entry_ts_ms} "
            f"side={trade.side}"
        )

    pairs_report: list[dict[str, Any]] = []
    borderline_shifts: list[dict[str, Any]] = []
    max_ts_diff_ms = 0
    max_sl_diff_pts = 0.0
    max_tp_diff_pts = 0.0
    exact_tp_count = 0

    for py_idx, st_idx, ts_diff_ms in matched_pairs:
        sig = py_signals[py_idx]
        trade = st_trades[st_idx]
        max_ts_diff_ms = max(max_ts_diff_ms, ts_diff_ms)

        st_grade = infer_trade_grade(
            trade,
            starting_balance=starting_balance,
            base_risk_pct=base_risk_pct,
            b_setup_risk_mult=b_setup_risk_mult,
        )
        sl_diff = abs(float(sig.sl_price) - float(trade.sl_price))
        tp_diff = abs(float(sig.tp_price) - float(trade.tp_price))
        max_sl_diff_pts = max(max_sl_diff_pts, sl_diff)
        max_tp_diff_pts = max(max_tp_diff_pts, tp_diff)

        pair_ok = True
        if sig.side != trade.side:
            pair_ok = False
            mismatches.append(
                f"Side mismatch on {trade.trade_id}: py={sig.side}, st={trade.side}"
            )
        if sig.grade != st_grade:
            pair_ok = False
            mismatches.append(
                f"Grade mismatch on {trade.trade_id}: py={sig.grade}, st={st_grade} "
                f"(risk_usd={trade.risk_usd:.2f})"
            )
        if sl_diff > tol_pts:
            pair_ok = False
            mismatches.append(
                f"SL mismatch on {trade.trade_id}: py={sig.sl_price:.2f}, st={trade.sl_price:.2f} "
                f"(diff={sl_diff:.2f} > tol={tol_pts:.2f})"
            )

        tp_status = "EXACT"
        if tp_diff <= tol_pts:
            exact_tp_count += 1
        else:
            shift_info = (
                _check_borderline_rr_shift(
                    sig,
                    trade,
                    min_rr=min_rr,
                    tol_pts=tol_pts,
                    max_borderline_entry_diff_pts=max_borderline_entry_diff_pts,
                )
                if (allow_next_target_on_borderline_rr and sig.side == trade.side)
                else None
            )
            if shift_info is not None:
                tp_status = "BORDERLINE_RR_SHIFT"
                borderline_shifts.append(shift_info)
            else:
                pair_ok = False
                tp_status = "MISMATCH"
                mismatches.append(
                    f"TP mismatch on {trade.trade_id}: py={sig.tp_price:.2f}, st={trade.tp_price:.2f} "
                    f"(diff={tp_diff:.2f} > tol={tol_pts:.2f}, py_en={sig.expected_entry_price:.2f}, "
                    f"st_en={trade.entry_price:.2f})"
                )

        pairs_report.append(
            {
                "trade_id": trade.trade_id,
                "py_fill_ts_ms": int(sig.ts_ms) + int(bar_interval_ms),
                "st_entry_ts_ms": int(trade.entry_ts_ms),
                "ts_diff_ms": ts_diff_ms,
                "py_side": sig.side,
                "st_side": trade.side,
                "py_grade": sig.grade,
                "st_grade": st_grade,
                "py_entry": float(sig.expected_entry_price),
                "st_entry": float(trade.entry_price),
                "py_sl": float(sig.sl_price),
                "st_sl": float(trade.sl_price),
                "sl_diff_pts": sl_diff,
                "py_tp": float(sig.tp_price),
                "st_tp": float(trade.tp_price),
                "tp_diff_pts": tp_diff,
                "tp_status": tp_status,
                "matched": pair_ok,
            }
        )

    return {
        "passed": len(mismatches) == 0,
        "count_py": count_py,
        "count_st": count_st,
        "matched_count": len(matched_pairs),
        "unmatched_py": unmatched_py,
        "unmatched_st": unmatched_st,
        "max_ts_diff_ms": max_ts_diff_ms,
        "max_sl_diff_pts": max_sl_diff_pts,
        "max_tp_diff_pts": max_tp_diff_pts,
        "exact_tp_count": exact_tp_count,
        "borderline_rr_tp_shifts": borderline_shifts,
        "pairs": pairs_report,
        "mismatches": mismatches,
    }


def check_tier2_live_feed_parity(
    py_trades: list[TradeRecord],
    st_trades: list[TradeRecord],
    *,
    max_count_diff_pct: float = 0.15,
    max_grade_diff_pct: float = 0.10,
    max_pf_diff: float = 0.25,
    starting_balance: float = 100_000.0,
    base_risk_pct: float = 0.5,
    b_setup_risk_mult: float = 0.5,
) -> dict[str, Any]:
    """Verify Tier-2 full-year live-feed parity between Python trades and StrategyTune fills.

    Enforces:
    - Trade count within `±max_count_diff_pct` (default 15%) of StrategyTune trade count
    - `A+` setup share within `±max_grade_diff_pct` (default 10 percentage points)
    - Profit factor within `±max_pf_diff` (default 0.25)
    """
    mismatches: list[str] = []
    py_count = len(py_trades)
    st_count = len(st_trades)

    if st_count == 0:
        count_diff_pct = 0.0 if py_count == 0 else math.inf
    else:
        count_diff_pct = abs(py_count - st_count) / float(st_count)

    py_grades = [
        infer_trade_grade(
            t,
            starting_balance=starting_balance,
            base_risk_pct=base_risk_pct,
            b_setup_risk_mult=b_setup_risk_mult,
        )
        for t in py_trades
    ]
    st_grades = [
        infer_trade_grade(
            t,
            starting_balance=starting_balance,
            base_risk_pct=base_risk_pct,
            b_setup_risk_mult=b_setup_risk_mult,
        )
        for t in st_trades
    ]
    py_aplus_count = sum(1 for g in py_grades if g == "A+")
    py_b_count = sum(1 for g in py_grades if g == "B")
    st_aplus_count = sum(1 for g in st_grades if g == "A+")
    st_b_count = sum(1 for g in st_grades if g == "B")

    py_aplus_share = (py_aplus_count / float(py_count)) if py_count > 0 else 0.0
    st_aplus_share = (st_aplus_count / float(st_count)) if st_count > 0 else 0.0
    grade_diff_pct = abs(py_aplus_share - st_aplus_share)

    py_pf, py_win_rate, py_net_pnl = _profit_factor_and_win_rate(py_trades)
    st_pf, st_win_rate, st_net_pnl = _profit_factor_and_win_rate(st_trades)

    if math.isfinite(py_pf) and math.isfinite(st_pf):
        pf_diff = abs(py_pf - st_pf)
    elif py_pf == st_pf:
        pf_diff = 0.0
    else:
        pf_diff = math.inf

    if count_diff_pct > max_count_diff_pct:
        mismatches.append(
            f"Trade count divergence: py={py_count}, st={st_count} "
            f"(diff={count_diff_pct * 100.0:.2f}% > {max_count_diff_pct * 100.0:.1f}%)"
        )
    if grade_diff_pct > max_grade_diff_pct:
        mismatches.append(
            f"Grade mix divergence: py A+={py_aplus_share * 100.0:.2f}%, "
            f"st A+={st_aplus_share * 100.0:.2f}% "
            f"(diff={grade_diff_pct * 100.0:.2f}% > {max_grade_diff_pct * 100.0:.1f}%)"
        )
    if pf_diff > max_pf_diff:
        mismatches.append(
            f"PF divergence: py={py_pf:.3f}, st={st_pf:.3f} "
            f"(diff={pf_diff:.3f} > {max_pf_diff:.2f})"
        )

    return {
        "passed": len(mismatches) == 0,
        "py_count": py_count,
        "st_count": st_count,
        "count_diff_pct": float(count_diff_pct),
        "py_aplus_count": py_aplus_count,
        "py_b_count": py_b_count,
        "py_aplus_share": float(py_aplus_share),
        "st_aplus_count": st_aplus_count,
        "st_b_count": st_b_count,
        "st_aplus_share": float(st_aplus_share),
        "grade_diff_pct": float(grade_diff_pct),
        "py_pf": float(py_pf),
        "st_pf": float(st_pf),
        "pf_diff": float(pf_diff),
        "py_win_rate": float(py_win_rate),
        "st_win_rate": float(st_win_rate),
        "py_net_pnl_usd": float(py_net_pnl),
        "st_net_pnl_usd": float(st_net_pnl),
        "max_count_diff_pct": float(max_count_diff_pct),
        "max_grade_diff_pct": float(max_grade_diff_pct),
        "max_pf_diff": float(max_pf_diff),
        "mismatches": mismatches,
    }
