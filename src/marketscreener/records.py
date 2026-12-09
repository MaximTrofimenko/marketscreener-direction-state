"""Strict, sorted CSV exchange contracts between team members."""

from __future__ import annotations

import csv
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .common import CLASSES, MINUTE_MS, ValidationError, require_int

LABEL_COLUMNS = ("symbol", "timestamp", "label", "label_available_timestamp", "segment_id", "eligible", "exclusion_reason")
PREDICTION_COLUMNS = ("symbol", "timestamp", "model_version", "feature_schema_version", "status", "prediction", "p_sell_hold", "p_neutral", "p_buy_hold", "reason")
STATUSES = ("OK", "WARMUP", "STALE", "INVALID", "MODEL_UNAVAILABLE", "ERROR")


@dataclass(frozen=True)
class LabelRecord:
    symbol: str
    timestamp: int
    label: int | None
    label_available_timestamp: int | None
    segment_id: str
    eligible: bool
    exclusion_reason: str

    @property
    def key(self) -> tuple[str, int]:
        return self.symbol, self.timestamp


@dataclass(frozen=True)
class PredictionRecord:
    symbol: str
    timestamp: int
    model_version: str
    feature_schema_version: str
    status: str
    prediction: int | None
    probabilities: tuple[float, float, float] | None
    reason: str

    @property
    def key(self) -> tuple[str, int]:
        return self.symbol, self.timestamp


def _rows(path: str | Path, columns: tuple[str, ...]) -> Iterator[tuple[int, dict[str, str]]]:
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if tuple(reader.fieldnames or ()) != columns:
            raise ValidationError(f"{path}: expected exact CSV header {columns}")
        previous = None
        for line, row in enumerate(reader, 2):
            if None in row or any(value is None for value in row.values()):
                raise ValidationError(f"{path}:{line}: ragged CSV row")
            symbol = row["symbol"]
            if not symbol or symbol != symbol.strip():
                raise ValidationError(f"{path}:{line}: empty or padded symbol")
            timestamp = require_int(row["timestamp"], "timestamp")
            if timestamp < 0 or timestamp % MINUTE_MS:
                raise ValidationError(f"{path}:{line}: timestamp must be on UTC minute grid")
            key = (symbol, timestamp)
            if previous is not None and key <= previous:
                raise ValidationError(f"{path}:{line}: duplicate or unsorted key {key}")
            previous = key
            yield line, row


def read_labels(path: str | Path) -> Iterator[LabelRecord]:
    for line, row in _rows(path, LABEL_COLUMNS):
        if row["eligible"] not in ("true", "false"):
            raise ValidationError(f"{path}:{line}: eligible must be true or false")
        eligible = row["eligible"] == "true"
        label = require_int(row["label"], "label") if row["label"] else None
        available = require_int(row["label_available_timestamp"], "label_available_timestamp") if row["label_available_timestamp"] else None
        timestamp = int(row["timestamp"])
        if label is not None and label not in CLASSES:
            raise ValidationError(f"{path}:{line}: unsupported class {label}")
        if available is not None and (available < timestamp + MINUTE_MS or available % MINUTE_MS):
            raise ValidationError(f"{path}:{line}: invalid label availability")
        if not row["segment_id"]:
            raise ValidationError(f"{path}:{line}: segment_id is required")
        if eligible and (label is None or available is None or row["exclusion_reason"]):
            raise ValidationError(f"{path}:{line}: eligible label needs class, availability and no exclusion reason")
        if not eligible and not row["exclusion_reason"]:
            raise ValidationError(f"{path}:{line}: ineligible label needs exclusion_reason")
        yield LabelRecord(row["symbol"], timestamp, label, available, row["segment_id"], eligible, row["exclusion_reason"])


def read_predictions(path: str | Path, tolerance: float = 1e-6) -> Iterator[PredictionRecord]:
    version = schema = None
    for line, row in _rows(path, PREDICTION_COLUMNS):
        if not row["model_version"] or not row["feature_schema_version"]:
            raise ValidationError(f"{path}:{line}: model and feature schema versions are required")
        if version is None:
            version, schema = row["model_version"], row["feature_schema_version"]
        if (row["model_version"], row["feature_schema_version"]) != (version, schema):
            raise ValidationError(f"{path}:{line}: mixed model or feature schema versions")
        status = row["status"]
        if status not in STATUSES:
            raise ValidationError(f"{path}:{line}: unsupported status {status!r}")
        raw_probabilities = [row[k] for k in PREDICTION_COLUMNS[6:9]]
        prediction = probabilities = None
        if status == "OK":
            prediction = require_int(row["prediction"], "prediction")
            if prediction not in CLASSES:
                raise ValidationError(f"{path}:{line}: unsupported prediction")
            try:
                probabilities = tuple(float(value) for value in raw_probabilities)
            except ValueError as exc:
                raise ValidationError(f"{path}:{line}: missing/invalid probability") from exc
            if not all(math.isfinite(value) and 0 <= value <= 1 for value in probabilities):
                raise ValidationError(f"{path}:{line}: probabilities must be finite and within [0,1]")
            if abs(sum(probabilities) - 1) > tolerance:
                raise ValidationError(f"{path}:{line}: probabilities must sum to 1")
        elif row["prediction"] or any(raw_probabilities) or not row["reason"]:
            raise ValidationError(f"{path}:{line}: non-OK status requires empty prediction/probabilities and a reason")
        yield PredictionRecord(row["symbol"], int(row["timestamp"]), row["model_version"], row["feature_schema_version"], status, prediction, probabilities, row["reason"])
