"""NY DST calendar clock, quarterly session windows, and mutable HTF level state."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Literal

LevelKind = Literal[
    "PDH",
    "PDL",
    "ASIA_H",
    "ASIA_L",
    "LONDON_H",
    "LONDON_L",
    "NY_Q1_H",
    "NY_Q1_L",
    "NY_AM_H",
    "NY_AM_L",
    "H1_SWING_H",
    "H1_SWING_L",
    "H4_SWING_H",
    "H4_SWING_L",
    "H1_FVG_BULL",
    "H1_FVG_BEAR",
]

LevelSide = Literal["HIGH", "LOW", "BULL_ZONE", "BEAR_ZONE"]

SessionBlock = Literal[
    "ASIA",
    "LONDON",
    "NY_Q1",
    "NY_AM",
    "NY_MIDDAY",
    "NY_PM",
    "AFTER_HOURS",
]


def civil_from_days(z_days: int) -> tuple[int, int, int]:
    """Convert Unix epoch day count to Gregorian (year, month, day)."""
    z = z_days + 719468
    era = z // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = mp + (3 if mp < 10 else -9)
    y = yoe + era * 400 + (1 if m <= 2 else 0)
    return y, m, d


def qt_day_date_str(qt_day_id: int) -> str:
    """Format a NY quarterly trading day epoch id as ISO YYYY-MM-DD."""
    y, m, d = civil_from_days(qt_day_id)
    return f"{y:04d}-{m:02d}-{d:02d}"


def date_to_utc_ms(date_str: str, *, end_of_day: bool = False) -> int:
    """Convert ISO YYYY-MM-DD date to UTC epoch ms (exclusive next-day 00:00 UTC if end_of_day=True)."""
    d = date.fromisoformat(date_str)
    if end_of_day:
        d = d + timedelta(days=1)
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp() * 1000)


def get_us_eastern_offset(ts_sec: int) -> int:
    """Return US Eastern UTC offset (-4 EDT or -5 EST) matching Quarterly BPQO."""
    days = ts_sec // 86400
    utc_hour = (ts_sec % 86400) // 3600
    dow = (days + 4) % 7

    _, m, d = civil_from_days(days)
    if m < 3 or m > 11:
        return -5
    if m > 3 and m < 11:
        return -4

    prev_sun = d - dow
    if m == 3:
        if prev_sun < 8:
            return -5
        if dow == 0 and d <= 14:
            return -4 if utc_hour >= 7 else -5
        return -4

    if prev_sun <= 0:
        return -4
    if dow == 0 and d <= 7:
        return -4 if utc_hour < 6 else -5
    return -5


@dataclass
class HTFLevel:
    """Mutable higher-timeframe or session level owned by its tracker/aggregator."""

    level_id: str
    kind: LevelKind
    side: LevelSide
    low: float
    high: float
    created_ts_ms: int
    age_bars: int = 0
    consumed: bool = False
    mitigated: bool = False

    @property
    def price(self) -> float:
        if self.side == "HIGH":
            return self.high
        if self.side == "LOW":
            return self.low
        return (self.low + self.high) * 0.5


@dataclass(frozen=True)
class SessionInfo:
    """Immutable NY session classification for a single bar timestamp."""

    qt_day_id: int
    ny_hour: int
    ny_minute: int
    ny_date: str
    quarter_90m: int
    session_block: SessionBlock
    is_eod_flat: bool


def classify_session_block(ny_min_of_day: int) -> SessionBlock:
    if ny_min_of_day >= 1080:
        return "ASIA"
    if ny_min_of_day < 360:
        return "LONDON"
    if ny_min_of_day < 450:
        return "NY_Q1"
    if ny_min_of_day < 720:
        return "NY_AM"
    if ny_min_of_day < 810:
        return "NY_MIDDAY"
    if ny_min_of_day < 930:
        return "NY_PM"
    return "AFTER_HOURS"


def _make_pair(
    qt_day_id: int,
    high_kind: LevelKind,
    low_kind: LevelKind,
    high_val: float,
    low_val: float,
    created_ts_ms: int,
) -> tuple[HTFLevel, HTFLevel]:
    return (
        HTFLevel(
            level_id=f"{high_kind}_{qt_day_id}",
            kind=high_kind,
            side="HIGH",
            low=high_val,
            high=high_val,
            created_ts_ms=created_ts_ms,
        ),
        HTFLevel(
            level_id=f"{low_kind}_{qt_day_id}",
            kind=low_kind,
            side="LOW",
            low=low_val,
            high=low_val,
            created_ts_ms=created_ts_ms,
        ),
    )


class SessionTracker:
    """Causal tracker for NY quarterly trading days, TDO, and completed session levels."""

    def __init__(self) -> None:
        self._cur_qt_day_id: int | None = None

        self.tdo: float | None = None
        self.pdh: float | None = None
        self.pdl: float | None = None
        self.asia_high: float | None = None
        self.asia_low: float | None = None
        self.london_high: float | None = None
        self.london_low: float | None = None
        self.ny_q1_high: float | None = None
        self.ny_q1_low: float | None = None
        self.ny_am_high: float | None = None
        self.ny_am_low: float | None = None

        self._cur_day_high: float | None = None
        self._cur_day_low: float | None = None
        self._cur_asia_high: float | None = None
        self._cur_asia_low: float | None = None
        self._cur_london_high: float | None = None
        self._cur_london_low: float | None = None
        self._cur_ny_q1_high: float | None = None
        self._cur_ny_q1_low: float | None = None
        self._cur_ny_am_high: float | None = None
        self._cur_ny_am_low: float | None = None

        self._pdh_lvl: HTFLevel | None = None
        self._pdl_lvl: HTFLevel | None = None
        self._asia_h_lvl: HTFLevel | None = None
        self._asia_l_lvl: HTFLevel | None = None
        self._london_h_lvl: HTFLevel | None = None
        self._london_l_lvl: HTFLevel | None = None
        self._ny_q1_h_lvl: HTFLevel | None = None
        self._ny_q1_l_lvl: HTFLevel | None = None
        self._ny_am_h_lvl: HTFLevel | None = None
        self._ny_am_l_lvl: HTFLevel | None = None

    def _roll_day(self, new_qt_day_id: int, ts_ms: int) -> None:
        if self._cur_day_high is not None and self._cur_day_low is not None:
            self.pdh = self._cur_day_high
            self.pdl = self._cur_day_low
            self._pdh_lvl, self._pdl_lvl = _make_pair(
                new_qt_day_id, "PDH", "PDL", self.pdh, self.pdl, ts_ms
            )

        self.tdo = None
        self.asia_high = None
        self.asia_low = None
        self.london_high = None
        self.london_low = None
        self.ny_q1_high = None
        self.ny_q1_low = None
        self.ny_am_high = None
        self.ny_am_low = None

        self._cur_day_high = None
        self._cur_day_low = None
        self._cur_asia_high = None
        self._cur_asia_low = None
        self._cur_london_high = None
        self._cur_london_low = None
        self._cur_ny_q1_high = None
        self._cur_ny_q1_low = None
        self._cur_ny_am_high = None
        self._cur_ny_am_low = None

        self._asia_h_lvl = None
        self._asia_l_lvl = None
        self._london_h_lvl = None
        self._london_l_lvl = None
        self._ny_q1_h_lvl = None
        self._ny_q1_l_lvl = None
        self._ny_am_h_lvl = None
        self._ny_am_l_lvl = None

    def update(
        self,
        ts_ms: int,
        open_: float,
        high: float,
        low: float,
        close: float,
    ) -> SessionInfo:
        del close
        ts_sec = ts_ms // 1000
        offset = get_us_eastern_offset(ts_sec)
        ny_sec = ts_sec + offset * 3600
        ny_days = ny_sec // 86400
        ny_sec_in_day = ny_sec % 86400
        ny_hour = ny_sec_in_day // 3600
        ny_minute = (ny_sec_in_day % 3600) // 60
        y, m, d = civil_from_days(ny_days)
        ny_date = f"{y:04d}-{m:02d}-{d:02d}"

        shifted_sec = ny_sec + 21600
        qt_day_id = shifted_sec // 86400
        quarter_90m = ((shifted_sec % 21600) // 5400) + 1
        ny_min_of_day = ny_hour * 60 + ny_minute
        session_block = classify_session_block(ny_min_of_day)
        is_eod_flat = 960 <= ny_min_of_day < 1080

        if self._cur_qt_day_id is not None and qt_day_id != self._cur_qt_day_id:
            self._roll_day(qt_day_id, ts_ms)
        self._cur_qt_day_id = qt_day_id

        # Publish completed intraday sessions strictly before accumulating the new bar
        if ny_min_of_day < 1080:
            if self.tdo is None:
                self.tdo = open_
            if (
                self.asia_high is None
                and self._cur_asia_high is not None
                and self._cur_asia_low is not None
            ):
                self.asia_high = self._cur_asia_high
                self.asia_low = self._cur_asia_low
                self._asia_h_lvl, self._asia_l_lvl = _make_pair(
                    qt_day_id, "ASIA_H", "ASIA_L", self.asia_high, self.asia_low, ts_ms
                )
        if 360 <= ny_min_of_day < 1080:
            if (
                self.london_high is None
                and self._cur_london_high is not None
                and self._cur_london_low is not None
            ):
                self.london_high = self._cur_london_high
                self.london_low = self._cur_london_low
                self._london_h_lvl, self._london_l_lvl = _make_pair(
                    qt_day_id,
                    "LONDON_H",
                    "LONDON_L",
                    self.london_high,
                    self.london_low,
                    ts_ms,
                )
        if 450 <= ny_min_of_day < 1080:
            if (
                self.ny_q1_high is None
                and self._cur_ny_q1_high is not None
                and self._cur_ny_q1_low is not None
            ):
                self.ny_q1_high = self._cur_ny_q1_high
                self.ny_q1_low = self._cur_ny_q1_low
                self._ny_q1_h_lvl, self._ny_q1_l_lvl = _make_pair(
                    qt_day_id,
                    "NY_Q1_H",
                    "NY_Q1_L",
                    self.ny_q1_high,
                    self.ny_q1_low,
                    ts_ms,
                )
        if 720 <= ny_min_of_day < 1080:
            if (
                self.ny_am_high is None
                and self._cur_ny_am_high is not None
                and self._cur_ny_am_low is not None
            ):
                self.ny_am_high = self._cur_ny_am_high
                self.ny_am_low = self._cur_ny_am_low
                self._ny_am_h_lvl, self._ny_am_l_lvl = _make_pair(
                    qt_day_id,
                    "NY_AM_H",
                    "NY_AM_L",
                    self.ny_am_high,
                    self.ny_am_low,
                    ts_ms,
                )

        # Accumulate full trading day range
        if self._cur_day_high is None or high > self._cur_day_high:
            self._cur_day_high = high
        if self._cur_day_low is None or low < self._cur_day_low:
            self._cur_day_low = low

        # Accumulate active session range
        if session_block == "ASIA":
            if self._cur_asia_high is None or high > self._cur_asia_high:
                self._cur_asia_high = high
            if self._cur_asia_low is None or low < self._cur_asia_low:
                self._cur_asia_low = low
        elif session_block == "LONDON":
            if self._cur_london_high is None or high > self._cur_london_high:
                self._cur_london_high = high
            if self._cur_london_low is None or low < self._cur_london_low:
                self._cur_london_low = low
        elif session_block == "NY_Q1":
            if self._cur_ny_q1_high is None or high > self._cur_ny_q1_high:
                self._cur_ny_q1_high = high
            if self._cur_ny_q1_low is None or low < self._cur_ny_q1_low:
                self._cur_ny_q1_low = low
        elif session_block == "NY_AM":
            if self._cur_ny_am_high is None or high > self._cur_ny_am_high:
                self._cur_ny_am_high = high
            if self._cur_ny_am_low is None or low < self._cur_ny_am_low:
                self._cur_ny_am_low = low

        return SessionInfo(
            qt_day_id=qt_day_id,
            ny_hour=ny_hour,
            ny_minute=ny_minute,
            ny_date=ny_date,
            quarter_90m=quarter_90m,
            session_block=session_block,
            is_eod_flat=is_eod_flat,
        )

    def active_session_levels(self, for_ny_pm: bool = False) -> list[HTFLevel]:
        """Return completed, non-consumed mutable session levels."""
        candidates: list[HTFLevel | None] = [
            self._pdh_lvl,
            self._pdl_lvl,
            self._asia_h_lvl,
            self._asia_l_lvl,
            self._london_h_lvl,
            self._london_l_lvl,
            self._ny_q1_h_lvl,
            self._ny_q1_l_lvl,
        ]
        if for_ny_pm:
            candidates.extend([self._ny_am_h_lvl, self._ny_am_l_lvl])
        return [lvl for lvl in candidates if lvl is not None and not lvl.consumed]
