"""Canonical dataset split boundaries and hard Locked OOS guard."""

from datetime import date
import re
from typing import Literal

SplitName = Literal["IS", "WF", "OOS"]

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_SPLIT_RANGES: dict[SplitName, tuple[str, str]] = {
    "IS": ("2020-01-01", "2023-12-31"),
    "WF": ("2024-01-01", "2024-12-31"),
    "OOS": ("2025-01-01", "2026-12-20"),
}

_IS_END = _SPLIT_RANGES["IS"][1]
_OOS_START = _SPLIT_RANGES["OOS"][0]


class OOSLockError(RuntimeError):
    """Raised when an unapproved operation attempts to touch the Locked OOS split."""


def _validate_iso_date(value: str, label: str) -> date:
    if not isinstance(value, str) or not _ISO_DATE_RE.fullmatch(value):
        raise ValueError(f"{label} must be an ISO YYYY-MM-DD date string, got {value!r}")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{label} is not a valid ISO calendar date: {value!r}") from exc


def get_split_range(split: SplitName) -> tuple[str, str]:
    """Return the inclusive (start, end) ISO date range for a named split."""
    if split not in _SPLIT_RANGES:
        raise ValueError(f"Unknown split {split!r}; expected one of {tuple(_SPLIT_RANGES)}")
    return _SPLIT_RANGES[split]


def assert_range_allowed(
    start: str,
    end: str,
    *,
    allow_oos: bool = False,
    unlock_reason: str | None = None,
) -> SplitName:
    """Validate a date range and block Locked OOS access unless explicitly unlocked."""
    start_dt = _validate_iso_date(start, "start")
    end_dt = _validate_iso_date(end, "end")
    if start_dt > end_dt:
        raise ValueError(f"start date ({start}) must be <= end date ({end})")

    if end >= _OOS_START:
        has_reason = isinstance(unlock_reason, str) and bool(unlock_reason.strip())
        if allow_oos is True and has_reason:
            return "OOS"
        raise OOSLockError(
            f"Date range {start}..{end} touches Locked OOS (>= {_OOS_START}). "
            "Pass allow_oos=True and a non-empty unlock_reason only for authorized evaluation."
        )

    if end <= _IS_END:
        return "IS"
    return "WF"
