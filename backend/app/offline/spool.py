"""Durable SQLite spool (R8). Every incoming record is written here first, then processed.

States: PENDING -> PROCESSED | FAILED (retry later) | DEAD (gave up, kept forever).
There is no "in progress" state on purpose: if the process dies mid-record the row is still
PENDING and is simply picked up again after restart. Processing is idempotent (the ingestion
service ignores a repeated idempotency key), so that cannot create double data.

The module uses the standard library `sqlite3` with a short-lived connection per call, so it
is safe to call from `asyncio.to_thread` and has no dependency on PostgreSQL being up.
"""
import hashlib
import json
import random
import sqlite3
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.core.errors import AppError

PENDING, PROCESSED, FAILED, DEAD = "PENDING", "PROCESSED", "FAILED", "DEAD"
STATES = (PENDING, PROCESSED, FAILED, DEAD)

UPSTREAM_UNAVAILABLE = "UPSTREAM_UNAVAILABLE"
DATABASE_UNAVAILABLE = "DATABASE_UNAVAILABLE"
PROCESSING_ERROR = "PROCESSING_ERROR"
STALE_SOURCE_DATA = "STALE_SOURCE_DATA"
FAILURE_CLASSES = (UPSTREAM_UNAVAILABLE, DATABASE_UNAVAILABLE, PROCESSING_ERROR,
                   STALE_SOURCE_DATA)
# Outages are not the record's fault, so they never move it to DEAD.
OUTAGE_CLASSES = (UPSTREAM_UNAVAILABLE, DATABASE_UNAVAILABLE)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS spool (
    event_id        TEXT PRIMARY KEY,
    idempotency_key TEXT NOT NULL UNIQUE,
    category        TEXT NOT NULL,
    source          TEXT,
    observed_at     TEXT,
    payload         TEXT NOT NULL,
    received_at     TEXT NOT NULL,
    state           TEXT NOT NULL DEFAULT 'PENDING',
    attempts        INTEGER NOT NULL DEFAULT 0,
    next_retry_at   TEXT,
    failure_class   TEXT,
    last_error      TEXT,
    outcome         TEXT,
    processed_at    TEXT
);
CREATE INDEX IF NOT EXISTS ix_spool_state ON spool(state, next_retry_at);
"""


def _ts(dt: datetime) -> str:
    """Fixed-width UTC text so string comparison equals time comparison."""
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _parse_required(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=UTC)


def _parse(text: str | None) -> datetime | None:
    return None if text is None else _parse_required(text)


def backoff_seconds(attempt: int, base: float, cap: float,
                    rng: Callable[[], float] = random.random) -> float:
    """Delay before retry number `attempt` (1-based): base * 2^(attempt-1), capped.

    Jitter keeps 50-100% of the delay, so many records do not retry in lockstep. The result
    never exceeds `cap`.
    """
    raw = min(cap, base * (2 ** max(0, attempt - 1)))
    return raw * (0.5 + 0.5 * rng())


def compute_spool_key(category: str, payload: dict) -> str:
    """Client-supplied idempotency_key (scoped by source) wins; otherwise hash the content."""
    client_key, source = payload.get("idempotency_key"), payload.get("source")
    if isinstance(client_key, str) and client_key and isinstance(source, str):
        return f"client:{source}:{client_key}"[:128]
    canonical = json.dumps({"c": category, "p": payload}, sort_keys=True, default=str)
    return "hash:" + hashlib.sha256(canonical.encode()).hexdigest()


@dataclass
class SpoolRecord:
    event_id: str
    idempotency_key: str
    category: str
    payload: dict
    received_at: datetime
    state: str
    attempts: int
    next_retry_at: datetime | None
    failure_class: str | None
    last_error: str | None
    outcome: str | None
    source: str | None = None
    observed_at: str | None = None
    processed_at: datetime | None = None

    def as_dict(self) -> dict:
        return {
            "event_id": self.event_id, "category": self.category, "source": self.source,
            "observed_at": self.observed_at, "state": self.state, "attempts": self.attempts,
            "received_at": self.received_at.isoformat(),
            "next_retry_at": self.next_retry_at.isoformat() if self.next_retry_at else None,
            "failure_class": self.failure_class, "last_error": self.last_error,
            "outcome": self.outcome,
            "processed_at": self.processed_at.isoformat() if self.processed_at else None,
        }


def _row(r: sqlite3.Row) -> SpoolRecord:
    return SpoolRecord(
        event_id=r["event_id"], idempotency_key=r["idempotency_key"], category=r["category"],
        payload=json.loads(r["payload"]), received_at=_parse_required(r["received_at"]),
        state=r["state"], attempts=r["attempts"], next_retry_at=_parse(r["next_retry_at"]),
        failure_class=r["failure_class"], last_error=r["last_error"], outcome=r["outcome"],
        source=r["source"], observed_at=r["observed_at"], processed_at=_parse(r["processed_at"]))


class Spool:
    def __init__(self, path: str | Path, max_attempts: int = 8, backoff_base: float = 2.0,
                 backoff_cap: float = 300.0, rng: Callable[[], float] = random.random) -> None:
        self.path = Path(path)
        self.max_attempts = max_attempts
        self.backoff_base = backoff_base
        self.backoff_cap = backoff_cap
        self._rng = rng
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript(_SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.path, timeout=30)
        conn.row_factory = sqlite3.Row
        try:
            with conn:  # commit on success, rollback on error
                yield conn
        finally:
            conn.close()

    # ---- write side -------------------------------------------------------------------
    def enqueue(self, category: str, payload: dict, now: datetime,
                event_id: str | None = None) -> tuple[SpoolRecord, bool]:
        """Store a record. Returns (record, is_duplicate). A repeated key returns the original."""
        key = compute_spool_key(category, payload)
        source = payload.get("source") if isinstance(payload.get("source"), str) else None
        observed = payload.get("observed_at")
        with self._conn() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO spool (event_id, idempotency_key, category, source, "
                "observed_at, payload, received_at, state) VALUES (?,?,?,?,?,?,?, 'PENDING')",
                (event_id or uuid.uuid4().hex, key, category, source,
                 None if observed is None else str(observed),
                 json.dumps(payload, default=str), _ts(now)))
            row = c.execute("SELECT * FROM spool WHERE idempotency_key=?", (key,)).fetchone()
            return _row(row), cur.rowcount == 0

    def due(self, now: datetime, limit: int = 50) -> list[SpoolRecord]:
        """PENDING, or FAILED whose retry time has come. Oldest first."""
        with self._conn() as c:
            rows = c.execute(
                "SELECT * FROM spool WHERE state='PENDING' "
                "OR (state='FAILED' AND next_retry_at <= ?) ORDER BY received_at LIMIT ?",
                (_ts(now), limit)).fetchall()
        return [_row(r) for r in rows]

    def mark_processed(self, event_id: str, now: datetime, outcome: str,
                       note_class: str | None = None) -> None:
        """outcome: ACCEPTED | DUPLICATE | REJECTED. note_class may carry STALE_SOURCE_DATA."""
        with self._conn() as c:
            c.execute(
                "UPDATE spool SET state='PROCESSED', outcome=?, processed_at=?, "
                "next_retry_at=NULL, failure_class=?, last_error=NULL WHERE event_id=?",
                (outcome, _ts(now), note_class, event_id))

    def mark_failed(self, event_id: str, now: datetime, failure_class: str,
                    error: str) -> SpoolRecord:
        """Record a failed attempt; schedule a retry or, for PROCESSING_ERROR only, go DEAD."""
        with self._conn() as c:
            row = c.execute("SELECT attempts FROM spool WHERE event_id=?", (event_id,)).fetchone()
            attempts = row["attempts"] + 1
            if failure_class not in OUTAGE_CLASSES and attempts >= self.max_attempts:
                c.execute("UPDATE spool SET state='DEAD', attempts=?, next_retry_at=NULL, "
                          "failure_class=?, last_error=? WHERE event_id=?",
                          (attempts, failure_class, error[:500], event_id))
            else:
                delay = backoff_seconds(attempts, self.backoff_base, self.backoff_cap, self._rng)
                c.execute("UPDATE spool SET state='FAILED', attempts=?, next_retry_at=?, "
                          "failure_class=?, last_error=? WHERE event_id=?",
                          (attempts, _ts(now + timedelta(seconds=delay)), failure_class,
                           error[:500], event_id))
            return _row(c.execute("SELECT * FROM spool WHERE event_id=?", (event_id,)).fetchone())

    def manual_retry(self, event_id: str) -> SpoolRecord:
        """FAILED/DEAD -> PENDING with a fresh attempt count. Other states are a 409."""
        with self._conn() as c:
            row = c.execute("SELECT state FROM spool WHERE event_id=?", (event_id,)).fetchone()
            if row is None:
                raise AppError(404, "SPOOL_RECORD_NOT_FOUND", f"No spool record {event_id}")
            if row["state"] not in (FAILED, DEAD):
                raise AppError(409, "SPOOL_RECORD_NOT_RETRYABLE",
                               f"Only FAILED or DEAD records can be retried, not {row['state']}")
            c.execute("UPDATE spool SET state='PENDING', attempts=0, next_retry_at=NULL "
                      "WHERE event_id=?", (event_id,))
            return _row(c.execute("SELECT * FROM spool WHERE event_id=?", (event_id,)).fetchone())

    # ---- read side --------------------------------------------------------------------
    def get(self, event_id: str) -> SpoolRecord | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM spool WHERE event_id=?", (event_id,)).fetchone()
        return None if row is None else _row(row)

    def count(self, state: str | None = None) -> int:
        sql, args = "SELECT COUNT(*) n FROM spool", []
        if state:
            sql += " WHERE state=?"
            args.append(state)
        with self._conn() as c:
            return c.execute(sql, args).fetchone()["n"]

    def list(self, state: str | None = None, limit: int = 100, offset: int = 0
             ) -> list[SpoolRecord]:
        sql, args = "SELECT * FROM spool", []
        if state:
            sql += " WHERE state=?"
            args.append(state)
        sql += " ORDER BY received_at DESC LIMIT ? OFFSET ?"
        with self._conn() as c:
            return [_row(r) for r in c.execute(sql, (*args, limit, offset)).fetchall()]

    def health(self, now: datetime) -> dict:
        with self._conn() as c:
            counts = {s: 0 for s in STATES}
            for r in c.execute("SELECT state, COUNT(*) n FROM spool GROUP BY state"):
                counts[r["state"]] = r["n"]
            oldest = c.execute("SELECT MIN(received_at) m FROM spool "
                               "WHERE state IN ('PENDING','FAILED')").fetchone()["m"]
            next_retry = c.execute("SELECT MIN(next_retry_at) m FROM spool "
                                   "WHERE state='FAILED'").fetchone()["m"]
        oldest_dt = _parse(oldest)
        return {
            "counts": counts,
            "oldest_pending_age_seconds": (None if oldest_dt is None
                                           else max(0.0, (now - oldest_dt).total_seconds())),
            "next_retry_at": next_retry,
            "backlog": counts[PENDING] + counts[FAILED],
        }
