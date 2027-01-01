"""Stage local Non-US equity index M15 bars (STOXX50, FTSE100, NK225) with strict < 2024-01-01 IS seal.

Decodes lossless base-36 delta-encoded IC Markets M15 chunks exported via
StrategyTune ``run_code`` (``c00..c94`` customStats at 250 chars/key plus
``console.log`` overflow at 1500 chars/line, with ``count``, ``payload_len``,
and ``close_sum`` checksums).

IS/WF/OOS guardrail: bars are strictly filtered to ``ts_ms < date_to_utc_ms("2024-01-01")``
before touching disk so 2024 Walk-Forward and 2025-2026 Locked OOS remain untouched.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

import pandas as pd

_SCRIPT_DIR = Path(__file__).resolve().parent
_PKG_ROOT = _SCRIPT_DIR.parent
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from quant_lab.engine.data_loader import normalize_bars_df, validate_bar_quality
from quant_lab.engine.sessions import date_to_utc_ms

_BAR_MS = 900_000  # M15 = 15 minutes
_DAY_MS = 86_400_000

IS_CUTOFF_MS: int = date_to_utc_ms("2024-01-01")  # 1704067200000
BASE_MS: int = date_to_utc_ms("2019-12-31")  # 1577750400000

SYMBOL_SPECS: dict[str, dict[str, object]] = {
    "STOXX50": {
        "ticker": "Euro Stoxx 50",
        "price_scale": 100.0,
        "out_parquet": "bars_15m_stoxx50.parquet",
    },
    "FTSE100": {
        "ticker": "FTSE 100",
        "price_scale": 100.0,
        "out_parquet": "bars_15m_ftse100.parquet",
    },
    "NK225": {
        "ticker": "Nikkei 225",
        "price_scale": 100.0,
        "out_parquet": "bars_15m_nikkei225.parquet",
    },
}


def make_exporter_ts(
    price_scale: int = 100,
    cutoff_ms: int = IS_CUTOFF_MS,
    base_ms: int = BASE_MS,
) -> str:
    """Return StrategyTune ``run_code`` TypeScript exporter for delta-encoded M15 bars."""
    if price_scale <= 0:
        raise ValueError(f"price_scale must be positive (got {price_scale})")
    if cutoff_ms <= base_ms:
        raise ValueError(f"cutoff_ms ({cutoff_ms}) must exceed base_ms ({base_ms})")

    return f"""export default class implements Script {{
  private prevIdx = -1;
  private prevC = 0;
  private count = 0;
  private closeSum = 0;
  private recs: string[] = [];
  private baseMs = {base_ms};
  private startMs = 0;
  private endMs = 0;

  onInit(ctx: InitContext) {{
    this.startMs = ctx.run.start;
    this.endMs = Math.min(ctx.run.end, {cutoff_ms}); // Hard < 2024-01-01 IS seal
  }}

  private pushBar(t: number, o: number, h: number, l: number, c: number, v: number) {{
    if (t < this.startMs || t >= this.endMs) return;
    const idx = Math.round((t - this.baseMs) / 900000);
    if (idx === this.prevIdx) return;
    const oi = Math.round(o * {price_scale});
    const hi = Math.round(h * {price_scale});
    const li = Math.round(l * {price_scale});
    const ci = Math.round(c * {price_scale});
    const vi = Math.round(v);
    let rec: string;
    if (this.count === 0) {{
      rec = `${{idx}},${{oi}},${{hi - oi}},${{oi - li}},${{ci - oi}},${{vi}}`;
    }} else {{
      const dt = idx - this.prevIdx;
      const dtS = dt === 1 ? "" : dt.toString(36);
      rec = `${{dtS}},${{(oi - this.prevC).toString(36)}},${{(hi - oi).toString(36)}},${{(oi - li).toString(36)}},${{(ci - oi).toString(36)}},${{vi === 0 ? "" : vi.toString(36)}}`;
    }}
    this.prevIdx = idx;
    this.prevC = ci;
    this.count += 1;
    this.closeSum += ci;
    this.recs.push(rec);
  }}

  onUpdate(ctx: Context) {{
    if (ctx.isNewBar && ctx.bars.count > 1) {{
      this.pushBar(ctx.bars.time(1), ctx.bars.open(1), ctx.bars.high(1), ctx.bars.low(1), ctx.bars.close(1), ctx.bars.volume(1));
    }}
  }}

  onFinish(ctx: Context) {{
    this.pushBar(ctx.bar.time, ctx.bar.open, ctx.bar.high, ctx.bar.low, ctx.bar.close, ctx.bar.volume);
    const payload = this.recs.join(";");
    const csLimit = 95 * 250;
    const csPart = payload.slice(0, csLimit);
    const logPart = payload.slice(csLimit);
    const nCs = Math.ceil(csPart.length / 250);
    for (let i = 0; i < nCs; i++) {{
      const k = i < 10 ? `c0${{i}}` : `c${{i}}`;
      ctx.stats.custom.set(k, csPart.slice(i * 250, (i + 1) * 250));
    }}
    const lineSz = 1500;
    const nLog = Math.ceil(logPart.length / lineSz);
    for (let i = 0; i < nLog; i++) {{
      console.log(`${{i}}|${{logPart.slice(i * lineSz, (i + 1) * lineSz)}}`);
    }}
    ctx.stats.custom.set("count", this.count);
    ctx.stats.custom.set("n_cs", nCs);
    ctx.stats.custom.set("n_log", nLog);
    ctx.stats.custom.set("payload_len", payload.length);
    ctx.stats.custom.set("close_sum", this.closeSum);
  }}
}}"""


def _validate_symbol(symbol: str) -> dict[str, object]:
    if symbol not in SYMBOL_SPECS:
        raise ValueError(f"Unknown symbol: {symbol!r} (expected one of {sorted(SYMBOL_SPECS)})")
    return SYMBOL_SPECS[symbol]


def build_chunk_manifest(symbol: str, chunk_days: int = 90) -> list[dict[str, object]]:
    """Build contiguous IC Markets M15 query windows covering 2019-12-31..2024-01-01."""
    spec = _validate_symbol(symbol)
    if chunk_days <= 0:
        raise ValueError(f"chunk_days must be positive (got {chunk_days})")

    step_ms = chunk_days * _DAY_MS
    windows: list[tuple[int, int]] = []
    cur = BASE_MS
    while cur < IS_CUTOFF_MS:
        nxt = min(cur + step_ms, IS_CUTOFF_MS)
        windows.append((cur, nxt))
        cur = nxt

    return [
        {
            "chunk": idx,
            "symbol": symbol,
            "ticker": spec["ticker"],
            "data_provider": "icmarkets",
            "interval": 15,
            "history_bars": 1,
            "start": start_ms,
            "end": end_ms,
        }
        for idx, (start_ms, end_ms) in enumerate(windows)
    ]


def _parse_payload_records(
    payload: str,
    *,
    base_ms: int,
    price_scale: float,
) -> tuple[list[dict[str, float | int]], int, int]:
    if price_scale <= 0:
        raise ValueError(f"price_scale must be positive (got {price_scale})")
    if not payload:
        return [], 0, 0

    rows: list[dict[str, float | int]] = []
    prev_idx = -1
    prev_c = 0
    close_sum = 0
    scale = float(price_scale)

    for i, rec in enumerate(payload.split(";")):
        parts = rec.split(",")
        if len(parts) != 6:
            raise ValueError(f"Malformed record at index {i}: expected 6 fields, got {len(parts)}")
        dt_s, do_s, dh_s, dl_s, dc_s, v_s = parts
        if i == 0:
            idx = int(dt_s)
            oi = int(do_s)
            dh = int(dh_s)
            dl = int(dl_s)
            dc = int(dc_s)
            vol = int(v_s) if v_s else 0
        else:
            dt = 1 if dt_s == "" else int(dt_s, 36)
            if dt <= 0:
                raise ValueError(f"Non-positive bar step dt={dt} at record {i}")
            idx = prev_idx + dt
            oi = prev_c + int(do_s, 36)
            dh = int(dh_s, 36)
            dl = int(dl_s, 36)
            dc = int(dc_s, 36)
            vol = int(v_s, 36) if v_s else 0

        hi = oi + dh
        li = oi - dl
        ci = oi + dc
        if dh < 0 or dl < 0 or ci > hi or ci < li:
            raise ValueError(
                f"Invalid OHLC geometry at record {i}: o={oi}, h={hi}, l={li}, c={ci}"
            )
        if vol < 0:
            raise ValueError(f"Negative volume {vol} at record {i}")

        prev_idx = idx
        prev_c = ci
        close_sum += ci
        rows.append(
            {
                "ts_ms": base_ms + idx * _BAR_MS,
                "open": oi / scale,
                "high": hi / scale,
                "low": li / scale,
                "close": ci / scale,
                "volume": float(vol),
            }
        )

    return rows, len(rows), close_sum


def _filter_and_validate_df(rows: list[dict[str, float | int]]) -> pd.DataFrame:
    if not rows:
        return normalize_bars_df(pd.DataFrame())
    df = pd.DataFrame(rows)
    df = df.loc[df["ts_ms"] < IS_CUTOFF_MS].reset_index(drop=True)
    normalized = normalize_bars_df(df)
    quality = validate_bar_quality(normalized)
    if (
        not quality["monotonic"]
        or quality["duplicate_ts"] != 0
        or quality["nan_rows"] != 0
        or quality["invalid_ohlc"] != 0
    ):
        raise ValueError(f"Invalid OHLC or bar quality failure: {quality}")
    return normalized


def decode_chunk_payload(
    payload: str,
    *,
    base_ms: int,
    price_scale: float,
) -> pd.DataFrame:
    """Decode one lossless base-36 delta-encoded M15 payload and enforce < 2024-01-01 IS seal."""
    rows, _, _ = _parse_payload_records(payload, base_ms=base_ms, price_scale=price_scale)
    return _filter_and_validate_df(rows)


def _decode_step_file(
    step_path: Path,
    *,
    base_ms: int,
    price_scale: float,
) -> pd.DataFrame:
    payload_obj = json.loads(Path(step_path).read_text(encoding="utf-8"))
    res = payload_obj["result"] if "result" in payload_obj else payload_obj

    if res.get("status") != "success" or res.get("errorMessage"):
        raise ValueError(
            f"{step_path} failed (status={res.get('status')!r}): {res.get('errorMessage')}"
        )
    warnings = res.get("warnings") or []
    if warnings:
        raise ValueError(f"{step_path} returned non-empty warnings: {warnings}")

    cs = res["stats"]["customStats"]
    n_cs = int(cs["n_cs"])
    n_log = int(cs["n_log"])
    logs = res.get("logs") or []
    if len(logs) != n_log:
        raise ValueError(f"{step_path} log truncation detected: {len(logs)} != {n_log}")

    cs_keys = [f"c{i:02d}" for i in range(n_cs)]
    missing_cs = [k for k in cs_keys if k not in cs]
    if missing_cs:
        raise ValueError(f"{step_path} missing customStats keys: {missing_cs}")
    cs_part = "".join(str(cs[k]) for k in cs_keys)

    log_lines: dict[int, str] = {}
    for line in logs:
        body = line.split("] ", 1)[1] if "] " in line else line
        idx_s, chunk = body.split("|", 1)
        log_lines[int(idx_s)] = chunk
    if len(log_lines) != n_log or any(i not in log_lines for i in range(n_log)):
        raise ValueError(f"{step_path} missing log indices: {len(log_lines)} != {n_log}")

    full = cs_part + "".join(log_lines[i] for i in range(n_log))
    expected_len = int(cs["payload_len"])
    if len(full) != expected_len:
        raise ValueError(
            f"{step_path} payload_len mismatch: {len(full)} != {expected_len}"
        )

    rows, rec_count, close_sum = _parse_payload_records(
        full, base_ms=base_ms, price_scale=price_scale
    )
    expected_count = int(cs["count"])
    if rec_count != expected_count:
        raise ValueError(f"{step_path} bar count mismatch: {rec_count} != {expected_count}")
    expected_close_sum = int(cs["close_sum"])
    if close_sum != expected_close_sum:
        raise ValueError(
            f"{step_path} close_sum mismatch: {close_sum} != {expected_close_sum}"
        )

    return _filter_and_validate_df(rows)


def assemble_from_step_files(
    symbol: str,
    step_files: list[Path],
    out_path: Path | None = None,
) -> dict[str, Any]:
    """Assemble StrategyTune ``run_code`` step JSONs into one IS-sealed M15 parquet."""
    spec = _validate_symbol(symbol)
    if not step_files:
        raise ValueError("step_files must not be empty")

    price_scale = float(spec["price_scale"])  # type: ignore[arg-type]
    frames = [
        _decode_step_file(Path(p), base_ms=BASE_MS, price_scale=price_scale)
        for p in step_files
    ]
    non_empty = [f for f in frames if not f.empty]
    if not non_empty:
        raise ValueError(f"No pre-2024 bars decoded for {symbol}")

    combined = normalize_bars_df(pd.concat(non_empty, ignore_index=True))
    combined = combined.loc[combined["ts_ms"] < IS_CUTOFF_MS].reset_index(drop=True)
    if combined.empty:
        raise ValueError(f"No bars remaining for {symbol} after IS cutoff filter")
    if int(combined["ts_ms"].max()) >= IS_CUTOFF_MS:
        raise ValueError(f"{symbol} max ts_ms violates < {IS_CUTOFF_MS} IS seal")

    quality = validate_bar_quality(combined)
    if not (
        quality["monotonic"]
        and quality["duplicate_ts"] == 0
        and quality["nan_rows"] == 0
        and quality["invalid_ohlc"] == 0
    ):
        raise ValueError(f"Bar quality check failed for {symbol}: {quality}")

    target_out = (
        Path(out_path)
        if out_path is not None
        else _PKG_ROOT / "data" / "processed" / str(spec["out_parquet"])
    )
    target_out.parent.mkdir(parents=True, exist_ok=True)
    combined.to_parquet(target_out, index=False)

    return {
        "symbol": symbol,
        "ticker": spec["ticker"],
        "out_path": str(target_out),
        "step_files": len(step_files),
        "quality": quality,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Stage Non-US index M15 parquets (STOXX50, FTSE100, NK225, < 2024-01-01)."
    )
    parser.add_argument(
        "--symbol",
        choices=tuple(sorted(SYMBOL_SPECS)),
        help="Target non-US index symbol.",
    )
    parser.add_argument(
        "--step-files",
        nargs="+",
        type=Path,
        help="StrategyTune run_code JSON output file paths.",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=None,
        help="Optional output parquet path override.",
    )
    parser.add_argument(
        "--print-exporter",
        action="store_true",
        help="Print StrategyTune TS exporter and chunk manifest(s) as JSON, then exit.",
    )
    args = parser.parse_args()

    if args.print_exporter:
        symbols = [args.symbol] if args.symbol else sorted(SYMBOL_SPECS)
        print(
            json.dumps(
                {
                    "exporter_ts": make_exporter_ts(),
                    "manifests": {sym: build_chunk_manifest(sym) for sym in symbols},
                },
                indent=2,
            )
        )
        return

    if not args.symbol or not args.step_files:
        parser.error("--symbol and --step-files are required unless --print-exporter is set")

    summary = assemble_from_step_files(args.symbol, args.step_files, out_path=args.out)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
