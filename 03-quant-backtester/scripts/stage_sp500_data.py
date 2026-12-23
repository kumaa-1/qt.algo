"""Stage local S&P 500 M15 bars (2019-12-31..2024-12-31) with strict Locked OOS seal.

Supports two reproducible staging backends:
1. ``dukascopy`` (default): fetches daily ``USA500IDXUSD`` 1-minute BID candles
   (``BID_candles_min_1.bi5``, big-endian ``>IIIIIf``, price scale ``1000.0``)
   and resamples to M15 via ``quant_lab.engine.data_loader.resample_bars``.
2. ``strategytune-steps``: decodes lossless delta-encoded IC Markets ``S&P 500``
   M15 chunks exported via StrategyTune ``run_code`` (used when Dukascopy
   HTTP endpoints enforce 429 rate-limiting/bot blocks).

Locked OOS guardrail: bars are strictly filtered to ``ts_ms < date_to_utc_ms("2025-01-01")``
before touching disk so zero 2025+ data is ever stored.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
import json
import lzma
from pathlib import Path
import sys
import threading
import time

import numpy as np
import pandas as pd
import requests

_SCRIPT_DIR = Path(__file__).resolve().parent
_PKG_ROOT = _SCRIPT_DIR.parent
_PROJECTS_ROOT = _PKG_ROOT.parent
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from quant_lab.engine.data_loader import (
    normalize_bars_df,
    resample_bars,
    validate_bar_quality,
)
from quant_lab.engine.sessions import date_to_utc_ms
from quant_lab.engine.strategytune_importer import load_chart_data_fixture

_DEFAULT_OUT = _PKG_ROOT / "data" / "processed" / "bars_15m_sp500.parquet"
_DEFAULT_FIXTURE = (
    _PROJECTS_ROOT / "02-strategytune-algo" / "runs" / "icmarkets_sp500_m15_parity_fixture.json"
)
_OOS_CUTOFF_MS = date_to_utc_ms("2025-01-01")
_BASE_MS = date_to_utc_ms("2019-12-31")
_BI5_MIN1_DTYPE = np.dtype(
    [
        ("sec_offset", ">u4"),
        ("open_int", ">u4"),
        ("close_int", ">u4"),
        ("low_int", ">u4"),
        ("high_int", ">u4"),
        ("volume", ">f4"),
    ]
)
_BI5_MIN1_RECORD_SIZE = 24
_THREAD_LOCAL = threading.local()

STRATEGYTUNE_EXPORTER_TS = """export default class implements Script {
  private prevIdx = -1;
  private prevC = 0;
  private count = 0;
  private closeSum = 0;
  private recs: string[] = [];
  private baseMs = 1577750400000; // 2019-12-31T00:00:00Z
  private startMs = 0;
  private endMs = 0;

  onInit(ctx: InitContext) {
    this.startMs = ctx.run.start;
    this.endMs = Math.min(ctx.run.end, 1735689600000); // Hard < 2025-01-01 OOS seal
  }

  private pushBar(t: number, o: number, h: number, l: number, c: number, v: number) {
    if (t < this.startMs || t >= this.endMs) return;
    const idx = Math.round((t - this.baseMs) / 900000);
    if (idx === this.prevIdx) return;
    const oi = Math.round(o * 100);
    const hi = Math.round(h * 100);
    const li = Math.round(l * 100);
    const ci = Math.round(c * 100);
    const vi = Math.round(v);
    let rec: string;
    if (this.count === 0) {
      rec = `${idx},${oi},${hi - oi},${oi - li},${ci - oi},${vi}`;
    } else {
      const dt = idx - this.prevIdx;
      const dtS = dt === 1 ? "" : dt.toString(36);
      rec = `${dtS},${(oi - this.prevC).toString(36)},${(hi - oi).toString(36)},${(oi - li).toString(36)},${(ci - oi).toString(36)},${vi === 0 ? "" : vi.toString(36)}`;
    }
    this.prevIdx = idx;
    this.prevC = ci;
    this.count += 1;
    this.closeSum += ci;
    this.recs.push(rec);
  }

  onUpdate(ctx: Context) {
    if (ctx.isNewBar && ctx.bars.count > 1) {
      this.pushBar(ctx.bars.time(1), ctx.bars.open(1), ctx.bars.high(1), ctx.bars.low(1), ctx.bars.close(1), ctx.bars.volume(1));
    }
  }

  onFinish(ctx: Context) {
    this.pushBar(ctx.bar.time, ctx.bar.open, ctx.bar.high, ctx.bar.low, ctx.bar.close, ctx.bar.volume);
    const payload = this.recs.join(";");
    const csLimit = 85 * 250;
    const csPart = payload.slice(0, csLimit);
    const logPart = payload.slice(csLimit);
    const nCs = Math.ceil(csPart.length / 250);
    for (let i = 0; i < nCs; i++) {
      const k = i < 10 ? `c0${i}` : `c${i}`;
      ctx.stats.custom.set(k, csPart.slice(i * 250, (i + 1) * 250));
    }
    const lineSz = 1500;
    const nLog = Math.ceil(logPart.length / lineSz);
    for (let i = 0; i < nLog; i++) {
      console.log(`${i}|${logPart.slice(i * lineSz, (i + 1) * lineSz)}`);
    }
    ctx.stats.custom.set("count", this.count);
    ctx.stats.custom.set("n_cs", nCs);
    ctx.stats.custom.set("n_log", nLog);
    ctx.stats.custom.set("payload_len", payload.length);
    ctx.stats.custom.set("close_sum", this.closeSum);
  }
}"""


def build_strategytune_chunk_manifest() -> list[dict[str, object]]:
    """Return the exact 27 StrategyTune run_code query windows covering 2019-12-31..2024-12-31."""
    first_end = _BASE_MS + 73 * 86_400_000
    windows: list[tuple[int, int]] = [(_BASE_MS, first_end)]
    cur = first_end
    step_ms = 68 * 86_400_000
    while cur < _OOS_CUTOFF_MS:
        nxt = min(cur + step_ms, _OOS_CUTOFF_MS)
        windows.append((cur, nxt))
        cur = nxt
    return [
        {
            "chunk": idx,
            "ticker": "S&P 500",
            "data_provider": "icmarkets",
            "interval": 15,
            "history_bars": 1,
            "start": start_ms,
            "end": end_ms,
        }
        for idx, (start_ms, end_ms) in enumerate(windows)
    ]


STRATEGYTUNE_CHUNK_MANIFEST: list[dict[str, object]] = build_strategytune_chunk_manifest()


def _get_session() -> requests.Session:
    sess = getattr(_THREAD_LOCAL, "session", None)
    if sess is None:
        sess = requests.Session()
        _THREAD_LOCAL.session = sess
    return sess


def decode_dukascopy_min1_bi5(
    raw_bytes: bytes,
    day_start_ms: int,
    *,
    price_scale: float = 1000.0,
) -> pd.DataFrame:
    """Decode one Dukascopy daily ``BID_candles_min_1.bi5`` buffer into 1m OHLCV bars."""
    if not raw_bytes:
        return normalize_bars_df(pd.DataFrame())
    decompressed = lzma.decompress(raw_bytes)
    if not decompressed:
        return normalize_bars_df(pd.DataFrame())
    if len(decompressed) % _BI5_MIN1_RECORD_SIZE != 0:
        raise ValueError(
            f"Unexpected bi5 payload size {len(decompressed)} (expected multiple of {_BI5_MIN1_RECORD_SIZE})"
        )
    arr = np.frombuffer(decompressed, dtype=_BI5_MIN1_DTYPE)
    return normalize_bars_df(
        pd.DataFrame(
            {
                "ts_ms": np.int64(day_start_ms) + arr["sec_offset"].astype(np.int64) * 1000,
                "open": arr["open_int"].astype(np.float64) / price_scale,
                "high": arr["high_int"].astype(np.float64) / price_scale,
                "low": arr["low_int"].astype(np.float64) / price_scale,
                "close": arr["close_int"].astype(np.float64) / price_scale,
                "volume": arr["volume"].astype(np.float64),
            }
        )
    )


def _fetch_dukascopy_day(
    day: date,
    *,
    symbol: str,
    price_scale: float,
    max_retries: int = 3,
    backoff_base: float = 2.0,
    session: requests.Session | None = None,
) -> pd.DataFrame:
    url = (
        f"https://datafeed.dukascopy.com/datafeed/{symbol}/"
        f"{day.year:04d}/{day.month - 1:02d}/{day.day:02d}/BID_candles_min_1.bi5"
    )
    day_ms = date_to_utc_ms(day.isoformat())
    http = session if session is not None else _get_session()
    for attempt in range(max_retries):
        try:
            resp = http.get(url, timeout=20)
        except requests.RequestException:
            if attempt + 1 == max_retries:
                raise
            time.sleep(backoff_base * (attempt + 1))
            continue

        if resp.status_code == 404:
            return normalize_bars_df(pd.DataFrame())
        if resp.status_code == 429 or 500 <= resp.status_code < 600:
            if attempt + 1 == max_retries:
                resp.raise_for_status()
            retry_after = resp.headers.get("Retry-After") if hasattr(resp, "headers") else None
            delay = backoff_base * (attempt + 1)
            if retry_after is not None:
                try:
                    delay = max(delay, float(retry_after))
                except ValueError:
                    pass
            time.sleep(delay)
            continue

        resp.raise_for_status()
        if not resp.content:
            return normalize_bars_df(pd.DataFrame())
        return decode_dukascopy_min1_bi5(resp.content, day_ms, price_scale=price_scale)
    return normalize_bars_df(pd.DataFrame())


def fetch_dukascopy_m15(
    start_date: str,
    end_date: str,
    *,
    symbol: str = "USA500IDXUSD",
    price_scale: float = 1000.0,
    max_workers: int = 4,
) -> pd.DataFrame:
    """Download Dukascopy daily 1m candles over [start_date, end_date] and resample to M15."""
    start_dt = date.fromisoformat(start_date)
    end_dt = date.fromisoformat(end_date)
    if end_dt >= date(2025, 1, 1):
        raise ValueError(f"Refusing to fetch Locked OOS dates >= 2025-01-01 (got {end_date})")

    days: list[date] = []
    cur = start_dt
    while cur <= end_dt:
        days.append(cur)
        cur += timedelta(days=1)

    frames: list[pd.DataFrame] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = {
            pool.submit(_fetch_dukascopy_day, d, symbol=symbol, price_scale=price_scale): d
            for d in days
        }
        for fut in as_completed(futures):
            day_df = fut.result()
            if not day_df.empty:
                frames.append(day_df)

    if not frames:
        raise RuntimeError(f"No Dukascopy bars downloaded for {symbol} {start_date}..{end_date}")
    df_1m = normalize_bars_df(pd.concat(frames, ignore_index=True))
    return resample_bars(df_1m, 15)


def decode_strategytune_step_file(step_output_path: Path) -> pd.DataFrame:
    """Decode one StrategyTune ``run_code`` delta-encoded M15 output JSON into a bar DataFrame."""
    payload_obj = json.loads(Path(step_output_path).read_text(encoding="utf-8"))
    res = payload_obj["result"]
    if res.get("status") != "success":
        raise ValueError(f"{step_output_path} failed: {res.get('errorMessage')}")

    cs = res["stats"]["customStats"]
    n_cs = int(cs["n_cs"])
    n_log = int(cs["n_log"])
    logs = res["logs"]
    if len(logs) != n_log:
        raise ValueError(f"{step_output_path} log truncation detected: {len(logs)} != {n_log}")

    cs_part = "".join(cs[f"c0{i}" if i < 10 else f"c{i}"] for i in range(n_cs))
    log_lines: dict[int, str] = {}
    for line in logs:
        body = line.split("] ", 1)[1]
        idx_s, chunk = body.split("|", 1)
        log_lines[int(idx_s)] = chunk
    if len(log_lines) != n_log:
        raise ValueError(f"{step_output_path} missing log indices: {len(log_lines)} != {n_log}")

    raw_payload = cs_part + "".join(log_lines[i] for i in range(n_log))
    expected_len = int(cs["payload_len"])
    if len(raw_payload) != expected_len:
        raise ValueError(f"{step_output_path} payload length {len(raw_payload)} != {expected_len}")

    rows: list[dict[str, float | int]] = []
    prev_idx = -1
    prev_c = 0
    close_sum = 0
    for i, rec in enumerate(raw_payload.split(";")):
        dt_s, do_s, dh_s, dl_s, dc_s, v_s = rec.split(",")
        if i == 0:
            idx = int(dt_s)
            oi = int(do_s)
            dh = int(dh_s)
            dl = int(dl_s)
            dc = int(dc_s)
            vol = int(v_s) if v_s else 0
        else:
            dt = 1 if dt_s == "" else int(dt_s, 36)
            idx = prev_idx + dt
            oi = prev_c + int(do_s, 36)
            dh = int(dh_s, 36)
            dl = int(dl_s, 36)
            dc = int(dc_s, 36)
            vol = int(v_s, 36) if v_s else 0
        hi = oi + dh
        li = oi - dl
        ci = oi + dc
        prev_idx = idx
        prev_c = ci
        close_sum += ci
        rows.append(
            {
                "ts_ms": _BASE_MS + idx * 900_000,
                "open": oi / 100.0,
                "high": hi / 100.0,
                "low": li / 100.0,
                "close": ci / 100.0,
                "volume": float(vol),
            }
        )

    if len(rows) != int(cs["count"]):
        raise ValueError(f"{step_output_path} bar count {len(rows)} != {cs['count']}")
    if close_sum != int(cs["close_sum"]):
        raise ValueError(f"{step_output_path} close_sum {close_sum} != {cs['close_sum']}")
    return normalize_bars_df(pd.DataFrame(rows))


def load_strategytune_steps(steps_dir: Path, step_ids: list[int]) -> pd.DataFrame:
    """Decode and merge all StrategyTune export chunks into one normalized M15 DataFrame."""
    frames = [decode_strategytune_step_file(Path(steps_dir) / str(sid) / "output.txt") for sid in step_ids]
    return normalize_bars_df(pd.concat(frames, ignore_index=True))


def stage_sp500_parquet(
    df: pd.DataFrame,
    *,
    out_path: Path = _DEFAULT_OUT,
    fixture_path: Path = _DEFAULT_FIXTURE,
) -> dict[str, object]:
    """Enforce Locked OOS seal, validate quality & parity, and write ``bars_15m_sp500.parquet``."""
    sealed = normalize_bars_df(df)
    sealed = sealed.loc[sealed["ts_ms"] < _OOS_CUTOFF_MS].reset_index(drop=True)
    if sealed.empty:
        raise ValueError("No pre-2025 bars remaining after Locked OOS filter")

    quality = validate_bar_quality(sealed)
    if not (
        quality["monotonic"]
        and quality["duplicate_ts"] == 0
        and quality["nan_rows"] == 0
        and quality["invalid_ohlc"] == 0
    ):
        raise ValueError(f"Bar quality check failed: {quality}")

    parity: dict[str, float | int] = {}
    if Path(fixture_path).exists():
        fix = load_chart_data_fixture(Path(fixture_path))
        merged = pd.merge(sealed, fix, on="ts_ms", suffixes=("_local", "_ic"))
        coverage = float(len(merged) / len(fix)) if len(fix) else 0.0
        med_diff = float((merged["close_local"] - merged["close_ic"]).abs().median()) if len(merged) else float("nan")
        parity = {
            "fixture_bars": int(len(fix)),
            "merged_bars": int(len(merged)),
            "coverage": coverage,
            "median_abs_diff": med_diff,
        }

    out_file = Path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    sealed.to_parquet(out_file, index=False)
    return {"out_path": str(out_file), "quality": quality, "parity": parity}


def main() -> None:
    parser = argparse.ArgumentParser(description="Stage local S&P 500 M15 parquet (2019-12-31..2024-12-31).")
    parser.add_argument(
        "--source",
        choices=("dukascopy", "strategytune-steps"),
        default="dukascopy",
        help="Data staging backend (default: dukascopy).",
    )
    parser.add_argument("--start", default="2019-12-31", help="Start ISO date (default: 2019-12-31).")
    parser.add_argument("--end", default="2024-12-31", help="End ISO date (default: 2024-12-31).")
    parser.add_argument("--steps-dir", type=Path, help="Directory containing StrategyTune step output folders.")
    parser.add_argument(
        "--step-ids",
        nargs="+",
        type=int,
        help="Ordered or unordered StrategyTune step IDs under --steps-dir.",
    )
    parser.add_argument("--out", type=Path, default=_DEFAULT_OUT, help="Output parquet path.")
    parser.add_argument("--fixture", type=Path, default=_DEFAULT_FIXTURE, help="IC Markets parity fixture JSON.")
    parser.add_argument(
        "--workers",
        type=int,
        default=4,
        help="Concurrent worker threads for Dukascopy downloads (default: 4).",
    )
    parser.add_argument(
        "--print-exporter",
        action="store_true",
        help="Print the StrategyTune run_code TypeScript exporter and chunk manifest, then exit.",
    )
    args = parser.parse_args()

    if args.print_exporter:
        print(
            json.dumps(
                {
                    "exporter_ts": STRATEGYTUNE_EXPORTER_TS,
                    "chunks": STRATEGYTUNE_CHUNK_MANIFEST,
                },
                indent=2,
            )
        )
        return

    if args.source == "dukascopy":
        df = fetch_dukascopy_m15(args.start, args.end, max_workers=args.workers)
    else:
        if not args.steps_dir or not args.step_ids:
            parser.error("--steps-dir and --step-ids are required for --source strategytune-steps")
        df = load_strategytune_steps(args.steps_dir, args.step_ids)

    summary = stage_sp500_parquet(df, out_path=args.out, fixture_path=args.fixture)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
