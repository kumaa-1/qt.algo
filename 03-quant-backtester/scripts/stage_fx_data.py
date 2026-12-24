"""Stage local FX H1 bars (USDJPY, EURUSD, GBPUSD, 2019-12-30..2024-12-31) with strict Locked OOS seal.

Decodes lossless delta-encoded IC Markets H1 chunks exported via StrategyTune
``run_code`` (base-36 delta encoding with ``count``, ``payload_len``, and
``close_sum`` checksums).

Locked OOS guardrail: bars are strictly filtered to ``ts_ms < date_to_utc_ms("2025-01-01")``
before touching disk so zero 2025+ data is ever stored.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Literal

import pandas as pd

_SCRIPT_DIR = Path(__file__).resolve().parent
_PKG_ROOT = _SCRIPT_DIR.parent
_PROJECTS_ROOT = _PKG_ROOT.parent
if str(_PKG_ROOT) not in sys.path:
    sys.path.insert(0, str(_PKG_ROOT))

from quant_lab.engine.data_loader import normalize_bars_df, validate_bar_quality
from quant_lab.engine.sessions import date_to_utc_ms
from quant_lab.engine.strategytune_importer import load_chart_data_fixture

FxTicker = Literal["USDJPY", "EURUSD", "GBPUSD"]

_OOS_CUTOFF_MS = date_to_utc_ms("2025-01-01")
_BASE_MS = date_to_utc_ms("2019-12-30")  # Base index epoch matching IC Markets dataSince
_MANIFEST_START_MS = date_to_utc_ms("2019-12-31")  # Safely past dataSince + 1 history bar
_BAR_MS = 3_600_000  # H1 = 60 minutes

FX_PAIR_SPECS: dict[FxTicker, dict[str, object]] = {
    "USDJPY": {
        "price_scale": 1_000,
        "out_path": _PKG_ROOT / "data" / "processed" / "bars_1h_usdjpy.parquet",
        "fixture_path": (
            _PROJECTS_ROOT
            / "02-strategytune-algo"
            / "runs"
            / "icmarkets_usdjpy_h1_parity_fixture.json"
        ),
    },
    "EURUSD": {
        "price_scale": 100_000,
        "out_path": _PKG_ROOT / "data" / "processed" / "bars_1h_eurusd.parquet",
        "fixture_path": (
            _PROJECTS_ROOT
            / "02-strategytune-algo"
            / "runs"
            / "icmarkets_eurusd_h1_parity_fixture.json"
        ),
    },
    "GBPUSD": {
        "price_scale": 100_000,
        "out_path": _PKG_ROOT / "data" / "processed" / "bars_1h_gbpusd.parquet",
        "fixture_path": (
            _PROJECTS_ROOT
            / "02-strategytune-algo"
            / "runs"
            / "icmarkets_gbpusd_h1_parity_fixture.json"
        ),
    },
}

STRATEGYTUNE_H1_EXPORTER_TS = """export default class implements Script {
  private prevIdx = -1;
  private prevC = 0;
  private count = 0;
  private closeSum = 0;
  private recs: string[] = [];
  private baseMs = 1577664000000; // 2019-12-30T00:00:00Z
  private startMs = 0;
  private endMs = 0;
  private scale = 100000;

  onInit(ctx: InitContext) {
    this.startMs = ctx.run.start;
    this.endMs = Math.min(ctx.run.end, 1735689600000); // Hard < 2025-01-01 OOS seal
    this.scale = ctx.symbol.ticker === "USDJPY" ? 1000 : 100000;
  }

  private pushBar(t: number, o: number, h: number, l: number, c: number, v: number) {
    if (t < this.startMs || t >= this.endMs) return;
    const idx = Math.round((t - this.baseMs) / 3600000);
    if (idx === this.prevIdx) return;
    const oi = Math.round(o * this.scale);
    const hi = Math.round(h * this.scale);
    const li = Math.round(l * this.scale);
    const ci = Math.round(c * this.scale);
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
    ctx.stats.custom.set("scale", this.scale);
  }
}"""


def build_strategytune_h1_chunk_manifest() -> list[dict[str, object]]:
    """Return contiguous <=365d IC Markets H1 chunks covering 2019-12-31..2024-12-31 for all 3 pairs."""
    first_end = _BASE_MS + 305 * 86_400_000  # 2020-10-30T00:00:00Z
    windows: list[tuple[int, int]] = [(_MANIFEST_START_MS, first_end)]
    cur = first_end
    step_ms = 305 * 86_400_000
    while cur < _OOS_CUTOFF_MS:
        nxt = min(cur + step_ms, _OOS_CUTOFF_MS)
        windows.append((cur, nxt))
        cur = nxt

    manifest: list[dict[str, object]] = []
    for ticker in ("USDJPY", "EURUSD", "GBPUSD"):
        for idx, (start_ms, end_ms) in enumerate(windows):
            manifest.append(
                {
                    "chunk": idx,
                    "ticker": ticker,
                    "data_provider": "icmarkets",
                    "interval": 60,
                    "history_bars": 1,
                    "start": start_ms,
                    "end": end_ms,
                }
            )
    return manifest


STRATEGYTUNE_H1_CHUNK_MANIFEST: list[dict[str, object]] = build_strategytune_h1_chunk_manifest()


def decode_strategytune_h1_step_file(
    step_output_path: Path,
    *,
    price_scale: int | None = None,
) -> pd.DataFrame:
    """Decode one StrategyTune ``run_code`` delta-encoded H1 output JSON into a bar DataFrame."""
    payload_obj = json.loads(Path(step_output_path).read_text(encoding="utf-8"))
    res = payload_obj["result"] if "result" in payload_obj else payload_obj
    if res.get("status") != "success":
        raise ValueError(f"{step_output_path} failed: {res.get('errorMessage')}")

    cs = res["stats"]["customStats"]
    n_cs = int(cs["n_cs"])
    n_log = int(cs["n_log"])
    logs = res.get("logs", [])
    if len(logs) != n_log:
        raise ValueError(f"{step_output_path} log truncation detected: {len(logs)} != {n_log}")

    scale = int(cs["scale"]) if "scale" in cs else price_scale
    if scale is None or scale <= 0:
        raise ValueError(f"{step_output_path} missing valid price scale")
    if price_scale is not None and scale != price_scale:
        raise ValueError(f"{step_output_path} scale mismatch: {scale} != {price_scale}")

    cs_part = "".join(cs[f"c0{i}" if i < 10 else f"c{i}"] for i in range(n_cs))
    log_lines: dict[int, str] = {}
    for line in logs:
        body = line.split("] ", 1)[1] if "] " in line else line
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
    if raw_payload:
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
                    "ts_ms": _BASE_MS + idx * _BAR_MS,
                    "open": oi / float(scale),
                    "high": hi / float(scale),
                    "low": li / float(scale),
                    "close": ci / float(scale),
                    "volume": float(vol),
                }
            )

    if len(rows) != int(cs["count"]):
        raise ValueError(f"{step_output_path} bar count {len(rows)} != {cs['count']}")
    if close_sum != int(cs["close_sum"]):
        raise ValueError(f"{step_output_path} close_sum {close_sum} != {cs['close_sum']}")
    return normalize_bars_df(pd.DataFrame(rows))


def load_strategytune_h1_steps(
    step_files: list[Path],
    *,
    price_scale: int,
) -> pd.DataFrame:
    """Decode and merge StrategyTune H1 export files into one normalized DataFrame."""
    frames = [decode_strategytune_h1_step_file(Path(p), price_scale=price_scale) for p in step_files]
    return normalize_bars_df(pd.concat(frames, ignore_index=True))


def stage_fx_parquet(
    df: pd.DataFrame,
    *,
    ticker: FxTicker,
    out_path: Path | None = None,
    fixture_path: Path | None = None,
) -> dict[str, object]:
    """Enforce Locked OOS seal, validate quality & parity, and write ``bars_1h_<pair>.parquet``."""
    spec = FX_PAIR_SPECS[ticker]
    target_out = Path(out_path) if out_path is not None else Path(str(spec["out_path"]))
    target_fix = Path(fixture_path) if fixture_path is not None else Path(str(spec["fixture_path"]))

    sealed = normalize_bars_df(df)
    sealed = sealed.loc[sealed["ts_ms"] < _OOS_CUTOFF_MS].reset_index(drop=True)
    if sealed.empty:
        raise ValueError(f"No pre-2025 bars remaining for {ticker} after Locked OOS filter")

    quality = validate_bar_quality(sealed)
    if not (
        quality["monotonic"]
        and quality["duplicate_ts"] == 0
        and quality["nan_rows"] == 0
        and quality["invalid_ohlc"] == 0
    ):
        raise ValueError(f"Bar quality check failed for {ticker}: {quality}")

    parity: dict[str, float | int] = {}
    if target_fix.exists():
        fix = load_chart_data_fixture(target_fix)
        merged = pd.merge(sealed, fix, on="ts_ms", suffixes=("_local", "_ic"))
        coverage = float(len(merged) / len(fix)) if len(fix) else 0.0
        med_diff = (
            float((merged["close_local"] - merged["close_ic"]).abs().median())
            if len(merged)
            else float("nan")
        )
        max_diff = (
            float((merged["close_local"] - merged["close_ic"]).abs().max())
            if len(merged)
            else float("nan")
        )
        parity = {
            "fixture_bars": int(len(fix)),
            "merged_bars": int(len(merged)),
            "coverage": coverage,
            "median_abs_diff": med_diff,
            "max_abs_diff": max_diff,
        }

    target_out.parent.mkdir(parents=True, exist_ok=True)
    sealed.to_parquet(target_out, index=False)
    return {
        "ticker": ticker,
        "out_path": str(target_out),
        "quality": quality,
        "parity": parity,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Stage local FX H1 parquets (USDJPY, EURUSD, GBPUSD, 2019-12-30..2024-12-31)."
    )
    parser.add_argument(
        "--ticker",
        choices=("USDJPY", "EURUSD", "GBPUSD"),
        help="Target FX ticker to stage from --step-files.",
    )
    parser.add_argument(
        "--step-files",
        nargs="+",
        type=Path,
        help="StrategyTune run_code output JSON file paths for --ticker.",
    )
    parser.add_argument("--out", type=Path, help="Optional override output parquet path.")
    parser.add_argument("--fixture", type=Path, help="Optional override parity fixture JSON path.")
    parser.add_argument(
        "--print-exporter",
        action="store_true",
        help="Print the StrategyTune H1 run_code TypeScript exporter and chunk manifest, then exit.",
    )
    args = parser.parse_args()

    if args.print_exporter:
        print(
            json.dumps(
                {
                    "exporter_ts": STRATEGYTUNE_H1_EXPORTER_TS,
                    "chunks": STRATEGYTUNE_H1_CHUNK_MANIFEST,
                },
                indent=2,
            )
        )
        return

    if not args.ticker or not args.step_files:
        parser.error("--ticker and --step-files are required unless --print-exporter is set")

    spec = FX_PAIR_SPECS[args.ticker]
    df = load_strategytune_h1_steps(args.step_files, price_scale=int(spec["price_scale"]))
    summary = stage_fx_parquet(df, ticker=args.ticker, out_path=args.out, fixture_path=args.fixture)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
