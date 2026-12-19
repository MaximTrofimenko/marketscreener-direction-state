"""One-shot GET from the agreed customer route, followed by local inference."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from getpass import getpass
import json
import os
from pathlib import Path
import sys
from urllib.error import HTTPError, URLError
from urllib.request import HTTPBasicAuthHandler, HTTPRedirectHandler, Request, build_opener

from marketscreener.common import ValidationError, load_json, utc_ms, write_json
from marketscreener.contracts import validate_envelope
from marketscreener.service import DeliveryFailure, Service

from .market_adapter import to_internal

ROOT = Path(__file__).resolve().parents[1]
API_URL = ("https://ms.2eng.ru/api/ml/ds/feature-windows"
           "?contractVersion=model-window-64x6-v1&lookbackSteps=64&readyOnly=true")
AUTH_REALM = "MarketScreener Student DS"


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValidationError("Unexpected API redirect; use the agreed route")


def fetch_windows(username, password, *, timeout=25):
    """Only HEAD and GET are sent to the fixed HTTPS route."""
    if not username or not password:
        raise ValidationError("API login and password are required")
    auth = HTTPBasicAuthHandler()
    auth.add_password(realm=AUTH_REALM, uri=API_URL, user=username, passwd=password)
    opener = build_opener(auth, NoRedirects())
    statuses = {}
    for method in ("HEAD", "GET"):
        request = Request(API_URL, method=method, headers={"Accept": "application/json"})
        with opener.open(request, timeout=timeout) as response:
            statuses[method] = response.status
            if response.status != 200:
                raise ValidationError(f"API {method} returned HTTP {response.status}")
            if method == "GET":
                raw = response.read(10_000_001)
                if len(raw) > 10_000_000:
                    raise ValidationError("API response exceeds 10 MB")
                payload = json.loads(raw)
    return payload, {"http_statuses": statuses,
                     "received_at_utc": datetime.now(timezone.utc).isoformat()}


def process_windows(payload, service):
    """Keep batch preflight; send only convertible windows to the existing service."""
    internal, rejected = to_internal(payload)
    validate_envelope(internal)  # headers and duplicates are checked before any prediction
    refusals = [{"index": i, "symbol": internal["items"][i]["symbol"],
                 "status": status, "reason": reason}
                for i, (status, reason) in rejected.items()]
    internal["items"] = [item for i, item in enumerate(internal["items"]) if i not in rejected]
    results = service.process(internal) if internal["items"] else []
    return results, refusals


def summarize(payload, metadata, results, refusals, readiness):
    generated_ms = utc_ms(payload["generatedAt"])
    ages, rd_delays, rd_modes, rd_versions = [], [], Counter(), Counter()
    for item in payload["items"]:
        end = item.get("windowEndTimestamp")
        if type(end) is int:
            ages.append((generated_ms - end - 60_000) / 1000)
        provenance = item.get("rdProvenance")
        if not isinstance(provenance, list):
            continue
        for i, point in enumerate(provenance):
            if not isinstance(point, dict):
                continue
            rd_modes[str(point.get("observationMode"))] += 1
            rd_versions[str(point.get("rdVersion"))] += 1
            available, start = point.get("availableAt"), item.get("windowStartTimestamp")
            if type(available) is int and type(start) is int:
                rd_delays.append((available - start - (i + 1) * 60_000) / 1000)
    return {
        "schema_version": "1.0.0", "api_url": API_URL, **metadata,
        "contract_version": payload["contractVersion"],
        "api_generated_at": payload["generatedAt"], "items": len(payload["items"]),
        "input_states": dict(Counter(item["state"] for item in payload["items"])),
        "prediction_statuses": dict(Counter(row["status"] for row in results)),
        "refusal_statuses": dict(Counter(row["status"] for row in refusals)),
        "class_counts": dict(Counter(row["class_name"] for row in results if row["status"] == "OK")),
        "window_age_at_generation_seconds": [min(ages), max(ages)] if ages else None,
        "rd_observation_modes": dict(rd_modes), "rd_versions": dict(rd_versions),
        "rd_availability_delay_after_close_seconds":
            [min(rd_delays), max(rd_delays)] if rd_delays else None,
        "readiness": readiness, "clock": "actual local clock; no replay override",
        "predictions_sent_to_customer_api": False,
        "passed": bool(results) and not refusals and all(row["status"] == "OK" for row in results),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=ROOT / "configs/service.json")
    parser.add_argument("--output-dir", type=Path, help="Local result directory; default: .build/market-api/<UTC>")
    args = parser.parse_args(argv)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    output = args.output_dir or ROOT / ".build/market-api" / stamp
    service = None
    try:
        config = load_json(args.config)
        service = Service.from_config(config, root=ROOT)
        readiness = service.readiness()
        if not readiness["ready"]:
            raise ValidationError(readiness["reason"])
        username = os.environ.get("MARKETSCREENER_API_USERNAME") or input("API login: ")
        password = os.environ.get("MARKETSCREENER_API_PASSWORD") or getpass("API password: ")
        payload, metadata = fetch_windows(username, password)
        results, refusals = process_windows(payload, service)
        summary = summarize(payload, metadata, results, refusals, readiness)
        write_json(output / "feature-windows.json", payload)
        write_json(output / "predictions.json", {"results": results, "refusals": refusals})
        write_json(output / "summary.json", summary)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        print(f"Local results: {output}")
        return 0 if summary["passed"] else 1
    except HTTPError as exc:
        print(f"API returned HTTP {exc.code}; check credentials and access", file=sys.stderr)
        return 1
    except (URLError, OSError, ValueError, DeliveryFailure) as exc:
        print(f"API integration failed: {exc}", file=sys.stderr)
        return 1
    finally:
        if service is not None:
            service.close()


if __name__ == "__main__":
    raise SystemExit(main())
