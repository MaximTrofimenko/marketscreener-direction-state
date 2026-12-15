import csv
import tempfile
import unittest
from pathlib import Path

from test_service import FAKE_BUNDLE, NOW, ROOT, fake_predict

from marketscreener.common import ValidationError, load_json
from marketscreener.records import PREDICTION_COLUMNS, read_predictions
from marketscreener.service import Service
from marketscreener.smoothing import Smoother, argmax_class, smooth_file

A, B = [0.6, 0.3, 0.1], [0.2, 0.2, 0.6]


class SmoothingTests(unittest.TestCase):
    def test_hand_calculation_and_repeat(self):
        smoother = Smoother(0.5)
        self.assertEqual(smoother.apply("X", 60000, A), A)
        expected = [0.4, 0.25, 0.35]
        for _ in range(2):  # the same window again gives the same answer
            for actual, value in zip(smoother.apply("X", 120000, B), expected, strict=True):
                self.assertAlmostEqual(actual, value)
        self.assertEqual(argmax_class(expected), -1)

    def test_gap_and_other_symbol_restart(self):
        smoother = Smoother(0.5)
        smoother.apply("X", 60000, A)
        self.assertEqual(smoother.apply("X", 180000, B), B)
        self.assertEqual(smoother.apply("Y", 120000, B), B)

    def test_invalid_alpha(self):
        for alpha in (0, -1, 1.1, True, "0.5", float("nan")):
            with self.subTest(alpha=alpha), self.assertRaises(ValidationError):
                Smoother(alpha)

    def test_file_matches_online_path(self):
        rows = [("X", 60000, A), ("X", 120000, B), ("X", 240000, B), ("Y", 300000, A)]
        with tempfile.TemporaryDirectory() as tmp:
            source, output = Path(tmp) / "a.csv", Path(tmp) / "b.csv"
            with source.open("w", newline="", encoding="utf-8") as stream:
                writer = csv.writer(stream)
                writer.writerow(PREDICTION_COLUMNS)
                for symbol, ts, p in rows:
                    writer.writerow((symbol, ts, "m1", "f1", "OK", argmax_class(p), *p, ""))
            self.assertEqual(smooth_file(source, output, 0.5), 4)
            online = Smoother(0.5)
            for (symbol, ts, p), record in zip(rows, read_predictions(output), strict=True):
                self.assertEqual(list(record.probabilities), online.apply(symbol, ts, p))
                self.assertEqual(record.model_version, "m1+ema0.5")
            with self.assertRaises(ValidationError):
                smooth_file(source, source, 0.5)

    def test_service_reports_its_own_version(self):
        service = Service(FAKE_BUNDLE, predict=fake_predict, clock=lambda: NOW, smoothing_alpha=0.5)
        [result] = service.process(load_json(ROOT / "fixtures/contracts/ready-request.json"))
        self.assertEqual((result["status"], result["model_version"]), ("OK", "fake-v0+ema0.5"))
        self.assertEqual(service.readiness()["model_version"], "fake-v0+ema0.5")


if __name__ == "__main__":
    unittest.main()
