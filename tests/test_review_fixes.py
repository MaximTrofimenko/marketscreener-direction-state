"""Regression tests for the code review of 2026-12-15."""

import copy
import http.client
import json
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
from pathlib import Path

from test_service import FAKE_BUNDLE, NOW, ROOT, check_result_shape, fake_predict

from marketscreener.cli import skipped_tests
from marketscreener.common import load_json
from marketscreener.data.prepare import check_frozen, label_definition
from marketscreener.features import FEATURE_NAMES, FEATURE_SCHEMA_VERSION
from marketscreener.input_profile import InputProfile
from marketscreener.metrics import Metrics
from marketscreener.receiver import LocalReceiver, Outbox
from marketscreener.records import LabelRecord, PredictionRecord
from marketscreener.service import DeliveryFailure, PredictionServer, Service, apply_environment, make_handler


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.request = load_json(ROOT / "fixtures/contracts/ready-request.json")

    def service(self, **kwargs):
        options = {"predict": fake_predict, "clock": lambda: NOW, "delivery_backoff_seconds": 0,
                   "receiver": LocalReceiver(self.tmp / "r.sqlite", timeout_seconds=0.05), **kwargs}
        service = Service(FAKE_BUNDLE, **options)
        self.addCleanup(service.close)
        return service

    def batch(self, count):
        item = self.request["items"][0]
        return dict(self.request, items=[dict(copy.deepcopy(item), symbol=f"S{i}") for i in range(count)])

    def lock_database(self):
        other = sqlite3.connect(self.tmp / "r.sqlite", isolation_level=None)
        self.addCleanup(other.close)
        other.execute("BEGIN EXCLUSIVE")
        return other


class DeliveryTests(Base):
    def test_corrected_window_replaces_the_stored_forecast(self):
        answers = iter(([0.2, 0.3, 0.5], [0.2, 0.3, 0.5], [0.7, 0.2, 0.1]))
        def predict(bundle, request, *, now_ms=None):
            p = next(answers)
            code = p.index(max(p)) - 1
            return {**fake_predict(bundle, request), "probabilities": p, "confidence": max(p), "prediction": code,
                    "class_name": ("SELL_HOLD", "NEUTRAL", "BUY_HOLD")[code + 1]}
        service = self.service(predict=predict)
        for _ in range(3):
            [last] = service.process(self.request)
        self.assertEqual(service.receiver.results(), [last])
        revision = sqlite3.connect(self.tmp / "r.sqlite")
        self.addCleanup(revision.close)
        self.assertEqual(revision.execute("SELECT revision FROM results").fetchall(), [(2,)])

    def test_old_database_gets_the_revision_column(self):
        path = self.tmp / "old.sqlite"
        db = sqlite3.connect(path)
        db.execute("CREATE TABLE results (symbol TEXT NOT NULL, timeframe TEXT NOT NULL, window_end_timestamp INTEGER"
                   " NOT NULL, model_version TEXT NOT NULL, payload TEXT NOT NULL, received_at TEXT NOT NULL,"
                   " PRIMARY KEY (symbol, timeframe, window_end_timestamp, model_version))")
        db.close()
        service = self.service(receiver=LocalReceiver(path))
        service.process(self.request)
        self.assertEqual(service.receiver.count(), 1)

    def test_blocked_receiver_has_a_deadline_and_the_outbox_recovers(self):
        outbox = Outbox(self.tmp / "o.sqlite")
        service = self.service(outbox=outbox, delivery_deadline_seconds=0.2)
        lock = self.lock_database()
        started = time.monotonic()
        with self.assertRaises(DeliveryFailure) as caught:
            service.process(self.batch(50))
        self.assertLess(time.monotonic() - started, 5)  # without the deadline: 50 * 3 * 0.05 s plus overhead
        self.assertTrue(all("queued for redelivery" in r["reason"] for r in caught.exception.results))
        for result in caught.exception.results:
            check_result_shape(self, result)
        ready = service.readiness()
        self.assertFalse(ready["ready"])
        self.assertIn("receiver is unavailable", ready["reason"])
        self.assertEqual(ready["undelivered"], 50)
        self.assertEqual(service.flush_outbox(), 0)
        lock.execute("ROLLBACK")
        self.assertEqual(service.flush_outbox(), 50)
        self.assertEqual((outbox.count(), service.receiver.count()), (0, 50))
        self.assertTrue(service.readiness()["ready"])

    def test_direct_delivery_removes_the_queued_result(self):
        outbox = Outbox(self.tmp / "o.sqlite")
        service = self.service(outbox=outbox, delivery_deadline_seconds=0)
        lock = self.lock_database()
        with self.assertRaises(DeliveryFailure):
            service.process(self.request)
        self.assertEqual(outbox.count(), 1)
        lock.execute("ROLLBACK")
        service.process(self.request)
        self.assertEqual((outbox.count(), service.receiver.count()), (0, 1))

    def test_rejected_result_does_not_block_the_outbox(self):
        outbox = Outbox(self.tmp / "o.sqlite")
        self.addCleanup(outbox.close)
        [result] = self.service(receiver=None).process(self.request)
        outbox.put({**result, "symbol": "BAD"})
        outbox.put(result)
        received = []
        def send(value):
            if value["symbol"] == "BAD":
                raise ValueError("wrong result")
            received.append(value)
        with self.assertLogs("marketscreener", "ERROR"):
            outbox.flush(send)
        self.assertEqual((received, outbox.count()), ([result], 0))

    def test_prune_deletes_only_old_results(self):
        service = self.service()
        service.process(self.request)
        self.assertEqual(service.receiver.prune(1), 0)
        self.assertEqual(service.receiver.prune(-1), 1)


class InputTests(Base):
    def test_bad_symbol_and_huge_number_refuse_one_item(self):
        request = self.batch(5)
        request["items"][0]["symbol"] = " "
        request["items"][1]["symbol"] = None
        request["items"][2]["features"][0][5] = 10 ** 400
        results = self.service().process(request)
        for result in results:
            check_result_shape(self, result)
        self.assertEqual([r["status"] for r in results], ["INVALID"] * 3 + ["OK"] * 2)

    def test_profile_and_low_confidence_only_warn(self):
        wide = {name: [-1e9, 1e9] for name in FEATURE_NAMES}
        document = {"feature_schema_version": FEATURE_SCHEMA_VERSION, "fit_on": "train_only",
                    "symbols": ["TEST_A"], "ranges": wide}
        service = self.service(input_profile=InputProfile(document))
        self.assertEqual(service.process(self.request)[0]["warnings"], [])
        document = {**document, "symbols": [], "ranges": {**wide, "rd_last": [1e8, 1e9]}}
        service = self.service(input_profile=InputProfile(document), low_confidence_threshold=0.6)
        [result] = service.process(self.request)
        check_result_shape(self, result)
        self.assertEqual((result["status"], result["warnings"]),
                         ("OK", ["unknown_symbol", "feature_out_of_train_range:rd_last", "low_confidence"]))

    def test_environment_overrides_config(self):
        config = apply_environment({"port": 1, "host": "a"}, {"MARKETSCREENER_PORT": "9", "MARKETSCREENER_HOST": ""})
        self.assertEqual(config, {"port": 9, "host": "a"})


class HttpTests(Base):
    def serve(self, service, **options):
        server = PredictionServer(("127.0.0.1", 0), make_handler(service, **options))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def post(self, server, body):
        connection = http.client.HTTPConnection(*server.server_address, timeout=20)
        self.addCleanup(connection.close)
        connection.request("POST", "/predict", body=body)
        return connection.getresponse().status

    def test_full_universe_fits_the_default_limit(self):
        server = self.serve(self.service(receiver=None))
        body = json.dumps(self.batch(243), indent=1)
        self.assertGreater(len(body), 1_048_576)
        self.assertEqual(self.post(server, body), 200)

    def test_too_large_body_always_gets_413(self):
        server = self.serve(self.service(receiver=None), max_body_bytes=1000)
        self.assertEqual({self.post(server, b" " * 3_000_000) for _ in range(10)}, {413})

    def test_silent_client_gets_408(self):
        server = self.serve(self.service(receiver=None), timeout_seconds=0.3)
        with socket.create_connection(server.server_address, timeout=10) as client:
            client.sendall(b"POST /predict HTTP/1.1\r\nHost: x\r\nContent-Length: 100\r\n\r\n{")
            self.assertIn(b" 408 ", client.recv(100))

    def test_deeply_nested_json_is_a_bad_request(self):
        server = self.serve(self.service(receiver=None))
        self.assertEqual(self.post(server, "[" * 200_000), 400)

    def test_stop_waits_for_the_request_in_progress(self):
        entered = threading.Event()
        def slow(*args, **kwargs):
            entered.set()
            time.sleep(0.5)
            return fake_predict(*args, **kwargs)
        service = self.service(predict=slow)
        server = PredictionServer(("127.0.0.1", 0), make_handler(service))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        statuses = []
        client = threading.Thread(target=lambda: statuses.append(self.post(server, json.dumps(self.request))))
        client.start()
        self.assertTrue(entered.wait(10))
        server.shutdown()
        server.server_close()
        self.assertEqual(service.receiver.count(), 1)
        client.join()
        self.assertEqual(statuses, [200])


class PipelineTests(Base):
    def test_wrong_state_switches(self):
        metrics = Metrics()
        # The forecast turns to BUY one minute after the market has already left it.
        for minute, (truth, forecast) in enumerate([(0, 0), (1, 0), (0, 1), (0, 0)]):
            metrics.add(LabelRecord("X", minute * 60000, truth, None, "X:1", True, ""),
                        PredictionRecord("X", minute * 60000, "m", "f", "OK", forecast, (0.2, 0.5, 0.3), ""))
        metrics.finish()
        changes = metrics.summary()["state_changes"]
        self.assertEqual((changes["predicted_switches"], changes["false_switches"]), (2, 0))
        self.assertEqual((changes["wrong_state_switches"], changes["wrong_state_switch_rate"]), (1, 0.5))

    def test_frozen_labels_are_protected(self):
        path = self.tmp / "labels.json"
        check_frozen(path, label_definition(10, 0.0005, 0.7))
        path.write_text(json.dumps(label_definition(10, 0.0005, 0.7)), encoding="utf-8")
        check_frozen(path, label_definition(10, 0.0005, 0.7))
        with self.assertRaises(ValueError):
            check_frozen(path, label_definition(5, 0.0005, 0.7))
        check_frozen(ROOT / "manifests/label-definition.json", label_definition(10, 0.0005, 0.7))

    def test_publish_moves_all_files_or_none(self):
        try:
            from marketscreener.train import replace_all
        except ImportError as exc:
            self.skipTest(str(exc))
        stage, root = self.tmp / "stage", self.tmp / "root"
        for folder, text in ((stage, "new"), (root, "old")):
            folder.mkdir()
            for name in ("a", "b"):
                (folder / name).write_text(text)
        (stage / "c").write_text("new")
        (self.tmp / "backup1").mkdir(), (self.tmp / "backup2").mkdir()
        with self.assertRaises(OSError):
            replace_all(stage, root, [Path(n) for n in ("a", "b", "missing")], self.tmp / "backup1")
        self.assertEqual([(root / n).read_text() for n in ("a", "b")], ["old", "old"])
        for name in ("a", "b"):
            (stage / name).write_text("new")
        replace_all(stage, root, [Path(n) for n in ("a", "b", "c")], self.tmp / "backup2")
        self.assertEqual([(root / n).read_text() for n in ("a", "b", "c")], ["new"] * 3)

    def test_skipped_tests_are_counted(self):
        self.assertEqual(skipped_tests("Ran 5 tests\n\nOK (skipped=3)\n"), 3)
        self.assertEqual(skipped_tests("FAILED (failures=1, skipped=2)\n"), 2)
        self.assertEqual(skipped_tests("OK\n"), 0)


if __name__ == "__main__":
    unittest.main()
