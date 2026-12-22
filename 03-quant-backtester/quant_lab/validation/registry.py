"""Append-only JSONL experiment registry separating selection and diagnostic trials."""

from datetime import datetime, timezone
import json
import math
from pathlib import Path
from typing import Any, Literal
import uuid

import numpy as np

from quant_lab.validation.data_splits import SplitName

RunType = Literal["selection", "diagnostic"]
_VALID_RUN_TYPES = ("selection", "diagnostic")
_VALID_SPLITS = ("IS", "WF", "OOS")


def _sanitize_json(obj: Any) -> Any:
    """Recursively replace non-finite floats with None and unwrap NumPy scalars/Paths."""
    if isinstance(obj, np.generic):
        return _sanitize_json(obj.item())
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _sanitize_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_json(v) for v in obj]
    if isinstance(obj, Path):
        return str(obj)
    return obj


def _json_default(obj: Any) -> Any:
    if isinstance(obj, np.generic):
        val = obj.item()
        if isinstance(val, float) and not math.isfinite(val):
            return None
        return val
    if isinstance(obj, Path):
        return str(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


class ExperimentRegistry:
    """Append-only JSONL log tracking research selection trials and diagnostics."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def log_run(
        self,
        *,
        run_type: RunType,
        split: SplitName,
        params: dict[str, Any],
        metrics: dict[str, Any],
        tag: str,
        script_hash: str = "",
    ) -> str:
        """Append a run record to the JSONL registry and return its unique run_id."""
        if run_type not in _VALID_RUN_TYPES:
            raise ValueError(f"Invalid run_type {run_type!r}; expected one of {_VALID_RUN_TYPES}")
        if split not in _VALID_SPLITS:
            raise ValueError(f"Invalid split {split!r}; expected one of {_VALID_SPLITS}")

        run_id = uuid.uuid4().hex
        record = {
            "run_id": run_id,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "run_type": run_type,
            "split": split,
            "is_oos": split == "OOS",
            "tag": tag,
            "script_hash": script_hash,
            "params": params,
            "metrics": metrics,
        }
        sanitized = _sanitize_json(record)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(sanitized, allow_nan=False, default=_json_default) + "\n")
        return run_id

    def load_all(self) -> list[dict[str, Any]]:
        """Load all logged experiment records in append order."""
        if not self.path.exists():
            return []
        records: list[dict[str, Any]] = []
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                stripped = line.strip()
                if stripped:
                    records.append(json.loads(stripped))
        return records

    def selection_trial_count(self) -> int:
        """Count only optimization/selection runs contributing to multiple-testing bias."""
        return sum(1 for row in self.load_all() if row.get("run_type") == "selection")
