"""Market data loaders, resampler, Dukascopy .bi5 decoder, and bar quality checks."""

import calendar
from datetime import date, datetime, timedelta, timezone
import lzma
from pathlib import Path

import numpy as np
import pandas as pd
import requests

BAR_COLUMNS = ["ts_ms", "open", "high", "low", "close", "volume"]
TICK_COLUMNS = ["ts_ms", "ask", "bid", "ask_vol", "bid_vol"]
_EPOCH_UTC = pd.Timestamp("1970-01-01", tz="UTC")
_ONE_MS = pd.Timedelta(milliseconds=1)
_BI5_RECORD_SIZE = 20
_BI5_DTYPE = np.dtype(
    [
        ("ms_offset", ">u4"),
        ("ask_int", ">u4"),
        ("bid_int", ">u4"),
        ("ask_vol", ">f4"),
        ("bid_vol", ">f4"),
    ]
)


def _empty_bars_df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ts_ms": pd.Series(dtype="int64"),
            "open": pd.Series(dtype="float64"),
            "high": pd.Series(dtype="float64"),
            "low": pd.Series(dtype="float64"),
            "close": pd.Series(dtype="float64"),
            "volume": pd.Series(dtype="float64"),
        }
    )


def _empty_ticks_df() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "ts_ms": pd.Series(dtype="int64"),
            "ask": pd.Series(dtype="float64"),
            "bid": pd.Series(dtype="float64"),
            "ask_vol": pd.Series(dtype="float64"),
            "bid_vol": pd.Series(dtype="float64"),
        }
    )


def parse_timestamps_to_ms(series: pd.Series) -> pd.Series:
    """Convert ISO UTC strings or Unix sec/ms numeric values into int64 UTC milliseconds."""
    if series.empty:
        return pd.Series(dtype="int64")
    if pd.api.types.is_numeric_dtype(series):
        vals = series.astype("float64")
        if vals.abs().max() < 1e11:
            vals = vals * 1000.0
        return vals.round().astype("int64")
    dt_utc = pd.to_datetime(series, utc=True)
    return ((dt_utc - _EPOCH_UTC) // _ONE_MS).astype("int64")


def normalize_bars_df(df: pd.DataFrame) -> pd.DataFrame:
    """Enforce canonical schema, ascending sort, and deduplication by ts_ms."""
    if df.empty:
        return _empty_bars_df()
    out = df[BAR_COLUMNS].copy()
    out["ts_ms"] = out["ts_ms"].astype("int64")
    for col in ("open", "high", "low", "close", "volume"):
        out[col] = out[col].astype("float64")
    out = (
        out.sort_values("ts_ms", kind="mergesort")
        .drop_duplicates(subset=["ts_ms"], keep="last")
        .reset_index(drop=True)
    )
    return out


def _clean_col_name(name: object) -> str:
    return str(name).strip().strip("<>").strip().lower()


def load_csv_bars(path: Path) -> pd.DataFrame:
    """Load OHLCV bars from CSV/TSV supporting ISO UTC, Unix sec/ms, or MT5 DATE+TIME."""
    raw = pd.read_csv(Path(path), sep=None, engine="python")
    if raw.empty:
        return _empty_bars_df()

    col_map = {_clean_col_name(c): c for c in raw.columns}

    if "date" in col_map and "time" in col_map:
        date_part = raw[col_map["date"]].astype(str).str.strip().str.replace(".", "-", regex=False)
        time_part = raw[col_map["time"]].astype(str).str.strip()
        ts_ms = parse_timestamps_to_ms(date_part + " " + time_part)
    elif "ts_ms" in col_map:
        ts_ms = parse_timestamps_to_ms(raw[col_map["ts_ms"]])
    elif "timestamp_ms" in col_map:
        ts_ms = parse_timestamps_to_ms(raw[col_map["timestamp_ms"]])
    elif "timestamp" in col_map:
        ts_ms = parse_timestamps_to_ms(raw[col_map["timestamp"]])
    elif "datetime" in col_map:
        ts_ms = parse_timestamps_to_ms(raw[col_map["datetime"]])
    elif "time" in col_map:
        ts_ms = parse_timestamps_to_ms(raw[col_map["time"]])
    else:
        raise ValueError(
            f"CSV {path} missing supported timestamp column (timestamp, datetime, time, or DATE+TIME)"
        )

    missing_ohlc = [c for c in ("open", "high", "low", "close") if c not in col_map]
    if missing_ohlc:
        raise ValueError(f"CSV {path} missing required OHLC columns: {missing_ohlc}")

    vol_col = next(
        (col_map[k] for k in ("volume", "tickvol", "tick_volume", "vol") if k in col_map),
        None,
    )
    volume = raw[vol_col].astype("float64") if vol_col is not None else 0.0

    normalized = pd.DataFrame(
        {
            "ts_ms": ts_ms,
            "open": raw[col_map["open"]],
            "high": raw[col_map["high"]],
            "low": raw[col_map["low"]],
            "close": raw[col_map["close"]],
            "volume": volume,
        }
    )
    return normalize_bars_df(normalized)


def resample_bars(df: pd.DataFrame, interval_min: int) -> pd.DataFrame:
    """UTC clock-aligned left-labeled OHLCV resampling, dropping empty bars."""
    if interval_min < 1:
        raise ValueError(f"interval_min must be >= 1, got {interval_min}")
    if df.empty:
        return _empty_bars_df()

    ordered = normalize_bars_df(df)
    bucket_ms = interval_min * 60_000
    buckets = (ordered["ts_ms"] // bucket_ms) * bucket_ms
    grouped = (
        ordered.assign(_bucket=buckets)
        .groupby("_bucket", sort=True, as_index=False)
        .agg(
            open=("open", "first"),
            high=("high", "max"),
            low=("low", "min"),
            close=("close", "last"),
            volume=("volume", "sum"),
        )
        .rename(columns={"_bucket": "ts_ms"})
    )
    return normalize_bars_df(grouped)


def decode_dukascopy_bi5_ticks(
    raw_bytes: bytes,
    hour_start_ms: int,
    price_scale: float = 1000.0,
) -> pd.DataFrame:
    """LZMA-decompress a Dukascopy .bi5 hour file (>3I2f) into UTC bid/ask tick records."""
    if price_scale <= 0:
        raise ValueError(f"price_scale must be > 0, got {price_scale}")
    if not raw_bytes:
        return _empty_ticks_df()

    decompressed = lzma.decompress(raw_bytes)
    if not decompressed:
        return _empty_ticks_df()
    if len(decompressed) % _BI5_RECORD_SIZE != 0:
        raise ValueError(
            f"Decompressed bi5 payload length ({len(decompressed)}) must be a multiple of {_BI5_RECORD_SIZE} bytes"
        )

    arr = np.frombuffer(decompressed, dtype=_BI5_DTYPE)
    ticks = pd.DataFrame(
        {
            "ts_ms": np.int64(hour_start_ms) + arr["ms_offset"].astype(np.int64),
            "ask": arr["ask_int"].astype(np.float64) / price_scale,
            "bid": arr["bid_int"].astype(np.float64) / price_scale,
            "ask_vol": arr["ask_vol"].astype(np.float64),
            "bid_vol": arr["bid_vol"].astype(np.float64),
        }
    )
    return ticks.sort_values("ts_ms", kind="mergesort").reset_index(drop=True)


def _ticks_to_1m_bars(ticks: pd.DataFrame) -> pd.DataFrame:
    if ticks.empty:
        return _empty_bars_df()
    mid = (ticks["ask"] + ticks["bid"]) * 0.5
    vol = ticks["ask_vol"] + ticks["bid_vol"]
    buckets = (ticks["ts_ms"] // 60_000) * 60_000
    tmp = pd.DataFrame({"_bucket": buckets, "price": mid, "vol": vol})
    grouped = (
        tmp.groupby("_bucket", sort=True, as_index=False)
        .agg(
            open=("price", "first"),
            high=("price", "max"),
            low=("price", "min"),
            close=("price", "last"),
            volume=("vol", "sum"),
        )
        .rename(columns={"_bucket": "ts_ms"})
    )
    return normalize_bars_df(grouped)


def _date_to_utc_ms(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)


def _filter_date_range(
    df: pd.DataFrame,
    start: str | None,
    end: str | None,
) -> pd.DataFrame:
    if df.empty or (start is None and end is None):
        return df
    mask = pd.Series(True, index=df.index)
    if start is not None:
        start_ms = _date_to_utc_ms(date.fromisoformat(start))
        mask &= df["ts_ms"] >= start_ms
    if end is not None:
        end_excl_ms = _date_to_utc_ms(date.fromisoformat(end) + timedelta(days=1))
        mask &= df["ts_ms"] < end_excl_ms
    return df.loc[mask].reset_index(drop=True)


def download_dukascopy_bars(
    start: str,
    end: str,
    cache_dir: Path,
    symbol: str = "USATECHIDXUSD",
    interval_min: int = 1,
    price_scale: float = 1000.0,
) -> pd.DataFrame:
    """Download Dukascopy hourly .bi5 ticks with per-month 1m Parquet caching."""
    if interval_min < 1:
        raise ValueError(f"interval_min must be >= 1, got {interval_min}")
    start_dt = date.fromisoformat(start)
    end_dt = date.fromisoformat(end)
    if start_dt > end_dt:
        raise ValueError(f"start ({start}) must be <= end ({end})")

    cache_path_dir = Path(cache_dir)
    cache_path_dir.mkdir(parents=True, exist_ok=True)

    month_frames: list[pd.DataFrame] = []
    year, month = start_dt.year, start_dt.month
    session: requests.Session | None = None

    try:
        while (year, month) <= (end_dt.year, end_dt.month):
            cache_file = cache_path_dir / f"{symbol}_{year:04d}-{month:02d}_1m.parquet"
            if cache_file.exists():
                month_frames.append(normalize_bars_df(pd.read_parquet(cache_file)))
            else:
                if session is None:
                    session = requests.Session()
                    session.__enter__()
                last_day_of_month = calendar.monthrange(year, month)[1]
                m_start = max(start_dt, date(year, month, 1))
                m_end = min(end_dt, date(year, month, last_day_of_month))
                hour_bars: list[pd.DataFrame] = []

                cur = m_start
                while cur <= m_end:
                    day_base_ms = _date_to_utc_ms(cur)
                    for hour in range(24):
                        url = (
                            f"https://datafeed.dukascopy.com/datafeed/{symbol}/"
                            f"{cur.year:04d}/{cur.month - 1:02d}/{cur.day:02d}/{hour:02d}h_ticks.bi5"
                        )
                        resp = session.get(url, timeout=20)
                        if resp.status_code == 404 or not resp.content:
                            continue
                        resp.raise_for_status()
                        hour_ticks = decode_dukascopy_bi5_ticks(
                            resp.content,
                            day_base_ms + hour * 3_600_000,
                            price_scale=price_scale,
                        )
                        if not hour_ticks.empty:
                            hour_bars.append(_ticks_to_1m_bars(hour_ticks))
                    cur += timedelta(days=1)

                month_df = (
                    normalize_bars_df(pd.concat(hour_bars, ignore_index=True))
                    if hour_bars
                    else _empty_bars_df()
                )
                month_df.to_parquet(cache_file, index=False)
                month_frames.append(month_df)

            if month == 12:
                year += 1
                month = 1
            else:
                month += 1
    finally:
        if session is not None:
            session.__exit__(None, None, None)

    combined = (
        normalize_bars_df(pd.concat(month_frames, ignore_index=True))
        if month_frames
        else _empty_bars_df()
    )
    filtered = _filter_date_range(combined, start, end)
    if interval_min > 1:
        return resample_bars(filtered, interval_min)
    return filtered


def load_or_build_parquet(
    interval_min: int,
    data_dir: Path,
    start: str | None = None,
    end: str | None = None,
) -> pd.DataFrame:
    """Load prebuilt interval Parquet or build/resample from cached 1m Parquet files."""
    if interval_min < 1:
        raise ValueError(f"interval_min must be >= 1, got {interval_min}")

    base = Path(data_dir)
    direct = base / f"bars_{interval_min}m.parquet"
    if direct.exists():
        df = normalize_bars_df(pd.read_parquet(direct))
        return _filter_date_range(df, start, end)

    one_min_direct = base / "bars_1m.parquet"
    if one_min_direct.exists():
        sources = [one_min_direct]
    else:
        sources = sorted(base.glob("*_1m.parquet"))

    if not sources:
        raise FileNotFoundError(
            f"No parquet market data found in {base} for interval {interval_min}m"
        )

    frames = [pd.read_parquet(p) for p in sources]
    df_1m = normalize_bars_df(pd.concat(frames, ignore_index=True))
    filtered = _filter_date_range(df_1m, start, end)
    if interval_min > 1:
        return resample_bars(filtered, interval_min)
    return filtered


def validate_bar_quality(df: pd.DataFrame) -> dict:
    """Compute integrity metrics for an OHLCV bar DataFrame."""
    if df.empty:
        return {
            "rows": 0,
            "monotonic": True,
            "duplicate_ts": 0,
            "nan_rows": 0,
            "invalid_ohlc": 0,
            "max_gap_minutes": 0.0,
            "start_utc": None,
            "end_utc": None,
        }

    ts = df["ts_ms"]
    monotonic = bool(ts.is_monotonic_increasing)
    duplicate_ts = int(ts.duplicated().sum())
    nan_rows = int(df[BAR_COLUMNS].isna().any(axis=1).sum())

    ohlc = df[["open", "high", "low", "close"]]
    complete_ohlc = ~ohlc.isna().any(axis=1)
    bad_geom = (
        (ohlc["high"] < ohlc["low"])
        | (ohlc["high"] < ohlc["open"])
        | (ohlc["high"] < ohlc["close"])
        | (ohlc["low"] > ohlc["open"])
        | (ohlc["low"] > ohlc["close"])
    )
    invalid_ohlc = int((complete_ohlc & bad_geom).sum())

    valid_ts = ts.dropna().astype("int64").sort_values()
    if len(valid_ts) >= 2:
        max_gap_minutes = float(valid_ts.diff().dropna().max() / 60_000.0)
    else:
        max_gap_minutes = 0.0

    if not valid_ts.empty:
        start_utc = pd.Timestamp(int(valid_ts.iloc[0]), unit="ms", tz="UTC").isoformat()
        end_utc = pd.Timestamp(int(valid_ts.iloc[-1]), unit="ms", tz="UTC").isoformat()
    else:
        start_utc = None
        end_utc = None

    return {
        "rows": int(len(df)),
        "monotonic": monotonic,
        "duplicate_ts": duplicate_ts,
        "nan_rows": nan_rows,
        "invalid_ohlc": invalid_ohlc,
        "max_gap_minutes": max_gap_minutes,
        "start_utc": start_utc,
        "end_utc": end_utc,
    }
