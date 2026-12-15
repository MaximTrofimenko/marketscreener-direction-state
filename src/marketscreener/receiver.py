"""Local test receiver for service results (participant 5).

Stores each OK prediction once per idempotency key
(symbol, timeframe, window_end_timestamp, model_version) in SQLite, so a repeated
result never creates a duplicate and the stored state survives a restart.
If the source corrects a window, the new forecast replaces the old one and revision grows.
Outbox keeps results that were not delivered, in a separate file.
This is the internal test contract only, not the external MarketScreener API.

Show what the receiver holds:
    python -m marketscreener.receiver --db .build/service/receiver.sqlite
"""

from __future__ import annotations

import argparse
import json
import logging
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .common import utc_now

KEY_FIELDS = ("symbol", "timeframe", "window_end_timestamp", "model_version")
# Temporary failures worth retrying. Input/contract errors (ValueError) are never retried.
TRANSIENT_ERRORS = (OSError, sqlite3.OperationalError)

log = logging.getLogger("marketscreener.receiver")


class LocalReceiver:
    def __init__(self, path: str | Path, *, timeout_seconds: float = 1.0):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False, timeout=timeout_seconds)
        with self._db:
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS results ("
                " symbol TEXT NOT NULL, timeframe TEXT NOT NULL,"
                " window_end_timestamp INTEGER NOT NULL, model_version TEXT NOT NULL,"
                " payload TEXT NOT NULL, received_at TEXT NOT NULL,"
                " revision INTEGER NOT NULL DEFAULT 1,"
                " PRIMARY KEY (symbol, timeframe, window_end_timestamp, model_version))"
            )
            if "revision" not in {row[1] for row in self._db.execute("PRAGMA table_info(results)")}:
                self._db.execute("ALTER TABLE results ADD COLUMN revision INTEGER NOT NULL DEFAULT 1")

    def accept(self, result: dict) -> str:
        """Store an OK result. Returns "stored", "duplicate" or "corrected"."""
        if result.get("status") != "OK":
            raise ValueError("The receiver accepts only OK predictions")
        key = tuple(result[field] for field in KEY_FIELDS)
        payload = json.dumps(result, ensure_ascii=False, allow_nan=False)
        with self._lock, self._db:
            cursor = self._db.execute(
                "INSERT OR IGNORE INTO results"
                " (symbol, timeframe, window_end_timestamp, model_version, payload, received_at)"
                " VALUES (?, ?, ?, ?, ?, ?)", (*key, payload, utc_now()))
            if cursor.rowcount == 1:
                return "stored"
            where = " WHERE symbol=? AND timeframe=? AND window_end_timestamp=? AND model_version=?"
            stored = json.loads(self._db.execute("SELECT payload FROM results" + where, key).fetchone()[0])
            if all(stored[field] == result[field] for field in ("prediction", "probabilities")):
                return "duplicate"
            self._db.execute("UPDATE results SET payload=?, received_at=?, revision=revision+1" + where,
                             (payload, utc_now(), *key))
        return "corrected"

    def check(self) -> None:
        """Raise sqlite3.Error if the database cannot be written now. Changes nothing."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.execute("ROLLBACK")

    def prune(self, days: float) -> int:
        """Delete results received more than `days` ago."""
        border = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat().replace("+00:00", "Z")
        with self._lock, self._db:
            return self._db.execute("DELETE FROM results WHERE received_at < ?", (border,)).rowcount

    def results(self) -> list[dict]:
        with self._lock:
            rows = self._db.execute(
                "SELECT payload FROM results ORDER BY symbol, window_end_timestamp, model_version"
            ).fetchall()
        return [json.loads(payload) for (payload,) in rows]

    def count(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM results").fetchone()[0]

    def close(self) -> None:
        with self._lock:
            self._db.close()


class Outbox:
    """Undelivered results, one per idempotency key. The newest forecast of a key wins."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False, timeout=1.0)
        with self._db:
            self._db.execute("CREATE TABLE IF NOT EXISTS outbox (key TEXT PRIMARY KEY, payload TEXT NOT NULL)")

    @staticmethod
    def _key(result: dict) -> str:
        return json.dumps([result[field] for field in KEY_FIELDS])

    def put(self, result: dict) -> None:
        with self._lock, self._db:
            self._db.execute("INSERT OR REPLACE INTO outbox VALUES (?, ?)",
                             (self._key(result), json.dumps(result, ensure_ascii=False, allow_nan=False)))

    def discard(self, result: dict) -> None:
        """Forget this key: a newer forecast for it is about to be delivered."""
        with self._lock, self._db:
            self._db.execute("DELETE FROM outbox WHERE key=?", (self._key(result),))

    def flush(self, send) -> int:
        """Send stored results, oldest first. Stops at the first temporary failure.

        The lock is held throughout, so put() cannot replace a row between send and delete.
        """
        sent = 0
        with self._lock:
            for key, payload in self._db.execute("SELECT key, payload FROM outbox ORDER BY rowid").fetchall():
                try:
                    send(json.loads(payload))
                except TRANSIENT_ERRORS:
                    break
                except ValueError as exc:  # resending cannot fix it and must not block the queue
                    log.error(json.dumps({"event": "outbox_rejected", "key": key, "error": str(exc)}))
                with self._db:
                    self._db.execute("DELETE FROM outbox WHERE key=?", (key,))
                sent += 1
        return sent

    def count(self) -> int:
        with self._lock:
            return self._db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]

    def close(self) -> None:
        with self._lock:
            self._db.close()


def deliver(send, result: dict, *, attempts: int = 3, backoff_seconds: float = 0.2, sleep=time.sleep,
            deadline: float | None = None):
    """Call send(result) with a bounded number of retries and exponential backoff.

    Only TRANSIENT_ERRORS are retried; any other error (for example a ValueError
    for a wrong result) is raised at once, because resending will not fix it.
    No retry starts after `deadline` (time.monotonic() seconds).
    """
    for attempt in range(1, attempts + 1):
        try:
            return send(result)
        except TRANSIENT_ERRORS as exc:
            if attempt == attempts or (deadline is not None and time.monotonic() >= deadline):
                raise
            delay = backoff_seconds * 2 ** (attempt - 1)
            log.warning(json.dumps({"event": "delivery_retry", "attempt": attempt,
                                    "delay_seconds": delay, "error": type(exc).__name__}))
            sleep(delay)
    raise ValueError("attempts must be at least 1")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Print results stored by the local test receiver")
    parser.add_argument("--db", default=".build/service/receiver.sqlite")
    args = parser.parse_args(argv)
    if not Path(args.db).is_file():
        print(f"No receiver database at {args.db}")
        return 1
    receiver = LocalReceiver(args.db)
    for result in receiver.results():
        print(json.dumps(result, ensure_ascii=False))
    print(f"total: {receiver.count()}")
    receiver.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
