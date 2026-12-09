import copy
import unittest
from pathlib import Path

from marketscreener.common import ValidationError, load_json, utc_ms
from marketscreener.contracts import validate_request

ROOT=Path(__file__).resolve().parents[1]


class ContractTests(unittest.TestCase):
    def setUp(self):
        self.payload=load_json(ROOT/"fixtures/contracts/ready-request.json")
        self.now=utc_ms("2026-10-17T12:01:00Z")

    def test_closed_observed_window_is_ready(self):
        self.assertTrue(validate_request(self.payload,now_ms=self.now)[0]["inference_allowed"])

    def test_old_window_becomes_stale_without_inference(self):
        self.assertEqual(validate_request(self.payload,now_ms=self.now+180000)[0]["status"],"STALE")

    def test_future_candle_and_time_gap_fail(self):
        self.payload["generatedAt"]="2026-10-17T12:00:00Z"
        with self.assertRaises(ValidationError): validate_request(self.payload,now_ms=self.now)
        self.setUp()
        self.payload["items"][0]["timestamps"][20]+=60000
        with self.assertRaises(ValidationError): validate_request(self.payload,now_ms=self.now)

    def test_column_swap_and_nonfinite_number_fail(self):
        self.payload["featureColumns"][0:2]=["open","rd_value"]
        with self.assertRaises(ValidationError): validate_request(self.payload,now_ms=self.now)
        self.setUp()
        self.payload["items"][0]["features"][0][0]=float("nan")
        with self.assertRaises(ValidationError): validate_request(self.payload,now_ms=self.now)

    def test_duplicate_items_fail(self):
        self.payload["items"].append(copy.deepcopy(self.payload["items"][0]))
        with self.assertRaises(ValidationError): validate_request(self.payload,now_ms=self.now)

    def test_empty_warmup_is_not_neutral(self):
        item=self.payload["items"][0]
        item.update(state="WARMUP",reason="no_history",pointsCount=0,timestamps=[],features=[],windowStartTimestamp=None,windowEndTimestamp=None)
        self.assertFalse(validate_request(self.payload,now_ms=self.now)[0]["inference_allowed"])

    def test_bool_number_is_rejected(self):
        self.payload["items"][0]["features"][0][0]=True
        with self.assertRaises(ValidationError): validate_request(self.payload,now_ms=self.now)
