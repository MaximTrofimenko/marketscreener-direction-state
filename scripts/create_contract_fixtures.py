"""Create tiny synthetic contract examples, never training/quality evidence."""

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEST = ROOT / "fixtures/contracts"
LABELS = ["symbol", "timestamp", "label", "label_available_timestamp", "segment_id", "eligible", "exclusion_reason"]
PREDICTIONS = ["symbol", "timestamp", "model_version", "feature_schema_version", "status", "prediction", "p_sell_hold", "p_neutral", "p_buy_hold", "reason"]


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    base = int(datetime(2026, 10, 17, 12, tzinfo=timezone.utc).timestamp() * 1000)
    examples = [("TEST_A", i, label, prediction) for i, (label, prediction) in enumerate(zip(
        [-1, -1, 0, 0, 1, 1, 0, -1], [-1, 0, 0, 1, 1, 1, None, -1]))]
    examples += [("TEST_B", i, label, prediction) for i, (label, prediction) in enumerate(zip(
        [0, 1, 1, -1], [0, 1, None, -1]))]
    with (DEST / "labels.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(LABELS)
        for symbol, i, label, _ in examples:
            ts = base + i * 60_000
            writer.writerow([symbol, ts, label, ts + 11 * 60_000, symbol + "-segment-1", "true", ""])
    for kind in ["model", "majority", "rules"]:
        with (DEST / (kind + ".csv")).open("w", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(PREDICTIONS)
            for symbol, i, label, prediction in examples:
                if kind == "model" and symbol == "TEST_B" and prediction is None:
                    continue  # An intentionally missing response tests coverage.
                output = 0 if kind == "majority" else label if kind == "rules" else prediction
                if output is None:
                    writer.writerow([symbol, base + i * 60_000, kind + "-fixture-v1", "fixture-v1", "ERROR", "", "", "", "", "intentional_fixture_failure"])
                else:
                    writer.writerow([symbol, base + i * 60_000, kind + "-fixture-v1", "fixture-v1", "OK", output,
                                     *[int(output == value) for value in [-1, 0, 1]], ""])
    timestamps = [base - (63 - i) * 60_000 for i in range(64)]
    payload = {
        "schema_version": "1.0.0", "timeframe": "1m", "lookbackSteps": 64,
        "featureColumns": ["rd_value", "open", "high", "low", "close", "volume"],
        "generatedAt": "2026-10-17T12:01:00Z",
        "items": [{"symbol": "TEST_A", "state": "READY", "reason": "", "pointsCount": 64,
                   "windowStartTimestamp": timestamps[0], "windowEndTimestamp": timestamps[-1],
                   "timestamps": timestamps, "features": [[i / 100, 1.0, 1.01, .99, 1.0, 100] for i in range(64)]}]
    }
    (DEST / "ready-request.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    (DEST / "README.md").write_text(
        "# Искусственные примеры контрактов\n\n"
        "TEST_A и TEST_B не являются рыночными инструментами. Метки и прогнозы заданы вручную для проверки оценщика.\n"
        "rules.csv намеренно повторяет эталон и проверяет арифметику идеального результата; это не реализация baseline.\n"
        "model.csv содержит ошибочный статус и отсутствующий ответ. Ни один файл не является обученной моделью.\n"
        "Для запроса используется фиксированное время воспроизведения 2026-10-17T12:01:00Z.\n",
        encoding="utf-8")


if __name__ == "__main__":
    main()
