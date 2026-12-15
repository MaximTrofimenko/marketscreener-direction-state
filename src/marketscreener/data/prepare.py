"""Аудит исходных свечей и самостоятельная разметка направления."""

import argparse
import csv
import hashlib
import json
import math
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from marketscreener.records import LABEL_COLUMNS


ROOT = Path(__file__).resolve().parents[3]
MINUTE = 60000
SOURCE_COLUMNS = ("timestamp", "symbol", "rd_value", "open", "high", "low",
                  "close", "volume", "signal_barrier")


def read_checksums(path):
    checksums = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        digest, relative = line.split("  ", 1)
        checksums[relative] = digest
    return checksums


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_symbol(paths, package, checksums, audit):
    rows = []
    for path in paths:
        relative = path.relative_to(package).as_posix()
        if checksums.get(relative) != file_hash(path):
            raise ValueError(f"Не совпадает SHA-256: {relative}")
        audit["files"] += 1
        audit["bytes"] += path.stat().st_size
        previous = None
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if tuple(reader.fieldnames or ()) != SOURCE_COLUMNS:
                raise ValueError(f"Неверные колонки: {relative}")
            for line_number, row in enumerate(reader, 2):
                if None in row or any(value is None for value in row.values()):
                    raise ValueError(f"Неполная строка: {relative}:{line_number}")
                try:
                    timestamp = int(row["timestamp"])
                except ValueError as exc:
                    raise ValueError(f"Неверное время: {relative}:{line_number}") from exc
                if timestamp < 0 or timestamp % MINUTE:
                    raise ValueError(f"Время вне минутной сетки: {relative}:{line_number}")
                date = datetime.fromtimestamp(timestamp / 1000, timezone.utc).date().isoformat()
                if date != path.parent.name or row["symbol"] != path.stem:
                    raise ValueError(f"Инструмент или дата не совпадают с файлом: {relative}:{line_number}")
                if previous is not None and timestamp <= previous:
                    raise ValueError(f"Дубли или неверный порядок: {relative}:{line_number}")
                previous = timestamp
                values = []
                valid = True
                for column in ("rd_value", "open", "high", "low", "close", "volume"):
                    try:
                        value = float(row[column])
                        if not math.isfinite(value):
                            valid = False
                    except ValueError:
                        value = float("nan")
                        valid = False
                    values.append(value)
                rd, opening, high, low, close, volume = values
                if not (opening > 0 and low > 0 and close > 0 and high > 0
                        and high >= max(opening, close, low)
                        and low <= min(opening, close, high) and volume >= 0):
                    valid = False
                audit["rows"] += 1
                if not valid:
                    audit["invalid_values"] += 1
                if volume == 0:
                    audit["zero_volume"] += 1
                if opening == high == low == close:
                    audit["flat_ohlc"] += 1
                # signal_barrier не читаем: он не влияет на данные и метки.
                rows.append((timestamp, close, valid, *values))
    rows.sort()
    for index in range(1, len(rows)):
        if rows[index][0] == rows[index - 1][0]:
            raise ValueError(f"Дубль между файлами: {paths[0].stem}, {rows[index][0]}")
    return rows


def write_segment(writer, history_writer, symbol, segment, segment_id, lookback,
                  horizon, deadband, persistence, audit, has_next_segment):
    length = len(segment)
    for index, item in enumerate(segment):
        timestamp, close, valid = item[:3]
        history_writer.writerow((symbol, timestamp, *item[3:], segment_id))
        label = ""
        available = ""
        reason = ""
        if index < lookback - 1:
            reason = "insufficient_history"
        elif index + horizon >= length:
            reason = "future_gap" if has_next_segment else "insufficient_future"
        elif not all(item[2] for item in segment[index - lookback + 1:index + 1]):
            reason = "invalid_window_data"
        elif not all(item[2] for item in segment[index + 1:index + horizon + 1]):
            reason = "invalid_future_data"
        else:
            future = [item[1] for item in segment[index + 1:index + horizon + 1]]
            change = future[-1] / close - 1
            above = sum(value > close for value in future) / horizon
            below = sum(value < close for value in future) / horizon
            if change > deadband and above >= persistence:
                label = 1
            elif change < -deadband and below >= persistence:
                label = -1
            else:
                label = 0
            available = segment[index + horizon][0] + MINUTE
        eligible = not reason
        audit["exclusion_reasons"][reason or "eligible"] += 1
        if eligible:
            audit["classes"][str(label)] += 1
        writer.writerow((symbol, timestamp, label, available, segment_id,
                         str(eligible).lower(), reason))


def label_definition(horizon, deadband, persistence):
    return {"status": "frozen", "version": "direction-labels-v1",
            "method": "fixed_horizon_return_and_persistence",
            "horizon_bars": horizon,
            "deadband": {"method": "absolute_return", "parameters": {"fraction": deadband}},
            "persistence": {"method": "fraction_of_future_closes_on_same_side",
                            "fraction": persistence},
            "formula": "r = close[t+H]/close[t] - 1; BUY if r > d and >= p of next H closes > close[t]; SELL if r < -d and >= p of next H closes < close[t]; otherwise NEUTRAL",
            "timestamp_semantics": "bar_open_utc_ms",
            "label_available_timestamp": "timestamp of last future candle + 60000",
            "future_data_allowed_for_labels_only": True,
            "parameter_selection_splits": ["train", "validation"],
            "exclude_incomplete_future": True, "exclude_gaps": True,
            "owner": "participant_2"}


def check_frozen(path, definition):
    """Other label parameters need a new version, they must not overwrite frozen v1."""
    if path.exists():
        current = json.loads(path.read_text(encoding="utf-8"))
        if (current.get("status") == "frozen" and current.get("version") == definition["version"]
                and current != definition):
            raise ValueError(f"Параметры отличаются от замороженной разметки {definition['version']}. "
                             "Нужна новая версия, файлы не изменены")


def prepare(config_path):
    config = json.loads(config_path.read_text(encoding="utf-8"))
    raw = (ROOT / config["raw_directory"]).resolve()
    checksums_path = (ROOT / config["raw_checksums"]).resolve()
    package = raw.parents[1]
    output = ROOT / config["labels_output"]
    history_output = ROOT / config["history_output"]
    lookback = int(config["lookback_steps"])
    horizon = int(config["horizon_bars"])
    deadband = float(config["deadband_return"])
    persistence = float(config["persistence_fraction"])
    if lookback != 64 or horizon < 1 or deadband < 0 or not 0.5 < persistence <= 1:
        raise ValueError("Неверные параметры разметки")
    definition = label_definition(horizon, deadband, persistence)
    definition_path = ROOT / config["label_definition"]
    check_frozen(definition_path, definition)
    checksums = read_checksums(checksums_path)
    paths = sorted(raw.glob("*/*.csv"))
    actual = {path.relative_to(package).as_posix() for path in paths}
    if actual != set(checksums):
        raise ValueError("Список CSV не совпадает со списком SHA-256")
    by_symbol = {}
    for path in paths:
        by_symbol.setdefault(path.stem, []).append(path)
    audit = {"files": 0, "bytes": 0, "rows": 0, "symbols": len(by_symbol),
             "invalid_values": 0, "zero_volume": 0, "flat_ohlc": 0,
             "gaps": 0, "missing_minutes": 0, "gap_examples": [],
             "exclusion_reasons": Counter(), "classes": Counter()}
    output.parent.mkdir(parents=True, exist_ok=True)
    history_output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".csv.tmp")
    history_temporary = history_output.with_suffix(".csv.tmp")
    with temporary.open("w", encoding="utf-8", newline="") as stream, \
            history_temporary.open("w", encoding="utf-8", newline="") as history_stream:
        writer = csv.writer(stream)
        history_writer = csv.writer(history_stream)
        writer.writerow(LABEL_COLUMNS)
        history_writer.writerow(("symbol", "timestamp", "rd_value", "open", "high",
                                 "low", "close", "volume", "segment_id"))
        for symbol in sorted(by_symbol):
            rows = load_symbol(by_symbol[symbol], package, checksums, audit)
            segment_start = 0
            segment_number = 0
            for index in range(1, len(rows) + 1):
                if index < len(rows) and rows[index][0] - rows[index - 1][0] == MINUTE:
                    continue
                segment_number += 1
                segment = rows[segment_start:index]
                write_segment(writer, history_writer, symbol, segment,
                              f"{symbol}:{segment_number:04d}", lookback, horizon,
                              deadband, persistence, audit, index < len(rows))
                if index < len(rows):
                    audit["gaps"] += 1
                    delta = rows[index][0] - rows[index - 1][0]
                    audit["missing_minutes"] += max(0, delta // MINUTE - 1)
                    if len(audit["gap_examples"]) < 5:
                        audit["gap_examples"].append({"symbol": symbol,
                            "before": rows[index - 1][0], "after": rows[index][0]})
                segment_start = index
    temporary.replace(output)
    history_temporary.replace(history_output)
    definition_path.write_text(json.dumps(definition, ensure_ascii=False, indent=2) + "\n",
                               encoding="utf-8")
    audit["hash_checks"] = {"all_match": True, "files_verified": audit["files"]}
    audit["exclusion_reasons"] = dict(audit["exclusion_reasons"])
    audit["classes"] = dict(audit["classes"])
    report_path = ROOT / "reports/data-audit.json"
    report_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
                           encoding="utf-8")
    print(json.dumps({"labels": str(output), "rows": audit["rows"],
                      "history": str(history_output),
                      "eligible": audit["exclusion_reasons"].get("eligible", 0),
                      "report": str(report_path)}, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", default="configs/data.json")
    args = parser.parse_args()
    config_path = Path(args.config)
    if not config_path.is_absolute():
        config_path = ROOT / config_path
    prepare(config_path)


if __name__ == "__main__":
    main()
