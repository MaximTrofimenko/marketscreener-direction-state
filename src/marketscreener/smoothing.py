"""Causal smoothing of class probabilities between neighbouring minutes of one instrument.

smoothed[t] = alpha * model[t] + (1 - alpha) * smoothed[t - 1 minute]

The chain restarts when the previous minute is absent, so nothing crosses a gap. The online
service and the offline CSV use the same class. Smoothed output has its own model version.

    python -m marketscreener.smoothing --alpha 0.5 --input data/predictions/validation-model.csv \
        --output data/predictions/validation-model-ema.csv
"""

from __future__ import annotations

import argparse
import csv
import threading
from pathlib import Path

from .common import CLASSES, MINUTE_MS, ValidationError
from .records import PREDICTION_COLUMNS, read_predictions

KEEP_MINUTES = 16


def smoothed_version(model_version: str, alpha: float) -> str:
    return f"{model_version}+ema{alpha:g}"


class Smoother:
    def __init__(self, alpha: float):
        if isinstance(alpha, bool) or not isinstance(alpha, (int, float)) or not 0 < alpha <= 1:
            raise ValidationError("smoothing alpha must be in (0, 1]")
        self.alpha = float(alpha)
        self._history: dict[str, dict[int, tuple[float, ...]]] = {}
        self._lock = threading.Lock()

    def apply(self, symbol: str, timestamp: int, probabilities) -> list[float]:
        """Repeating the same window gives the same answer: only the previous minute is used."""
        with self._lock:
            history = self._history.setdefault(symbol, {})
            previous = history.get(timestamp - MINUTE_MS)
            current = tuple(probabilities) if previous is None else tuple(
                self.alpha * new + (1 - self.alpha) * old
                for new, old in zip(probabilities, previous, strict=True))
            history[timestamp] = current
            while len(history) > KEEP_MINUTES:
                del history[min(history)]
        return list(current)


def argmax_class(probabilities) -> int:
    """Same tie rule as numpy.argmax in the model path: the first maximum wins."""
    return CLASSES[max(range(3), key=lambda i: probabilities[i])]


def smooth_file(source: Path, output: Path, alpha: float) -> int:
    if source.resolve() == output.resolve():
        raise ValidationError("Output must differ from the input predictions")
    smoother, rows = Smoother(alpha), 0
    temporary = output.with_name(output.name + ".tmp")
    output.parent.mkdir(parents=True, exist_ok=True)
    with temporary.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(PREDICTION_COLUMNS)
        for record in read_predictions(source):
            version = smoothed_version(record.model_version, alpha)
            head = (record.symbol, record.timestamp, version, record.feature_schema_version, record.status)
            if record.status == "OK":
                values = smoother.apply(record.symbol, record.timestamp, record.probabilities)
                writer.writerow((*head, argmax_class(values), *map(repr, values), record.reason))
            else:
                writer.writerow((*head, "", "", "", "", record.reason))
            rows += 1
    temporary.replace(output)
    return rows


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Smooth a validation prediction CSV")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--alpha", type=float, required=True)
    args = parser.parse_args(argv)
    print(f"rows: {smooth_file(args.input, args.output, args.alpha)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
