"""Adapter from the customer's DS envelope (model-window-64x6-v1) to the internal request.

The customer answered on 2026-12-15 that rows carry no timestamps and that READY windows are
continuous, so timestamp[i] = windowStartTimestamp + i * 60000. The adapter accepts a READY
window only if its own bounds confirm that: windowEnd must equal windowStart + 63 minutes.
Prices and RD are passed through untouched; all value checks stay in contracts.py.
"""

from __future__ import annotations

from marketscreener.common import MINUTE_MS, ValidationError

CONTRACT_VERSION = "model-window-64x6-v1"
ENVELOPE_FIELDS = {"contractVersion", "timeframe", "lookbackSteps", "featureColumns", "generatedAt", "items"}
ITEM_FIELDS = {"symbol", "state", "reason", "pointsCollected", "expectedPoints",
               "windowStartTimestamp", "windowEndTimestamp", "features"}
LOOKBACK = 64
WARMUP_REASONS = ("missing_joined_rows", "gap_detected", "stale_data", "not_enough_points")


def is_market_payload(payload) -> bool:
    return isinstance(payload, dict) and "contractVersion" in payload


def to_internal(payload: dict) -> tuple[dict, dict[int, tuple[str, str]]]:
    """Return (internal request, {item index: (refusal status, reason)}).

    A problem in the envelope raises ValidationError. A problem in one item refuses that item only.
    """
    if not isinstance(payload, dict):
        raise ValidationError("API payload must be an object")
    if payload.get("contractVersion") != CONTRACT_VERSION:
        raise ValidationError(f"Unsupported contractVersion: expected {CONTRACT_VERSION}")
    missing = ENVELOPE_FIELDS - set(payload)
    if missing:
        raise ValidationError(f"Missing envelope fields: {sorted(missing)}")
    if not isinstance(payload["items"], list):
        raise ValidationError("items must be an array")
    items, refusals = [], {}
    for index, item in enumerate(payload["items"]):
        if not isinstance(item, dict):
            raise ValidationError("Each item must be an object")
        converted = {"symbol": item.get("symbol"), "windowEndTimestamp": item.get("windowEndTimestamp")}
        refusal = _refusal(item)
        if refusal:
            refusals[index] = refusal
        else:
            start = item["windowStartTimestamp"]
            converted.update(
                state="READY", reason="", pointsCount=LOOKBACK, windowStartTimestamp=start,
                timestamps=[start + i * MINUTE_MS for i in range(LOOKBACK)], features=item["features"])
        items.append(converted)
    request = {"schema_version": "1.0.0", "timeframe": payload["timeframe"],
               "lookbackSteps": payload["lookbackSteps"], "featureColumns": payload["featureColumns"],
               "generatedAt": payload["generatedAt"], "items": items}
    return request, refusals


def _refusal(item: dict) -> tuple[str, str] | None:
    missing = ITEM_FIELDS - set(item)
    if missing:
        return "INVALID", f"Missing item fields: {sorted(missing)}"
    state, reason = item["state"], item["reason"]
    if state == "WARMUP":
        if reason not in WARMUP_REASONS:
            return "INVALID", f"Unknown WARMUP reason: {reason!r}"
        return ("STALE" if reason == "stale_data" else "WARMUP"), reason
    if state != "READY" or reason is not None:
        return "INVALID", "Expected state READY with null reason, or WARMUP with a reason"
    features = item["features"]
    if (type(item["pointsCollected"]) is not int or type(item["expectedPoints"]) is not int
            or item["pointsCollected"] != LOOKBACK or item["expectedPoints"] != LOOKBACK
            or not isinstance(features, list) or len(features) != LOOKBACK):
        return "INVALID", "READY requires 64 points and 64 feature rows"
    start, end = item["windowStartTimestamp"], item["windowEndTimestamp"]
    if type(start) is not int or type(end) is not int:
        return "INVALID", "Window bounds must be integer milliseconds"
    if end - start != (LOOKBACK - 1) * MINUTE_MS:
        return "INVALID", "READY window is not 64 continuous minutes"
    return None
