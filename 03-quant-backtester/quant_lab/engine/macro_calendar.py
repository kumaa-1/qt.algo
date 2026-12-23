"""Official US macroeconomic release calendar (BLS CPI, BLS NFP, Scheduled FOMC) 2020-2026.

All dates are verified against official U.S. Bureau of Labor Statistics (bls.gov)
and Federal Reserve (federalreserve.gov) release schedules.

Causal discipline:
- Only pre-scheduled official releases are included (unscheduled emergency FOMC
  rate cuts in March 2020 are deliberately omitted because they were not known
  in advance).
- CPI and NFP (Employment Situation) release at 08:30 ET (ny_min_of_day = 510).
- Scheduled FOMC monetary policy statements release at 14:00 ET (ny_min_of_day = 840),
  followed by the Chair press conference at 14:30 ET.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Any, Literal

from quant_lab.engine.sessions import civil_from_days, get_us_eastern_offset
from quant_lab.strategies.base import TradeRecord

MacroBlackoutMode = Literal["none", "window_flat", "session_block", "full_day"]

# BLS Consumer Price Index (CPI) release dates at 08:30 ET (2020-2026)
CPI_DATES: frozenset[str] = frozenset(
    {
        # 2020
        "2020-01-14",
        "2020-02-13",
        "2020-03-11",
        "2020-04-10",
        "2020-05-12",
        "2020-06-10",
        "2020-07-14",
        "2020-08-12",
        "2020-09-11",
        "2020-10-13",
        "2020-11-12",
        "2020-12-10",
        # 2021
        "2021-01-13",
        "2021-02-10",
        "2021-03-10",
        "2021-04-13",
        "2021-05-12",
        "2021-06-10",
        "2021-07-13",
        "2021-08-11",
        "2021-09-14",
        "2021-10-13",
        "2021-11-10",
        "2021-12-10",
        # 2022
        "2022-01-12",
        "2022-02-10",
        "2022-03-10",
        "2022-04-12",
        "2022-05-11",
        "2022-06-10",
        "2022-07-13",
        "2022-08-10",
        "2022-09-13",
        "2022-10-13",
        "2022-11-10",
        "2022-12-13",
        # 2023
        "2023-01-12",
        "2023-02-14",
        "2023-03-14",
        "2023-04-12",
        "2023-05-10",
        "2023-06-13",
        "2023-07-12",
        "2023-08-10",
        "2023-09-13",
        "2023-10-12",
        "2023-11-14",
        "2023-12-12",
        # 2024
        "2024-01-11",
        "2024-02-13",
        "2024-03-12",
        "2024-04-10",
        "2024-05-15",
        "2024-06-12",
        "2024-07-11",
        "2024-08-14",
        "2024-09-11",
        "2024-10-10",
        "2024-11-13",
        "2024-12-11",
        # 2025 (Oct 2025 CPI not published due to federal appropriations lapse)
        "2025-01-15",
        "2025-02-12",
        "2025-03-12",
        "2025-04-10",
        "2025-05-13",
        "2025-06-11",
        "2025-07-15",
        "2025-08-12",
        "2025-09-11",
        "2025-10-24",
        "2025-12-18",
        # 2026
        "2026-01-13",
        "2026-02-13",
        "2026-03-11",
        "2026-04-10",
        "2026-05-12",
        "2026-06-10",
        "2026-07-14",
        "2026-08-12",
        "2026-09-11",
        "2026-10-14",
        "2026-11-10",
        "2026-12-10",
    }
)

# BLS Employment Situation (Nonfarm Payrolls / NFP) release dates at 08:30 ET (2020-2026)
NFP_DATES: frozenset[str] = frozenset(
    {
        # 2020
        "2020-01-10",
        "2020-02-07",
        "2020-03-06",
        "2020-04-03",
        "2020-05-08",
        "2020-06-05",
        "2020-07-02",
        "2020-08-07",
        "2020-09-04",
        "2020-10-02",
        "2020-11-06",
        "2020-12-04",
        # 2021
        "2021-01-08",
        "2021-02-05",
        "2021-03-05",
        "2021-04-02",
        "2021-05-07",
        "2021-06-04",
        "2021-07-02",
        "2021-08-06",
        "2021-09-03",
        "2021-10-08",
        "2021-11-05",
        "2021-12-03",
        # 2022
        "2022-01-07",
        "2022-02-04",
        "2022-03-04",
        "2022-04-01",
        "2022-05-06",
        "2022-06-03",
        "2022-07-08",
        "2022-08-05",
        "2022-09-02",
        "2022-10-07",
        "2022-11-04",
        "2022-12-02",
        # 2023
        "2023-01-06",
        "2023-02-03",
        "2023-03-10",
        "2023-04-07",
        "2023-05-05",
        "2023-06-02",
        "2023-07-07",
        "2023-08-04",
        "2023-09-01",
        "2023-10-06",
        "2023-11-03",
        "2023-12-08",
        # 2024
        "2024-01-05",
        "2024-02-02",
        "2024-03-08",
        "2024-04-05",
        "2024-05-03",
        "2024-06-07",
        "2024-07-05",
        "2024-08-02",
        "2024-09-06",
        "2024-10-04",
        "2024-11-01",
        "2024-12-06",
        # 2025 (Oct 2025 NFP not published due to federal appropriations lapse)
        "2025-01-10",
        "2025-02-07",
        "2025-03-07",
        "2025-04-04",
        "2025-05-02",
        "2025-06-06",
        "2025-07-03",
        "2025-08-01",
        "2025-09-05",
        "2025-11-20",
        "2025-12-16",
        # 2026
        "2026-01-09",
        "2026-02-11",
        "2026-03-06",
        "2026-04-03",
        "2026-05-08",
        "2026-06-05",
        "2026-07-02",
        "2026-08-07",
        "2026-09-04",
        "2026-10-02",
        "2026-11-06",
        "2026-12-04",
    }
)

# Scheduled Federal Reserve FOMC policy statement dates at 14:00 ET (2020-2026)
FOMC_DATES: frozenset[str] = frozenset(
    {
        # 2020 (regularly scheduled statements; unscheduled Mar 3/15 omitted causally)
        "2020-01-29",
        "2020-04-29",
        "2020-06-10",
        "2020-07-29",
        "2020-09-16",
        "2020-11-05",
        "2020-12-16",
        # 2021
        "2021-01-27",
        "2021-03-17",
        "2021-04-28",
        "2021-06-16",
        "2021-07-28",
        "2021-09-22",
        "2021-11-03",
        "2021-12-15",
        # 2022
        "2022-01-26",
        "2022-03-16",
        "2022-05-04",
        "2022-06-15",
        "2022-07-27",
        "2022-09-21",
        "2022-11-02",
        "2022-12-14",
        # 2023
        "2023-02-01",
        "2023-03-22",
        "2023-05-03",
        "2023-06-14",
        "2023-07-26",
        "2023-09-20",
        "2023-11-01",
        "2023-12-13",
        # 2024
        "2024-01-31",
        "2024-03-20",
        "2024-05-01",
        "2024-06-12",
        "2024-07-31",
        "2024-09-18",
        "2024-11-07",
        "2024-12-18",
        # 2025
        "2025-01-29",
        "2025-03-19",
        "2025-05-07",
        "2025-06-18",
        "2025-07-30",
        "2025-09-17",
        "2025-10-29",
        "2025-12-10",
        # 2026
        "2026-01-28",
        "2026-03-18",
        "2026-04-29",
        "2026-06-17",
        "2026-07-29",
        "2026-09-16",
        "2026-10-28",
        "2026-12-09",
    }
)

AM_MACRO_DATES: frozenset[str] = CPI_DATES | NFP_DATES
ALL_MACRO_DATES: frozenset[str] = CPI_DATES | NFP_DATES | FOMC_DATES

VALID_MACRO_BLACKOUT_MODES: frozenset[str] = frozenset(
    {"none", "window_flat", "session_block", "full_day"}
)


def is_macro_entry_blocked(mode: MacroBlackoutMode, ny_date: str, ny_min_of_day: int) -> bool:
    """Return True if a closed signal bar at (ny_date, ny_min_of_day) is blocked for new entries.

    Bar timestamps are bar-open times in NY wall-clock minutes:
    - CPI / NFP (08:30 ET = 510):
      * window_flat blocks [08:00, 08:45) -> bars opening 08:00, 08:15, 08:30
        (prevents fills at 08:15, 08:30, 08:45).
      * session_block blocks all NY_AM [07:30, 12:00) -> [450, 720).
    - FOMC (14:00 ET = 840, presser 14:30 ET):
      * window_flat blocks [13:30, 14:45) -> bars opening 13:30..14:30
        (prevents fills across 13:45..14:45).
      * session_block blocks all NY_PM [13:30, 15:30) -> [810, 930).
    - full_day blocks the entire trading day on any CPI, NFP, or FOMC date.
    """
    if mode == "none":
        return False
    if mode == "full_day":
        return ny_date in ALL_MACRO_DATES
    if mode == "session_block":
        if ny_date in AM_MACRO_DATES and 450 <= ny_min_of_day < 720:
            return True
        if ny_date in FOMC_DATES and 810 <= ny_min_of_day < 930:
            return True
        return False
    if mode == "window_flat":
        if ny_date in AM_MACRO_DATES and 480 <= ny_min_of_day < 525:
            return True
        if ny_date in FOMC_DATES and 810 <= ny_min_of_day < 885:
            return True
        return False
    raise ValueError(f"Unsupported macro_blackout_mode: {mode!r}")


def should_macro_flatten(mode: MacroBlackoutMode, ny_date: str, ny_min_of_day: int) -> bool:
    """Return True if an open position should flatten at bar open ahead of a scheduled release.

    Flattens 15 minutes before the release (at the 08:15 bar open ahead of 08:30 CPI/NFP,
    or at the 13:45 bar open ahead of 14:00 FOMC) to avoid binary gap-through-SL slippage.
    """
    if mode in ("none", "full_day"):
        return False
    if mode == "window_flat":
        if ny_date in AM_MACRO_DATES and 495 <= ny_min_of_day < 525:
            return True
        if ny_date in FOMC_DATES and 825 <= ny_min_of_day < 885:
            return True
        return False
    if mode == "session_block":
        if ny_date in AM_MACRO_DATES and 495 <= ny_min_of_day < 720:
            return True
        if ny_date in FOMC_DATES and 825 <= ny_min_of_day < 930:
            return True
        return False
    raise ValueError(f"Unsupported macro_blackout_mode: {mode!r}")


def _ny_date_from_ms(ts_ms: int) -> date:
    ts_sec = ts_ms // 1000
    offset = get_us_eastern_offset(ts_sec)
    ny_days = (ts_sec + offset * 3600) // 86400
    y, m, d = civil_from_days(ny_days)
    return date(y, m, d)


def _release_utc_ms(ny_date_str: str, hour_et: int, minute_et: int) -> int:
    d = date.fromisoformat(ny_date_str)
    naive_sec = int(
        datetime(d.year, d.month, d.day, hour_et, minute_et, tzinfo=timezone.utc).timestamp()
    )
    offset = get_us_eastern_offset(naive_sec + 5 * 3600)
    return (naive_sec - offset * 3600) * 1000


def count_news_window_violations(
    trades: list[TradeRecord],
    *,
    window_min: int = 5,
) -> list[dict[str, Any]]:
    """Audit trades for entries, exits, or open holds within +-window_min of CPI/NFP/FOMC releases."""
    if window_min < 0:
        raise ValueError(f"window_min must be >= 0, got {window_min}")

    window_ms = window_min * 60_000
    violations: list[dict[str, Any]] = []

    for trade in trades:
        start_d = _ny_date_from_ms(min(trade.entry_ts_ms, trade.exit_ts_ms))
        end_d = _ny_date_from_ms(max(trade.entry_ts_ms, trade.exit_ts_ms))
        cur_d = start_d
        while cur_d <= end_d:
            d_str = cur_d.isoformat()
            releases: list[tuple[str, int, int]] = []
            if d_str in CPI_DATES:
                releases.append(("CPI", 8, 30))
            if d_str in NFP_DATES:
                releases.append(("NFP", 8, 30))
            if d_str in FOMC_DATES:
                releases.append(("FOMC", 14, 0))

            for rel_type, hour_et, minute_et in releases:
                rel_ms = _release_utc_ms(d_str, hour_et, minute_et)
                if (
                    trade.entry_ts_ms <= rel_ms + window_ms
                    and trade.exit_ts_ms >= rel_ms - window_ms
                ):
                    violations.append(
                        {
                            "trade_id": trade.trade_id,
                            "release_type": rel_type,
                            "ny_date": d_str,
                            "release_ts_ms": rel_ms,
                            "entry_ts_ms": trade.entry_ts_ms,
                            "exit_ts_ms": trade.exit_ts_ms,
                        }
                    )
            cur_d += timedelta(days=1)

    return violations
