"""External API boundary: artificial fixtures only, no credentials or network."""

import copy
from contextlib import redirect_stderr, redirect_stdout
from io import BytesIO, StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from integrations import market_api
from integrations.market_adapter import to_internal
from marketscreener.common import ValidationError, load_json, utc_ms
from marketscreener.release import source_hashes
from marketscreener.service import Service

ROOT = Path(__file__).resolve().parents[1]
NOW = utc_ms("2026-10-17T12:01:00Z")
BUNDLE = {"model_version": "fake-v0", "feature_schema_version": "direction-features-v1",
          "label_definition_version": "direction-labels-v1"}


def customer_request():
    source = load_json(ROOT / "fixtures/contracts/ready-request.json")
    item = source["items"][0]
    return {"contractVersion": "model-window-64x6-v1",
            **{k: source[k] for k in ("timeframe", "lookbackSteps", "featureColumns", "generatedAt")},
            "items": [{"symbol": item["symbol"], "state": "READY", "reason": None,
                       "pointsCollected": 64, "expectedPoints": 64,
                       "windowStartTimestamp": item["windowStartTimestamp"],
                       "windowEndTimestamp": item["windowEndTimestamp"], "features": item["features"]}]}


def fake_predict(bundle, request, *, now_ms=None):
    item = request["items"][0]
    return {"symbol": item["symbol"], "timeframe": "1m",
            "window_end_timestamp": item["windowEndTimestamp"],
            "as_of_timestamp": item["windowEndTimestamp"] + 60000,
            **bundle, "prediction": 1, "class_name": "BUY_HOLD",
            "probabilities": [0.2, 0.3, 0.5], "confidence": 0.5}


class AdapterTests(unittest.TestCase):
    def setUp(self):
        self.payload = customer_request()
        self.predict = Mock(side_effect=fake_predict)
        self.service = Service(BUNDLE, predict=self.predict, clock=lambda: NOW)

    def tearDown(self):
        self.service.close()

    def test_customer_window_matches_internal_fixture(self):
        request, refusals = to_internal(self.payload)
        self.assertEqual(refusals, {})
        self.assertEqual(request, load_json(ROOT / "fixtures/contracts/ready-request.json"))

    def test_customer_window_reaches_existing_service(self):
        results, refusals = market_api.process_windows(self.payload, self.service)
        self.assertEqual(refusals, [])
        self.assertEqual(results[0]["status"], "OK")
        self.assertEqual(results[0]["class_name"], "BUY_HOLD")
        self.predict.assert_called_once()

    def test_duplicate_batch_fails_before_any_prediction(self):
        self.payload["items"].append(copy.deepcopy(self.payload["items"][0]))
        with self.assertRaisesRegex(ValidationError, "Duplicate"):
            market_api.process_windows(self.payload, self.service)
        self.predict.assert_not_called()

    def test_reordered_columns_fail_before_any_prediction(self):
        self.payload["featureColumns"].reverse()
        with self.assertRaisesRegex(ValidationError, "featureColumns"):
            market_api.process_windows(self.payload, self.service)
        self.predict.assert_not_called()

    def test_invalid_item_does_not_block_valid_item(self):
        bad = copy.deepcopy(self.payload["items"][0])
        bad["symbol"] = "BAD_FIXTURE"
        bad["windowEndTimestamp"] += 60000
        self.payload["items"].append(bad)
        results, refusals = market_api.process_windows(self.payload, self.service)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["status"], "OK")
        self.assertEqual(refusals[0]["status"], "INVALID")
        self.predict.assert_called_once()

    def test_warmup_and_source_stale_are_diagnostics_without_prediction(self):
        for reason, status in (("not_enough_points", "WARMUP"), ("stale_data", "STALE")):
            with self.subTest(reason=reason):
                payload = copy.deepcopy(self.payload)
                payload["items"][0].update(state="WARMUP", reason=reason)
                results, refusals = market_api.process_windows(payload, self.service)
                self.assertEqual(results, [])
                self.assertEqual((refusals[0]["status"], refusals[0]["reason"]), (status, reason))
        self.predict.assert_not_called()

    def test_stale_window_is_not_replayed(self):
        self.service.clock = lambda: NOW + 121000
        results, refusals = market_api.process_windows(self.payload, self.service)
        self.assertEqual(refusals, [])
        self.assertEqual(results[0]["status"], "STALE")
        self.assertIsNone(results[0]["prediction"])
        self.predict.assert_not_called()

    def test_unclosed_window_is_refused(self):
        self.payload["generatedAt"] = "2026-10-17T12:00:30Z"
        self.service.clock = lambda: NOW - 30000
        results, _ = market_api.process_windows(self.payload, self.service)
        self.assertEqual(results[0]["status"], "INVALID")
        self.predict.assert_not_called()

    def test_invalid_ohlcv_is_refused(self):
        self.payload["items"][0]["features"][0][2] = -1
        results, _ = market_api.process_windows(self.payload, self.service)
        self.assertEqual(results[0]["status"], "INVALID")
        self.predict.assert_not_called()

    def test_point_counts_are_integers_and_provenance_is_optional(self):
        for count in (True, 64.0, "64"):
            with self.subTest(count=count):
                payload = copy.deepcopy(self.payload)
                payload["items"][0]["pointsCollected"] = count
                _, refusals = to_internal(payload)
                self.assertEqual(refusals[0][0], "INVALID")
        self.payload["items"][0]["rdProvenance"] = [{"observationMode": "observed"}] * 64
        results, refusals = market_api.process_windows(self.payload, self.service)
        self.assertEqual((results[0]["status"], refusals), ("OK", []))

    def test_unsupported_contract_and_non_object_payload(self):
        for payload in ([], {"contractVersion": "unknown"}):
            with self.subTest(payload=payload):
                with self.assertRaises(ValidationError):
                    to_internal(payload)


class FetchTests(unittest.TestCase):
    def test_credentials_are_scoped_and_only_head_get_are_used(self):
        payload = customer_request()
        opener = Mock()
        head, get = Mock(), Mock()
        head.status = get.status = 200
        get.read.return_value = json.dumps(payload).encode()
        for response in (head, get):
            response.__enter__ = Mock(return_value=response)
            response.__exit__ = Mock(return_value=False)
        opener.open.side_effect = [head, get]
        with patch.object(market_api, "build_opener", return_value=opener) as build:
            result, metadata = market_api.fetch_windows("test-login", "test-password")
        self.assertEqual(result, payload)
        self.assertEqual(metadata["http_statuses"], {"HEAD": 200, "GET": 200})
        requests = [call.args[0] for call in opener.open.call_args_list]
        self.assertEqual([r.get_method() for r in requests], ["HEAD", "GET"])
        self.assertTrue(all(r.full_url == market_api.API_URL and r.data is None for r in requests))
        auth = build.call_args.args[0]
        self.assertEqual(auth.passwd.find_user_password(market_api.AUTH_REALM, market_api.API_URL),
                         ("test-login", "test-password"))
        self.assertEqual(auth.passwd.find_user_password(market_api.AUTH_REALM, "https://other.invalid/"),
                         (None, None))

    def test_redirects_are_not_followed(self):
        with self.assertRaisesRegex(ValidationError, "redirect"):
            market_api.NoRedirects().redirect_request(None, None, 302, "", {}, "https://other.invalid/")

    def test_missing_credentials_make_no_request(self):
        with patch.object(market_api, "build_opener") as build:
            with self.assertRaises(ValidationError):
                market_api.fetch_windows("", "test-password")
        build.assert_not_called()

    def test_auth_failure_does_not_print_password(self):
        service = Mock()
        service.readiness.return_value = {"ready": True}
        stderr = StringIO()
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(market_api.Service, "from_config", return_value=service), \
                patch.dict("os.environ", MARKETSCREENER_API_USERNAME="test-login",
                           MARKETSCREENER_API_PASSWORD="test-password"), \
                patch.object(market_api, "fetch_windows",
                             side_effect=HTTPError(market_api.API_URL, 401, "Unauthorized", {}, BytesIO())), \
                redirect_stderr(stderr):
            code = market_api.main(["--output-dir", tmp])
        self.assertEqual(code, 1)
        self.assertIn("HTTP 401", stderr.getvalue())
        self.assertNotIn("test-password", stderr.getvalue())
        service.close.assert_called_once()


class CompatibilityTests(unittest.TestCase):
    def test_main_closes_service_and_saves_aggregate_summary(self):
        payload = customer_request()
        service = Service(BUNDLE, predict=fake_predict, clock=lambda: NOW)
        service.receiver = None
        metadata = {"http_statuses": {"HEAD": 200, "GET": 200}, "received_at_utc": "fixture"}
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(market_api.Service, "from_config", return_value=service), \
                patch.dict("os.environ", MARKETSCREENER_API_USERNAME="test-login",
                           MARKETSCREENER_API_PASSWORD="test-password"), \
                patch.object(market_api, "fetch_windows", return_value=(payload, metadata)), \
                redirect_stdout(StringIO()):
            self.assertEqual(market_api.main(["--output-dir", tmp]), 0)
            summary = load_json(Path(tmp) / "summary.json")
            self.assertTrue(summary["passed"])
            self.assertEqual(summary["prediction_statuses"], {"OK": 1})
            saved = (Path(tmp) / "summary.json").read_text()
            self.assertNotIn("test-password", saved)
            self.assertNotIn("features", summary)
            self.assertFalse(summary["predictions_sent_to_customer_api"])

    def test_integration_preserves_frozen_source_set(self):
        release = load_json(ROOT / "manifests/releases/direction-v1.json")
        self.assertEqual(source_hashes(ROOT), release["source_hashes"])
