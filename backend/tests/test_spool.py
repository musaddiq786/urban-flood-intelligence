"""Offline spool: durability, backoff, dead-letter, manual retry, outage -> recovery."""
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from app.core.errors import AppError
from app.ingestion.payloads import Category
from app.ingestion.providers import ProviderUnavailableError
from app.models import IngestionEvent, RainfallObservation
from app.offline.spool import Spool, backoff_seconds, compute_spool_key
from app.offline.worker import SpoolWorker, classify_failure, make_db_handler

NOW = datetime(2026, 7, 1, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(days=1)


def payload(grid=None, **extra):
    h3 = sorted(grid.h3_to_id)[0] if grid else "x"
    return {"source": "demo", "observed_at": "2026-07-01T11:55:00+00:00", "h3_index": h3,
            "intensity_mm_per_hr": 30, "accumulated_mm": 90, "is_synthetic": True, **extra}


@pytest.fixture
def spool(tmp_path):
    return Spool(tmp_path / "spool.sqlite3", max_attempts=3, backoff_base=2, backoff_cap=10,
                 rng=lambda: 1.0)


# ---------------- backoff ----------------
def test_backoff_doubles_then_hits_the_cap():
    delays = [backoff_seconds(n, 2, 60, lambda: 1.0) for n in range(1, 9)]
    assert delays == [2, 4, 8, 16, 32, 60, 60, 60]


def test_jitter_stays_between_half_and_full_delay_and_never_exceeds_cap():
    assert backoff_seconds(3, 2, 60, lambda: 0.0) == 4
    assert backoff_seconds(3, 2, 60, lambda: 1.0) == 8
    assert all(backoff_seconds(n, 2, 60) <= 60 for n in range(1, 30))


def test_failure_classification():
    assert classify_failure(ProviderUnavailableError("x")) == "UPSTREAM_UNAVAILABLE"
    assert classify_failure(ConnectionRefusedError()) == "DATABASE_UNAVAILABLE"
    assert classify_failure(OperationalError("s", {}, Exception("down"))) == "DATABASE_UNAVAILABLE"
    assert classify_failure(ValueError("bug")) == "PROCESSING_ERROR"


# ---------------- spool storage ----------------
def test_record_is_durable_with_metadata(spool, tmp_path):
    rec, dup = spool.enqueue("RAINFALL", payload(), NOW)
    assert not dup and rec.state == "PENDING" and rec.attempts == 0
    assert rec.source == "demo" and rec.observed_at == "2026-07-01T11:55:00+00:00"
    again = Spool(tmp_path / "spool.sqlite3").get(rec.event_id)  # a new object = a restart
    assert again.payload == rec.payload and again.received_at == NOW


def test_same_content_or_client_key_is_one_record(spool):
    a, d1 = spool.enqueue("RAINFALL", payload(), NOW)
    b, d2 = spool.enqueue("RAINFALL", payload(), NOW + timedelta(seconds=5))
    assert not d1 and d2 and a.event_id == b.event_id
    k1, _ = spool.enqueue("RAINFALL", payload(idempotency_key="k1", intensity_mm_per_hr=1), NOW)
    k2, dup = spool.enqueue("RAINFALL", payload(idempotency_key="k1", intensity_mm_per_hr=2), NOW)
    assert dup and k1.event_id == k2.event_id
    assert compute_spool_key("RAINFALL", payload()) != compute_spool_key("DRAINAGE", payload())


def test_failure_schedules_retry_and_only_due_records_are_returned(spool):
    rec, _ = spool.enqueue("RAINFALL", payload(), NOW)
    failed = spool.mark_failed(rec.event_id, NOW, "DATABASE_UNAVAILABLE", "down")
    assert failed.state == "FAILED" and failed.attempts == 1
    assert failed.next_retry_at == NOW + timedelta(seconds=2)
    assert spool.due(NOW + timedelta(seconds=1)) == []
    assert [r.event_id for r in spool.due(NOW + timedelta(seconds=2))] == [rec.event_id]


def test_backoff_schedule_is_stored_per_attempt(spool):
    rec, _ = spool.enqueue("RAINFALL", payload(), NOW)
    waits = []
    for _ in range(3):
        r = spool.mark_failed(rec.event_id, NOW, "UPSTREAM_UNAVAILABLE", "x")
        waits.append((r.next_retry_at - NOW).total_seconds())
    assert waits == [2, 4, 8]


def test_processing_errors_go_dead_after_max_attempts_and_are_kept(spool):
    rec, _ = spool.enqueue("RAINFALL", payload(), NOW)
    states = [spool.mark_failed(rec.event_id, NOW, "PROCESSING_ERROR", "bug").state
              for _ in range(3)]
    assert states == ["FAILED", "FAILED", "DEAD"]
    dead = spool.get(rec.event_id)
    assert dead.next_retry_at is None and dead.last_error == "bug"
    assert spool.due(LATER) == []  # dead records are never picked up automatically


def test_outages_never_dead_letter_a_record(spool):
    rec, _ = spool.enqueue("RAINFALL", payload(), NOW)
    for _ in range(20):
        r = spool.mark_failed(rec.event_id, NOW, "DATABASE_UNAVAILABLE", "down")
    assert r.state == "FAILED" and r.attempts == 20
    assert (r.next_retry_at - NOW).total_seconds() == 10  # capped


def test_manual_retry_revives_failed_and_dead_only(spool):
    rec, _ = spool.enqueue("RAINFALL", payload(), NOW)
    with pytest.raises(AppError) as e:
        spool.manual_retry(rec.event_id)  # still PENDING
    assert e.value.status_code == 409
    for _ in range(3):
        spool.mark_failed(rec.event_id, NOW, "PROCESSING_ERROR", "bug")
    revived = spool.manual_retry(rec.event_id)
    assert revived.state == "PENDING" and revived.attempts == 0
    spool.mark_processed(rec.event_id, NOW, "ACCEPTED")
    with pytest.raises(AppError):
        spool.manual_retry(rec.event_id)  # PROCESSED
    with pytest.raises(AppError) as e:
        spool.manual_retry("nope")
    assert e.value.status_code == 404


def test_health_reports_counts_and_oldest_pending_age(spool):
    assert spool.health(NOW)["oldest_pending_age_seconds"] is None
    a, _ = spool.enqueue("RAINFALL", payload(), NOW)
    spool.enqueue("RAINFALL", payload(intensity_mm_per_hr=5), NOW + timedelta(seconds=30))
    b, _ = spool.enqueue("RAINFALL", payload(intensity_mm_per_hr=6), NOW)
    spool.mark_processed(a.event_id, NOW, "ACCEPTED")
    spool.mark_failed(b.event_id, NOW, "DATABASE_UNAVAILABLE", "down")
    h = spool.health(NOW + timedelta(seconds=60))
    assert h["counts"] == {"PENDING": 1, "PROCESSED": 1, "FAILED": 1, "DEAD": 0}
    assert h["oldest_pending_age_seconds"] == 60 and h["backlog"] == 2
    assert h["next_retry_at"] is not None


# ---------------- worker (no database) ----------------
async def test_worker_marks_failure_class_and_stops_batch_on_db_outage(spool):
    calls = []

    async def handler(category, data, event_id):
        calls.append(event_id)
        raise ConnectionRefusedError("db down")

    for i in range(3):
        spool.enqueue("RAINFALL", payload(intensity_mm_per_hr=i + 1), NOW)
    stats = await SpoolWorker(spool, handler).run_once(NOW)
    assert stats == {"processed": 0, "failed": 1, "dead": 0} and len(calls) == 1
    failed = [r for r in spool.list() if r.state == "FAILED"]
    assert failed[0].failure_class == "DATABASE_UNAVAILABLE"


async def test_worker_dead_letters_a_poison_record_but_keeps_the_others_going(spool):
    async def handler(category, data, event_id):
        if data["intensity_mm_per_hr"] == 99:
            raise ValueError("bad record")
        from app.ingestion.service import IngestionResult
        return IngestionResult("ACCEPTED", event_id, category)

    poison, _ = spool.enqueue("RAINFALL", payload(intensity_mm_per_hr=99), NOW)
    good, _ = spool.enqueue("RAINFALL", payload(intensity_mm_per_hr=1), NOW)
    worker = SpoolWorker(spool, handler)
    t = NOW
    for _ in range(3):
        await worker.run_once(t)
        t += timedelta(hours=1)
    assert spool.get(poison.event_id).state == "DEAD"
    assert spool.get(poison.event_id).failure_class == "PROCESSING_ERROR"
    assert spool.get(good.event_id).state == "PROCESSED"


# ---------------- worker with the real database ----------------
async def test_outage_then_recovery_processes_exactly_once(sessions, grid, spool):
    """R8 acceptance: records queue while the DB is down and land exactly once afterwards."""
    real = make_db_handler(sessions, grid)
    db_up = False

    async def handler(category, data, event_id):
        if not db_up:
            raise OperationalError("SELECT 1", {}, ConnectionRefusedError("db down"))
        return await real(category, data, event_id)

    p = payload(grid)
    rec, _ = spool.enqueue("RAINFALL", p, NOW)
    _, dup = spool.enqueue("RAINFALL", p, NOW)  # client retries the POST during the outage
    assert dup
    worker = SpoolWorker(spool, handler)

    await worker.run_once(NOW)
    assert spool.get(rec.event_id).state == "FAILED"
    t = NOW
    for _ in range(4):  # still down: record is retained, never lost, never dead
        t += timedelta(minutes=10)
        await worker.run_once(t)
    assert spool.get(rec.event_id).state == "FAILED"

    db_up = True
    stats = await worker.run_once(t + timedelta(minutes=10))
    assert stats["processed"] == 1
    done = spool.get(rec.event_id)
    assert done.state == "PROCESSED" and done.outcome == "ACCEPTED"
    assert done.failure_class == "STALE_SOURCE_DATA"  # observed in 2026-07-01, processed "now"

    async with sessions() as s:
        assert (await s.execute(select(func.count()).select_from(RainfallObservation))
                ).scalar_one() == 1


async def test_crash_after_commit_does_not_double_process(sessions, grid, spool):
    """Process dies after the DB commit but before the spool is updated: record is replayed."""
    handler = make_db_handler(sessions, grid)
    rec, _ = spool.enqueue("RAINFALL", payload(grid), NOW)
    await handler(Category.RAINFALL, rec.payload, rec.event_id)  # committed, spool not updated
    assert spool.get(rec.event_id).state == "PENDING"

    restarted = Spool(spool.path)  # restart: PENDING records are resumed
    stats = await SpoolWorker(restarted, handler).run_once(NOW)
    assert stats["processed"] == 1
    assert restarted.get(rec.event_id).outcome == "DUPLICATE"
    async with sessions() as s:
        assert (await s.execute(select(func.count()).select_from(RainfallObservation))
                ).scalar_one() == 1
        assert (await s.execute(select(func.count()).select_from(IngestionEvent))).scalar_one() == 1


async def test_invalid_record_is_final_not_retried_forever(sessions, grid, spool):
    handler = make_db_handler(sessions, grid)
    rec, _ = spool.enqueue("RAINFALL", payload(grid, intensity_mm_per_hr=-5), NOW)
    await SpoolWorker(spool, handler).run_once(NOW)
    done = spool.get(rec.event_id)
    assert done.state == "PROCESSED" and done.outcome == "REJECTED"
