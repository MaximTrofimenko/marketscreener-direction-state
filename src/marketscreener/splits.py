"""Temporal splits use forecast availability and actual label availability."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .common import MINUTE_MS, ValidationError, load_json, require_int, utc_ms


@dataclass(frozen=True)
class SplitPlan:
    intervals: dict[str, tuple[int, int]]
    embargo_ms: int
    bar_interval_ms: int = MINUTE_MS
    lookback_steps: int = 64

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "SplitPlan":
        if data.get("schema_version") != "1.0.0" or data.get("timezone") != "UTC":
            raise ValidationError("Unsupported split schema or timezone")
        if data.get("timestamp_semantics") != "bar_open":
            raise ValidationError("This contract currently supports bar_open timestamps only")
        bar_ms = require_int(data.get("bar_interval_ms"), "bar_interval_ms")
        lookback = require_int(data.get("lookback_steps"), "lookback_steps")
        horizon = require_int(data.get("label_horizon_bars"), "label_horizon_bars")
        embargo = require_int(data.get("embargo_minutes_after_start"), "embargo_minutes_after_start")
        if bar_ms != MINUTE_MS or lookback != 64 or horizon < 1 or embargo < 0:
            raise ValidationError("Expected 1m bars, 64 input steps, positive horizon and nonnegative embargo")
        intervals = {}
        previous_end = None
        for name in ("train", "validation", "test"):
            try:
                start, end = utc_ms(data[name]["start"]), utc_ms(data[name]["end"])
            except (KeyError, TypeError) as exc:
                raise ValidationError(f"Missing split boundaries: {name}") from exc
            if start >= end or (previous_end is not None and start < previous_end):
                raise ValidationError("Temporal splits must be nonempty, ordered and disjoint")
            if name != "train" and start + embargo * MINUTE_MS >= end:
                raise ValidationError("Embargo leaves an empty split")
            intervals[name] = (start, end)
            previous_end = end
        return cls(intervals, embargo * MINUTE_MS, bar_ms, lookback)

    @classmethod
    def load(cls, path: str | Path) -> "SplitPlan":
        return cls.from_dict(load_json(path))

    def reason(self, record: Any, split: str) -> str | None:
        """Return an exclusion reason, or None for an eligible labelled example.

        Feature warmup may use previous observed history. Future label support
        must finish strictly before the end of this split.
        """
        if split not in self.intervals:
            raise ValidationError(f"Unknown split: {split}")
        start, end = self.intervals[split]
        as_of = record.timestamp + self.bar_interval_ms
        if not start <= as_of < end:
            return "outside_split"
        if split != "train" and as_of < start + self.embargo_ms:
            return "embargo"
        if not record.eligible:
            return record.exclusion_reason or "ineligible"
        if record.label_available_timestamp is None:
            raise ValidationError("Eligible labels require label_available_timestamp")
        if record.label_available_timestamp >= end:
            return "purged_label_crosses_split_end"
        return None
