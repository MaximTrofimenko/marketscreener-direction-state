import csv
import tempfile
import unittest
from pathlib import Path

from marketscreener.common import ValidationError
from marketscreener.records import LABEL_COLUMNS, PREDICTION_COLUMNS, read_labels, read_predictions


class RecordTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "rows.csv"
        self.ts = 1_790_812_800_000

    def write(self, header, rows):
        with self.path.open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(header)
            writer.writerows(rows)

    def label(self, **changes):
        data = dict(zip(LABEL_COLUMNS, ["A", self.ts, 1, self.ts + 660000, "s1", "true", ""]))
        data.update(changes)
        return [data[k] for k in LABEL_COLUMNS]

    def prediction(self, **changes):
        data = dict(zip(PREDICTION_COLUMNS, ["A", self.ts, "v1", "f1", "OK", 1, .1, .2, .7, ""]))
        data.update(changes)
        return [data[k] for k in PREDICTION_COLUMNS]

    def test_valid_typed_label(self):
        self.write(LABEL_COLUMNS, [self.label()])
        row = next(read_labels(self.path))
        self.assertEqual(row.label, 1)
        self.assertTrue(row.eligible)

    def test_duplicate_and_out_of_order_fail(self):
        for rows in [[self.label(), self.label()], [self.label(timestamp=self.ts+60000), self.label()]]:
            self.write(LABEL_COLUMNS, rows)
            with self.assertRaises(ValidationError): list(read_labels(self.path))

    def test_ineligible_requires_reason(self):
        self.write(LABEL_COLUMNS, [self.label(eligible="false", label="", label_available_timestamp="")])
        with self.assertRaises(ValidationError): list(read_labels(self.path))

    def test_unknown_future_is_not_neutral(self):
        self.write(LABEL_COLUMNS, [self.label(eligible="false", label="", label_available_timestamp="", exclusion_reason="future_incomplete")])
        self.assertIsNone(next(read_labels(self.path)).label)

    def test_noncanonical_class_and_off_grid_fail(self):
        for changes in [{"label":"1.0"}, {"timestamp":self.ts+1}, {"label":2}]:
            self.write(LABEL_COLUMNS, [self.label(**changes)])
            with self.assertRaises(ValidationError): list(read_labels(self.path))

    def test_nan_negative_and_bad_sum_probabilities_fail(self):
        for changes in [{"p_buy_hold":"nan"}, {"p_sell_hold":-.1}, {"p_buy_hold":.9}]:
            self.write(PREDICTION_COLUMNS, [self.prediction(**changes)])
            with self.assertRaises(ValidationError): list(read_predictions(self.path))

    def test_non_ok_cannot_emit_a_class(self):
        self.write(PREDICTION_COLUMNS, [self.prediction(status="ERROR", reason="failure")])
        with self.assertRaises(ValidationError): list(read_predictions(self.path))

    def test_mixed_versions_fail(self):
        self.write(PREDICTION_COLUMNS, [self.prediction(), self.prediction(timestamp=self.ts+60000, model_version="v2")])
        with self.assertRaises(ValidationError): list(read_predictions(self.path))

    def test_extra_csv_column_fails(self):
        self.write(LABEL_COLUMNS, [self.label()+["unexpected"]])
        with self.assertRaises(ValidationError): list(read_labels(self.path))
