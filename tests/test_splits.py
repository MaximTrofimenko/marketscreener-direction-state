import unittest
from dataclasses import replace
from pathlib import Path

from marketscreener.common import ValidationError, load_json, utc_ms
from marketscreener.records import LabelRecord
from marketscreener.splits import SplitPlan

ROOT = Path(__file__).resolve().parents[1]


class SplitTests(unittest.TestCase):
    def setUp(self):
        self.plan = SplitPlan.load(ROOT / "configs/split.json")

    def sample(self, as_of, available=None):
        ts = utc_ms(as_of)
        return LabelRecord("A", ts-60000, 1, utc_ms(available) if available else ts+600000, "s", True, "")

    def test_training_future_is_purged_at_exclusive_end(self):
        row = self.sample("2026-10-15T23:55:00Z", "2026-10-16T00:00:00Z")
        self.assertEqual(self.plan.reason(row,"train"),"purged_label_crosses_split_end")

    def test_train_last_minute_before_boundary_is_not_future_safe(self):
        row = self.sample("2026-10-15T23:59:00Z")
        self.assertIsNotNone(self.plan.reason(row,"train"))

    def test_embargo_and_first_allowed_minute(self):
        self.assertEqual(self.plan.reason(self.sample("2026-10-17T00:09:00Z"),"validation"),"embargo")
        self.assertIsNone(self.plan.reason(self.sample("2026-10-17T00:10:00Z"),"validation"))

    def test_forecast_time_not_open_time_controls_boundary(self):
        row = self.sample("2026-10-22T00:00:00Z")
        self.assertEqual(self.plan.reason(row,"validation"),"outside_split")
        self.assertEqual(self.plan.reason(row,"test"),"embargo")

    def test_ineligible_is_preserved(self):
        row = replace(self.sample("2026-10-17T12:00:00Z"),eligible=False,label=None,label_available_timestamp=None,exclusion_reason="gap")
        self.assertEqual(self.plan.reason(row,"validation"),"gap")

    def test_overlap_and_missing_timezone_fail(self):
        for edit in [lambda c:c["validation"].update(start="2026-10-15T00:00:00Z"), lambda c:c["train"].update(start="2026-10-01T00:00:00")]:
            config=load_json(ROOT/"configs/split.json")
            edit(config)
            with self.assertRaises(ValidationError): SplitPlan.from_dict(config)
