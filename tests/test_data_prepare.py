import csv
import hashlib
import io
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from marketscreener.data.prepare import load_symbol, write_segment


class DataPrepareTests(unittest.TestCase):
    def labels_for(self, prices, has_next_segment=False):
        labels_stream = io.StringIO()
        history_stream = io.StringIO()
        rows = []
        for i, price in enumerate(prices):
            rows.append((i * 60000, price, True, 0, price, price, price,
                         price, 1))
        audit = {"exclusion_reasons": Counter(), "classes": Counter()}
        write_segment(csv.writer(labels_stream), csv.writer(history_stream),
                      "TEST", rows, "TEST:0001", 64, 10, 0.0005, 0.7,
                      audit, has_next_segment)
        labels_stream.seek(0)
        return list(csv.reader(labels_stream))

    def test_growth_fall_flat_and_short_spike(self):
        for future, expected in [([100 + i for i in range(1, 11)], "1"),
                                 ([100 - i for i in range(1, 11)], "-1"),
                                 ([100] * 10, "0"),
                                 ([100] * 9 + [110], "0")]:
            rows = self.labels_for([100] * 64 + future)
            self.assertEqual(rows[63][2], expected)
            self.assertEqual(rows[63][3], str(73 * 60000 + 60000))

    def test_gap_and_end_have_distinct_reasons(self):
        prices = [100] * 69
        gap = self.labels_for(prices, has_next_segment=True)
        end = self.labels_for(prices)
        self.assertEqual(gap[63][6], "future_gap")
        self.assertEqual(end[63][6], "insufficient_future")
        self.assertEqual(gap[63][2], "")
        self.assertEqual(gap[0][6], "insufficient_history")

    def test_invalid_candle_excludes_window(self):
        labels_stream = io.StringIO()
        history_stream = io.StringIO()
        rows = []
        for i in range(75):
            rows.append((i * 60000, 100, i != 30, 0, 100, 100,
                         100, 100, 1))
        audit = {"exclusion_reasons": Counter(), "classes": Counter()}
        write_segment(csv.writer(labels_stream), csv.writer(history_stream),
                      "TEST", rows, "TEST:0001", 64, 10, 0.0005, 0.7,
                      audit, False)
        labels_stream.seek(0)
        labels = list(csv.reader(labels_stream))
        self.assertEqual(labels[63][6], "invalid_window_data")
        self.assertEqual(labels[63][2], "")

    def test_day_boundary_stays_one_segment(self):
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary)
            paths = []
            checksums = {}
            start = 1790895600000  # 2026-10-01 23:00 UTC
            for day, indices in [("2026-10-01", range(60)),
                                 ("2026-10-02", range(60, 74))]:
                folder = package / "raw" / "marketscreener" / day
                folder.mkdir(parents=True)
                path = folder / "TEST.csv"
                with path.open("w", newline="") as stream:
                    writer = csv.writer(stream)
                    writer.writerow(("timestamp", "symbol", "rd_value", "open",
                                     "high", "low", "close", "volume", "signal_barrier"))
                    for i in indices:
                        price = 100 if i < 64 else 101
                        writer.writerow((start + i * 60000, "TEST", 0, price,
                                         price, price, price, 1, 0))
                paths.append(path)
                checksums[path.relative_to(package).as_posix()] = hashlib.sha256(
                    path.read_bytes()).hexdigest()
            audit = {"files": 0, "bytes": 0, "rows": 0, "invalid_values": 0,
                     "zero_volume": 0, "flat_ohlc": 0}
            history = load_symbol(paths, package, checksums, audit)
            self.assertEqual(len(history), 74)
            self.assertEqual(history[60][0] - history[59][0], 60000)
            self.assertEqual(history[73][1], 101)

    def test_signal_barrier_does_not_change_history(self):
        with tempfile.TemporaryDirectory() as temporary:
            package = Path(temporary)
            day = package / "raw" / "marketscreener" / "2026-10-01"
            day.mkdir(parents=True)
            path = day / "TEST.csv"
            header = ["timestamp", "symbol", "rd_value", "open", "high",
                      "low", "close", "volume", "signal_barrier"]
            first_timestamp = 1790812800000
            histories = []
            for barrier in ["1", "999999"]:
                with path.open("w", newline="") as stream:
                    writer = csv.writer(stream)
                    writer.writerow(header)
                    for i in range(74):
                        writer.writerow((first_timestamp + i * 60000, "TEST", 0,
                                         100, 100, 100, 100, 1, barrier))
                checksums = {path.relative_to(package).as_posix():
                             hashlib.sha256(path.read_bytes()).hexdigest()}
                audit = {"files": 0, "bytes": 0, "rows": 0,
                         "invalid_values": 0, "zero_volume": 0, "flat_ohlc": 0}
                histories.append(load_symbol([path], package, checksums, audit))
            self.assertEqual(histories[0], histories[1])


if __name__ == "__main__":
    unittest.main()
