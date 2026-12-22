"""StrategyTune trade history and chart data fixture importers."""

from collections import defaultdict
import json
from pathlib import Path
from typing import Any

import pandas as pd

from quant_lab.engine.data_loader import normalize_bars_df, parse_timestamps_to_ms
from quant_lab.engine.sessions import _classify_session_block, get_us_eastern_offset
from quant_lab.strategies.base import ExitReason, Side, TradeRecord, TradeSessionBlock

_EOD_FLAT_MIN_NY = 15 * 60 + 59


def _ny_clock(ts_ms: int) -> tuple[int, int, TradeSessionBlock]:
    """Derive qt_day_id, NY minute-of-day, and TradeSessionBlock via sessions.py clock."""
    ts_sec = ts_ms // 1000
    offset = get_us_eastern_offset(ts_sec)
    ny_sec = ts_sec + offset * 3600
    ny_sec_in_day = ny_sec % 86400
    ny_min_of_day = ny_sec_in_day // 60
    qt_day_id = (ny_sec + 21600) // 86400
    raw_block = _classify_session_block(ny_min_of_day)
    trade_block: TradeSessionBlock = (
        raw_block if raw_block in ("NY_AM", "NY_PM") else "OTHER"
    )
    return qt_day_id, ny_min_of_day, trade_block


def _infer_exit_reason(
    final_row: dict[str, Any],
    pnl_usd: float,
    exit_ny_min: int,
) -> ExitReason:
    raw_reason = str(final_row.get("exitReason") or "").strip().lower()
    if raw_reason == "stop-loss/take-profit":
        return "TP" if pnl_usd > 0.0 else "SL"
    if raw_reason == "market" and exit_ny_min >= _EOD_FLAT_MIN_NY:
        return "EOD_FLAT"
    return "MANUAL"


def import_strategytune_trades(
    json_path: Path,
    starting_balance: float,
    risk_pct_per_1r: float | None = None,
) -> list[TradeRecord]:
    """Import StrategyTune get_session_trades JSON into round-trip TradeRecord objects."""
    payload = json.loads(Path(json_path).read_text(encoding="utf-8"))
    rows = payload["trades"] if isinstance(payload, dict) else payload

    grouped: dict[Any, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        status = str(row.get("status") or "").strip().lower()
        if status == "open" or row.get("closeTimestamp") is None:
            continue
        fill_id = row.get("openingFillId")
        key = fill_id if fill_id is not None else (row["openTimestamp"], row["side"])
        grouped[key].append(row)

    prepared: list[tuple[int, int, str, dict[str, Any], list[dict[str, Any]]]] = []
    for fill_key, group in grouped.items():
        entry_ts_ms = int(min(int(r["openTimestamp"]) for r in group))
        sort_id = int(fill_key) if isinstance(fill_key, int) else 0
        prepared.append((entry_ts_ms, sort_id, str(fill_key), group[0], group))
    prepared.sort(key=lambda item: (item[0], item[1], item[2]))

    day_counts: dict[int, int] = defaultdict(int)
    records: list[TradeRecord] = []

    for entry_ts_ms, _, fill_label, first_row, group in prepared:
        side: Side = "Long" if str(first_row["side"]).strip().lower() == "long" else "Short"
        exit_ts_ms = int(max(int(r["closeTimestamp"]) for r in group))
        total_qty = sum(float(r["quantity"]) for r in group)
        if total_qty > 0.0:
            entry_price = sum(float(r["openPrice"]) * float(r["quantity"]) for r in group) / total_qty
            exit_price = sum(float(r["closePrice"]) * float(r["quantity"]) for r in group) / total_qty
        else:
            entry_price = float(first_row["openPrice"])
            exit_price = float(first_row["closePrice"])

        pnl_usd = sum(float(r["pnl"]) for r in group)
        raw_sl = first_row.get("stopLossAtEntry")
        raw_tp = first_row.get("takeProfitAtEntry")
        sl_price = float(raw_sl) if raw_sl is not None else 0.0
        tp_price = float(raw_tp) if raw_tp is not None else 0.0
        sl_points = abs(entry_price - sl_price) if raw_sl is not None else 0.0
        target_rr = (
            abs(tp_price - entry_price) / sl_points
            if raw_tp is not None and sl_points > 0.0
            else 0.0
        )

        if risk_pct_per_1r is not None:
            risk_usd = starting_balance * (risk_pct_per_1r / 100.0)
        else:
            risk_usd = sl_points * total_qty
        realized_r = pnl_usd / risk_usd if risk_usd > 0.0 else 0.0

        qt_day_id, _, session_block = _ny_clock(entry_ts_ms)
        _, exit_ny_min, _ = _ny_clock(exit_ts_ms)
        day_counts[qt_day_id] += 1
        trade_num_in_day = day_counts[qt_day_id]

        final_row = max(group, key=lambda r: int(r["closeTimestamp"]))
        exit_reason = _infer_exit_reason(final_row, pnl_usd, exit_ny_min)

        records.append(
            TradeRecord(
                trade_id=f"ST_{fill_label}",
                side=side,
                grade="MANUAL",
                session_block=session_block,
                trade_num_in_day=trade_num_in_day,
                entry_ts_ms=entry_ts_ms,
                exit_ts_ms=exit_ts_ms,
                qt_day_id=qt_day_id,
                entry_price=entry_price,
                exit_price=exit_price,
                sl_price=sl_price,
                tp_price=tp_price,
                sl_points=sl_points,
                target_rr=target_rr,
                risk_usd=risk_usd,
                pnl_usd=pnl_usd,
                realized_r=realized_r,
                exit_reason=exit_reason,
            )
        )

    return records


def _pick_first_key(row: dict[str, Any], candidates: tuple[str, ...]) -> Any:
    for key in candidates:
        if key in row:
            return row[key]
    return None


def load_chart_data_fixture(json_path: Path) -> pd.DataFrame:
    """Parse StrategyTune get_chart_data or exported bar JSON into canonical OHLCV DataFrame."""
    payload = json.loads(Path(json_path).read_text(encoding="utf-8"))
    if isinstance(payload, list):
        raw_bars = payload
    elif isinstance(payload, dict):
        for key in ("bars", "candles", "data", "ohlcv"):
            if key in payload and isinstance(payload[key], list):
                raw_bars = payload[key]
                break
        else:
            raise ValueError(
                f"Unsupported chart fixture JSON shape in {json_path}; expected list or bars/candles/data/ohlcv key"
            )
    else:
        raise ValueError(f"Unsupported chart fixture JSON type in {json_path}")

    if not raw_bars:
        return normalize_bars_df(pd.DataFrame())

    ts_values = []
    opens = []
    highs = []
    lows = []
    closes = []
    volumes = []
    for bar in raw_bars:
        ts_val = _pick_first_key(bar, ("ts_ms", "timestamp", "time", "t", "date"))
        if ts_val is None:
            raise ValueError(f"Chart fixture bar missing timestamp key: {bar}")
        ts_values.append(ts_val)
        opens.append(_pick_first_key(bar, ("open", "o")))
        highs.append(_pick_first_key(bar, ("high", "h")))
        lows.append(_pick_first_key(bar, ("low", "l")))
        closes.append(_pick_first_key(bar, ("close", "c")))
        vol_val = _pick_first_key(bar, ("volume", "vol", "v"))
        volumes.append(0.0 if vol_val is None else vol_val)

    df = pd.DataFrame(
        {
            "ts_ms": parse_timestamps_to_ms(pd.Series(ts_values)),
            "open": opens,
            "high": highs,
            "low": lows,
            "close": closes,
            "volume": volumes,
        }
    )
    return normalize_bars_df(df)
