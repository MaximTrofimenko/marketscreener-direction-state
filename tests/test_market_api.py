"""Customer envelope model-window-64x6-v1. The stand-in model needs no ML packages."""

import copy
import unittest

from test_service import FAKE_BUNDLE, NOW, ROOT, check_result_shape, fake_predict

from marketscreener.common import ValidationError, load_json
from marketscreener.market_api import is_market_payload, to_internal
from marketscreener.service import Service


class MarketApiTests(unittest.TestCase):
    def setUp(self):
        self.request = load_json(ROOT / "fixtures/contracts/market-request.json")
        self.service = Service(FAKE_BUNDLE, predict=fake_predict, clock=lambda: NOW)

    def process(self, request=None, now_ms=None):
        results = self.service.process(request or self.request, now_ms=now_ms)
        for result in results:
            check_result_shape(self, result)
        return results

    def test_ready_item_equals_internal_request(self):
        internal = load_json(ROOT / "fixtures/contracts/ready-request.json")
        self.assertTrue(is_market_payload(self.request))
        self.assertFalse(is_market_payload(internal))
        converted, refusals = to_internal(self.request)
        self.assertEqual({**converted, "items": converted["items"][:1]}, internal)
        self.assertEqual(refusals, {1: ("WARMUP", "gap_detected")})

    def test_mixed_batch(self):
        ready, warmup = self.process()
        self.assertEqual(ready["status"], "OK")
        self.assertEqual((warmup["status"], warmup["reason"]), ("WARMUP", "gap_detected"))
        self.assertEqual(warmup["window_end_timestamp"], self.request["items"][1]["windowEndTimestamp"])

    def test_every_warmup_reason_is_a_refusal(self):
        for reason, status in (("missing_joined_rows", "WARMUP"), ("gap_detected", "WARMUP"),
                               ("not_enough_points", "WARMUP"), ("stale_data", "STALE"), ("other", "INVALID")):
            with self.subTest(reason=reason):
                self.request["items"][1].update(reason=reason, windowStartTimestamp=None, windowEndTimestamp=None)
                self.assertEqual(self.process()[1]["status"], status)

    def test_bad_item_does_not_stop_the_batch(self):
        def gap(i): i["windowEndTimestamp"] += 60000
        def text_bounds(i): i["windowStartTimestamp"] = str(i["windowStartTimestamp"])
        def off_grid(i): i["windowStartTimestamp"] += 1; i["windowEndTimestamp"] += 1
        def short(i): del i["features"][0]
        def bad_count(i): i["pointsCollected"] = 63
        def ready_with_reason(i): i["reason"] = "gap_detected"
        def no_features(i): del i["features"]
        def bad_value(i): i["features"][3][1] = None
        def no_symbol(i): del i["symbol"]
        for mutate in (gap, text_bounds, off_grid, short, bad_count, ready_with_reason, no_features, bad_value, no_symbol):
            with self.subTest(mutate.__name__):
                request = copy.deepcopy(self.request)
                good = copy.deepcopy(request["items"][0])
                mutate(request["items"][0])
                request["items"].append(dict(good, symbol="TEST_C"))
                self.assertEqual([r["status"] for r in self.process(request)], ["INVALID", "WARMUP", "OK"])

    def test_extra_fields_are_allowed(self):
        self.request["requestId"] = "x"
        self.request["items"][0]["exchange"] = "x"
        self.assertEqual(self.process()[0]["status"], "OK")

    def test_old_window_is_stale(self):
        self.assertEqual(self.process(now_ms=NOW + 121_000)[0]["status"], "STALE")

    def test_wrong_envelope_is_rejected(self):
        for field, value in (("contractVersion", "v2"), ("timeframe", "5m"), ("lookbackSteps", 32),
                             ("featureColumns", []), ("generatedAt", None), ("items", []), ("items", None)):
            with self.subTest(field=field, value=value):
                with self.assertRaises(ValidationError):
                    self.service.process({**self.request, field: value})
        del self.request["generatedAt"]
        with self.assertRaises(ValidationError):
            self.service.process(self.request)


if __name__ == "__main__":
    unittest.main()
