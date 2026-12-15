"""Inference service (participant 5).

One prediction path for every request item:
    market_api (customer envelope only) -> validate_request (participant 1)
    -> predict_ready (participant 4, which calls the shared feature builder of participant 3)
    -> optional smoothing -> response by schemas/prediction.schema.json
    -> local test receiver (OK results only), or the outbox if the receiver is unavailable.

Run:   python -m marketscreener.service --config configs/service.json
       python -m marketscreener.service --now 2026-10-17T12:01:00Z   # historical replay clock
Stop:  Ctrl+C or SIGTERM.
Endpoints: GET /health, GET /ready, POST /predict.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import signal
import sqlite3
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .common import CLASS_NAMES, MINUTE_MS, ValidationError, load_json, sha256_file, utc_ms, utc_now
from .contracts import validate_envelope, validate_request
from .input_profile import PROFILE, InputProfile
from .market_api import is_market_payload, to_internal
from .receiver import TRANSIENT_ERRORS, LocalReceiver, Outbox, deliver
from .smoothing import Smoother, argmax_class, smoothed_version

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_VERSION = "1.1.0"  # 1.1.0 adds "warnings"
MODEL_SHA_ENV = "MARKETSCREENER_MODEL_SHA256"
# Environment variable -> (service.json key, type). See .env.example.
ENVIRONMENT = {"MARKETSCREENER_HOST": ("host", str), "MARKETSCREENER_PORT": ("port", int),
               "MARKETSCREENER_LOG_LEVEL": ("log_level", str), "MARKETSCREENER_RECEIVER_DB": ("receiver_db", str),
               "MARKETSCREENER_MODEL_ROOT": ("model_root", str), MODEL_SHA_ENV: ("model_sha256", str)}
DRAIN_LIMIT_BYTES = 16 * 1_048_576
MAINTENANCE_SECONDS = 10
VERSION_FIELDS = ("model_version", "feature_schema_version", "label_definition_version")

log = logging.getLogger("marketscreener.service")


class DeliveryFailure(RuntimeError):
    """At least one result was not acknowledged; retain all batch diagnostics for HTTP 503."""

    def __init__(self, results: list[dict]):
        super().__init__("Result delivery failed; retry the request")
        self.results = results


def apply_environment(config: dict, environ=os.environ) -> dict:
    """Nonempty environment variables override service.json."""
    return {**config, **{key: kind(environ[name]) for name, (key, kind) in ENVIRONMENT.items() if environ.get(name)}}


def load_model(root: Path, expected_sha256: str | None = None):
    """Return (bundle, error). Never raises: a missing or broken model means 'not ready'."""
    try:
        from .model_bundle import load_bundle  # needs numpy/scikit-learn, so imported lazily
        return load_bundle(root=root, expected_sha256=expected_sha256), None
    except Exception as exc:  # ImportError, ValidationError, OSError, corrupted pickle, ...
        return None, f"{type(exc).__name__}: {exc}"


def _manifest_versions(root: Path) -> dict:
    """Versions to report while the model is unavailable (schema requires nonempty strings)."""
    try:
        manifest = load_json(root / "manifests/model-manifest.json")
        return {field: str(manifest[field]) for field in VERSION_FIELDS}
    except (ValidationError, KeyError, TypeError):
        return {field: "unavailable" for field in VERSION_FIELDS}


class Service:
    def __init__(self, bundle=None, *, model_error="model is not loaded", predict=None,
                 receiver: LocalReceiver | None = None, clock=None, versions=None,
                 artifact_sha256=None, delivery_attempts=3, delivery_backoff_seconds=0.2,
                 delivery_deadline_seconds=10.0, outbox: Outbox | None = None, smoothing_alpha=None,
                 input_profile: InputProfile | None = None, low_confidence_threshold=None):
        self.bundle = bundle
        self.model_error = None if bundle is not None else model_error
        self.versions = ({field: bundle[field] for field in VERSION_FIELDS} if bundle is not None
                         else versions or {field: "unavailable" for field in VERSION_FIELDS})
        self.smoother = Smoother(smoothing_alpha) if smoothing_alpha is not None else None
        if self.smoother:
            self.versions = dict(self.versions, model_version=smoothed_version(
                self.versions["model_version"], self.smoother.alpha))
        self.artifact_sha256 = artifact_sha256
        self.receiver = receiver
        self.outbox = outbox
        self.input_profile = input_profile
        self.low_confidence_threshold = low_confidence_threshold
        self.delivery_deadline_seconds = delivery_deadline_seconds
        self.clock = clock or (lambda: int(time.time() * 1000))
        self._predict = predict
        self._lock = threading.Lock()  # one inference at a time (about 3 ms each)
        self.delivery_attempts = delivery_attempts
        self.delivery_backoff_seconds = delivery_backoff_seconds

    @classmethod
    def from_config(cls, config: dict, *, root: Path = ROOT, now: str | None = None) -> "Service":
        config = apply_environment(config)
        model_root = (root / config.get("model_root", ".")).resolve()
        bundle, error = load_model(model_root, config.get("model_sha256"))
        receiver_db = root / config.get("receiver_db", ".build/service/receiver.sqlite")
        model_path = model_root / "artifacts/model.joblib"
        fixed_now = utc_ms(now) if now else None
        return cls(
            bundle, model_error=error,
            receiver=LocalReceiver(receiver_db),
            outbox=Outbox(receiver_db.with_name(receiver_db.stem + "-outbox.sqlite")),
            clock=(lambda: fixed_now) if fixed_now is not None else None,
            versions=_manifest_versions(model_root),
            artifact_sha256=sha256_file(model_path) if bundle is not None else None,
            delivery_attempts=int(config.get("delivery_attempts", 3)),
            delivery_backoff_seconds=float(config.get("delivery_backoff_seconds", 0.2)),
            delivery_deadline_seconds=float(config.get("delivery_deadline_seconds", 10)),
            smoothing_alpha=config.get("smoothing_alpha"),
            input_profile=InputProfile.load(model_root / PROFILE) if (model_root / PROFILE).is_file() else None,
            low_confidence_threshold=config.get("low_confidence_threshold"),
        )

    # ---- readiness -------------------------------------------------------------------
    def readiness(self) -> dict:
        reason = self.model_error or ""
        if self.receiver is not None:
            try:
                self.receiver.check()
            except sqlite3.Error as exc:
                reason = "; ".join(filter(None, (reason, f"receiver is unavailable: {exc}")))
        return {"ready": not reason, "reason": reason, **self.versions,
                "artifact_sha256": self.artifact_sha256,
                "undelivered": self.outbox.count() if self.outbox is not None else 0}

    # ---- request processing ------------------------------------------------------------
    def process(self, payload, now_ms: int | None = None) -> list[dict]:
        """Preflight the envelope, then return one result per item or raise DeliveryFailure."""
        now_ms = self.clock() if now_ms is None else now_ms
        payload, refusals = to_internal(payload) if is_market_payload(payload) else (payload, {})
        validate_envelope(payload, now_ms=now_ms)
        results, delivery_failed = [], False
        deadline = time.monotonic() + self.delivery_deadline_seconds
        for index, item in enumerate(payload["items"]):
            try:
                result, failed = self._process_item(payload, item, now_ms, refusals.get(index),
                                                    deadline, delivery_failed)
                delivery_failed |= failed
            except Exception as exc:  # safety net: an unexpected bug never becomes a prediction
                log.exception("processing failed for %s", item.get("symbol"))
                result = self._refusal(item, "ERROR", f"Processing failed: {type(exc).__name__}")
            results.append(result)
        if delivery_failed:
            raise DeliveryFailure(results)
        return results

    def _process_item(self, payload: dict, item: dict, now_ms: int, refusal, deadline: float,
                      receiver_failing: bool) -> tuple[dict, bool]:
        started = time.perf_counter()
        single = dict(payload, items=[item])  # predict_ready accepts exactly one item
        check = None
        if refusal is None:
            try:
                check = validate_request(single, now_ms=now_ms)[0]
            except ValidationError as exc:
                refusal = "INVALID", str(exc)
        if refusal is not None:
            result = self._refusal(item, *refusal)
        else:
            if check["status"] == "STALE" and item["state"] == "READY":
                result = self._refusal(item, "STALE", "Window is older than 120 s at forecast time")
            elif not check["inference_allowed"]:
                result = self._refusal(item, check["status"], item["reason"])
            elif self.bundle is None:
                result = self._refusal(item, "MODEL_UNAVAILABLE", self.model_error)
            else:
                result = self._predict_item(single, item, now_ms)
        delivery_failed = False
        if result["status"] == "OK" and self.receiver is not None:
            try:
                if receiver_failing and time.monotonic() >= deadline:
                    raise TimeoutError("receiver is unavailable, delivery time of this request is over")
                self._deliver(result, deadline)
            except Exception as exc:
                queued = isinstance(exc, TRANSIENT_ERRORS) and self._queue(result)
                result = self._refusal(item, "ERROR", f"Delivery failed: {type(exc).__name__}: {exc}"
                                       + ("; queued for redelivery" if queued else ""))
                delivery_failed = True
        self._log(result, started)
        return result, delivery_failed

    def _predict_item(self, single: dict, item: dict, now_ms: int) -> dict:
        predict = self._predict
        if predict is None:
            from .model_bundle import predict_ready as predict
        try:
            with self._lock:
                out = predict(self.bundle, single, now_ms=now_ms)
        except Exception as exc:
            log.exception("inference failed for %s", item["symbol"])
            return self._refusal(item, "ERROR", f"Inference failed: {type(exc).__name__}: {exc}")
        if self.smoother:
            probabilities = self.smoother.apply(out["symbol"], out["window_end_timestamp"], out["probabilities"])
            code = argmax_class(probabilities)
            out = {**out, "model_version": self.versions["model_version"], "probabilities": probabilities,
                   "prediction": code, "class_name": CLASS_NAMES[code], "confidence": max(probabilities)}
        warnings = self.input_profile.warnings(item) if self.input_profile is not None else []
        if self.low_confidence_threshold is not None and out["confidence"] < self.low_confidence_threshold:
            warnings.append("low_confidence")
        return {
            "schema_version": SCHEMA_VERSION,
            "symbol": out["symbol"],
            "timeframe": out["timeframe"],
            "window_end_timestamp": out["window_end_timestamp"],
            "as_of_timestamp": out["as_of_timestamp"],
            "generated_at": utc_now(),
            "model_version": out["model_version"],
            "feature_schema_version": out["feature_schema_version"],
            "label_definition_version": out["label_definition_version"],
            "processing_id": uuid.uuid4().hex,
            "status": "OK",
            "prediction": out["prediction"],
            "class_name": out["class_name"],
            "probabilities": out["probabilities"],
            "confidence": out["confidence"],
            "reason": "",
            "warnings": warnings,
        }

    def _refusal(self, item: dict, status: str, reason: str) -> dict:
        """Diagnostic answer: no class and no probabilities, reason filled. Never NEUTRAL."""
        symbol, end = item.get("symbol"), item.get("windowEndTimestamp")
        end = end if type(end) is int and end >= 0 and end % MINUTE_MS == 0 else None
        return {
            "schema_version": SCHEMA_VERSION,
            "symbol": symbol if isinstance(symbol, str) and symbol else "UNKNOWN",
            "timeframe": "1m",
            "window_end_timestamp": end,
            "as_of_timestamp": end + MINUTE_MS if end is not None else None,
            "generated_at": utc_now(),
            **self.versions,
            "processing_id": uuid.uuid4().hex,
            "status": status,
            "prediction": None,
            "class_name": None,
            "probabilities": None,
            "confidence": None,
            "reason": reason or status,
            "warnings": [],
        }

    def _queue(self, result: dict) -> bool:
        if self.outbox is None:
            return False
        try:
            self.outbox.put(result)
            return True
        except sqlite3.Error as exc:
            log.error(json.dumps({"event": "outbox_failed", "processing_id": result["processing_id"],
                                  "error": f"{type(exc).__name__}: {exc}"}))
            return False

    def flush_outbox(self) -> int:
        """Redeliver stored results. Called from the maintenance thread."""
        if self.outbox is None or self.receiver is None or not self.outbox.count():
            return 0
        sent = self.outbox.flush(self.receiver.accept)
        if sent:
            log.info(json.dumps({"event": "outbox_delivered", "count": sent}))
        return sent

    def _deliver(self, result: dict, deadline: float | None = None) -> None:
        try:
            if self.outbox is not None:
                self.outbox.discard(result)  # first, so that flush() cannot send an older forecast later
            outcome = deliver(self.receiver.accept, result, attempts=self.delivery_attempts,
                              backoff_seconds=self.delivery_backoff_seconds, deadline=deadline)
            log.info(json.dumps({"event": "delivered", "processing_id": result["processing_id"],
                                 "outcome": outcome}))
        except Exception as exc:  # a client retry of the same window is safe: the receiver deduplicates
            log.error(json.dumps({"event": "delivery_failed", "processing_id": result["processing_id"],
                                  "error": f"{type(exc).__name__}: {exc}"}))
            raise

    def _log(self, result: dict, started: float) -> None:
        extra = {"warnings": result["warnings"]} if result["warnings"] else {}
        log.info(json.dumps({
            "event": "prediction", "processing_id": result["processing_id"],
            "symbol": result["symbol"], "window_end_timestamp": result["window_end_timestamp"],
            "model_version": result["model_version"], "status": result["status"],
            "reason": result["reason"], "duration_ms": round((time.perf_counter() - started) * 1000, 2), **extra,
        }, ensure_ascii=False))

    def close(self) -> None:
        if self.receiver is not None:
            self.receiver.close()
        if self.outbox is not None:
            self.outbox.close()


# ---- HTTP ------------------------------------------------------------------------------
class PredictionServer(ThreadingHTTPServer):
    daemon_threads = False  # server_close() waits for requests in progress


def make_handler(service: Service, max_body_bytes: int = 4_194_304, timeout_seconds: float = 15):
    class Handler(BaseHTTPRequestHandler):
        timeout = timeout_seconds  # for every socket read, so a silent client cannot hold a thread

        def do_GET(self):
            if self.path == "/health":
                self._send(200, {"status": "alive"})
            elif self.path == "/ready":
                ready = service.readiness()
                self._send(200 if ready["ready"] else 503, ready)
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self):
            if self.path != "/predict":
                self._send(404, {"error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length <= 0:
                self._send(400, {"error": "missing body"})
                return
            try:
                if length > max_body_bytes:
                    self._drain(length)
                    self._send(413, {"error": f"body is larger than {max_body_bytes} bytes"})
                    return
                body = self.rfile.read(length)
            except TimeoutError:
                self._send(408, {"error": "request body was not received in time"})
                return
            try:
                payload = json.loads(body.decode("utf-8"))
                results = service.process(payload)
            except DeliveryFailure as exc:
                self._send(503, {"results": exc.results})
                return
            except (ValueError, RecursionError) as exc:  # bad JSON or unusable envelope
                self._send(400, {"error": str(exc)})
                return
            except Exception:
                log.exception("request failed")
                self._send(500, {"error": "internal error, see service log"})
                return
            self._send(200, {"results": results})

        def _drain(self, length: int) -> None:
            """Read and drop the body, otherwise the client may see a reset instead of 413."""
            left = min(length, DRAIN_LIMIT_BYTES)
            while left > 0 and (chunk := self.rfile.read(min(left, 65536))):
                left -= len(chunk)

        def _send(self, code: int, body: dict) -> None:
            data = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
            try:
                self.send_response(code)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except (ConnectionError, TimeoutError) as exc:  # results are already delivered or queued
                log.warning(json.dumps({"event": "client_disconnected", "error": type(exc).__name__}))

        def log_message(self, format, *args):  # access log at debug level only
            log.debug("%s %s", self.address_string(), format % args)

    return Handler


def maintain(service: Service, stop: threading.Event, retention_days: float | None) -> None:
    """Redeliver the outbox every few seconds and delete old results once an hour."""
    next_prune = 0.0
    while not stop.wait(MAINTENANCE_SECONDS):
        try:
            service.flush_outbox()
            if retention_days and time.monotonic() >= next_prune:
                service.receiver.prune(retention_days)
                next_prune = time.monotonic() + 3600
        except Exception:
            log.exception("maintenance failed")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="MarketScreener direction inference service")
    parser.add_argument("--config", type=Path, default=ROOT / "configs/service.json")
    parser.add_argument("--now", help="Fixed UTC replay time for historical windows, e.g. 2026-10-17T12:01:00Z")
    args = parser.parse_args(argv)
    config = apply_environment(load_json(args.config))
    logging.basicConfig(level=config.get("log_level", "INFO"), format="%(message)s")

    service = Service.from_config(config, now=args.now)
    server = PredictionServer(
        (config.get("host", "127.0.0.1"), int(config.get("port", 8080))),
        make_handler(service, int(config.get("max_body_bytes", 4_194_304)),
                     float(config.get("request_timeout_seconds", 15))))
    stop = threading.Event()
    maintenance = threading.Thread(target=maintain, args=(service, stop, config.get("receiver_retention_days")))
    maintenance.start()
    signal.signal(signal.SIGTERM, lambda *_: threading.Thread(target=server.shutdown).start())
    log.info(json.dumps({"event": "started", "address": "http://%s:%s" % server.server_address[:2],
                         "replay_now": args.now, **service.readiness()}))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        maintenance.join()
        service.close()
        log.info(json.dumps({"event": "stopped"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
