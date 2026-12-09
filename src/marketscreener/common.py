"""Small shared utilities with no third-party runtime dependencies."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CLASSES = (-1, 0, 1)
CLASS_NAMES = {-1: "SELL_HOLD", 0: "NEUTRAL", 1: "BUY_HOLD"}
MINUTE_MS = 60_000


class ValidationError(ValueError):
    """A contract or evaluation input is invalid."""


def load_json(path: str | Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValidationError(f"Cannot read JSON {path}: {exc}") from exc


def write_json(path: str | Path, value: Any) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def utc_ms(text: str) -> int:
    try:
        value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"Invalid ISO timestamp: {text!r}") from exc
    if value.tzinfo is None or value.utcoffset().total_seconds() != 0:
        raise ValidationError("Configuration timestamps must explicitly use UTC")
    return int(value.timestamp() * 1000)


def iso_ms(value: int) -> str:
    return datetime.fromtimestamp(value / 1000, timezone.utc).isoformat().replace("+00:00", "Z")


def require_int(value: Any, field: str) -> int:
    if isinstance(value, bool):
        raise ValidationError(f"{field}: boolean is not an integer timestamp/class")
    try:
        result = int(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValidationError(f"{field}: expected integer, got {value!r}") from exc
    if str(result) != str(value).strip():
        raise ValidationError(f"{field}: expected canonical integer, got {value!r}")
    return result
