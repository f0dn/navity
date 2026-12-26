"""Tests for the persistent download queue, locking and wake FIFO."""

import json
import os

import pytest

from navity.errors import QueueError, ServiceError
from navity.queue import (
    QueueStore,
    acquire_worker_lock,
    notify_worker,
    open_wake_reader,
    release_worker_lock,
    wait_for_wake,
    worker_is_running,
)


def make_store(tmp_path) -> QueueStore:
    return QueueStore(
        tmp_path / "queue.json",
        lock_path=tmp_path / "queue.lock",
        wake_path=tmp_path / "wake.fifo",
        worker_lock_path=tmp_path / "worker.lock",
    )


def test_add_persists_job_across_store_instances(tmp_path) -> None:
    store = make_store(tmp_path)
    job = store.add_job("https://www.youtube.com/watch?v=s1")
    assert job.status == "queued"
    assert job.attempts == 0
    assert job.created_at
    assert len(job.id) == 12

    reloaded = make_store(tmp_path)
    jobs = reloaded.list_jobs()
    assert [j.id for j in jobs] == [job.id]
    assert jobs[0].url == job.url
    assert reloaded.get_job("missing") is None


def test_add_rejects_empty_url(tmp_path) -> None:
    store = make_store(tmp_path)
    with pytest.raises(QueueError):
        store.add_job("")
    with pytest.raises(QueueError):
        store.add_job("   ")


def test_claim_complete_and_filter(tmp_path) -> None:
    store = make_store(tmp_path)
    first = store.add_job("https://example.com/1")
    second = store.add_job("https://example.com/2")

    claimed = store.claim_next_job()
    assert claimed.id == first.id
    assert claimed.status == "running"
    assert claimed.attempts == 1
    assert claimed.stage == "resolving"
    assert claimed.started_at is not None
    assert store.claim_next_job().id == second.id
    assert store.claim_next_job() is None

    completed = store.complete_job(first.id, title="Album", total_tracks=4)
    assert completed.status == "completed"
    assert completed.stage == "done"
    assert completed.finished_at is not None
    assert completed.title == "Album"
    assert completed.total_tracks == 4

    failed = store.fail_job(second.id, "boom")
    assert failed.status == "failed"
    assert failed.error == "boom"

    assert [j.id for j in store.list_jobs(status="completed")] == [first.id]
    assert [j.id for j in store.list_jobs(status="failed")] == [second.id]
    assert store.status_counts() == {
        "queued": 0,
        "running": 0,
        "completed": 1,
        "failed": 1,
    }


def test_update_job_and_reject_unknown_field(tmp_path) -> None:
    store = make_store(tmp_path)
    job = store.add_job("https://example.com/1")
    updated = store.update_job(job.id, stage="downloading")
    assert updated.stage == "downloading"
    with pytest.raises(QueueError):
        store.update_job(job.id, nope=1)
    with pytest.raises(QueueError):
        store.update_job("missing", stage="x")


def test_remove_rules(tmp_path) -> None:
    store = make_store(tmp_path)
    job = store.add_job("https://example.com/1")
    store.claim_next_job()
    with pytest.raises(QueueError, match="running"):
        store.remove_job(job.id)
    store.fail_job(job.id, "boom")
    removed = store.remove_job(job.id)
    assert removed.id == job.id
    assert store.get_job(job.id) is None
    with pytest.raises(QueueError):
        store.remove_job(job.id)


def test_retry_only_failed_jobs(tmp_path) -> None:
    store = make_store(tmp_path)
    job = store.add_job("https://example.com/1")
    with pytest.raises(QueueError):
        store.retry_job(job.id)
    store.claim_next_job()
    store.fail_job(job.id, "boom")
    retried = store.retry_job(job.id)
    assert retried.status == "queued"
    assert retried.error is None
    assert retried.stage is None
    assert retried.started_at is None
    assert retried.finished_at is None
    with pytest.raises(QueueError):
        store.retry_job("missing")


def test_recover_interrupted_jobs_requeues_then_fails_after_max_attempts(tmp_path) -> None:
    store = make_store(tmp_path)
    job = store.add_job("https://example.com/1")
    store.claim_next_job()
    assert store.recover_interrupted_jobs(max_attempts=3) == 1
    recovered = store.get_job(job.id)
    assert recovered.status == "queued"
    assert recovered.stage == "requeued"

    store.claim_next_job()
    store.update_job(job.id, status="running", attempts=3)
    assert store.recover_interrupted_jobs(max_attempts=3) == 1
    failed = store.get_job(job.id)
    assert failed.status == "failed"
    assert "after 3 attempts" in failed.error
    assert store.recover_interrupted_jobs() == 0


def test_corrupt_or_newer_queue_raises_queue_error(tmp_path) -> None:
    store = make_store(tmp_path)
    store.path.write_text("{not json", encoding="utf-8")
    with pytest.raises(QueueError, match="Could not read queue"):
        store.list_jobs()

    store.path.write_text(
        json.dumps({"version": 999, "jobs": []}),
        encoding="utf-8",
    )
    with pytest.raises(QueueError, match="newer version"):
        store.list_jobs()


def test_wake_fifo_notifies_and_wakes_reader(tmp_path) -> None:
    import time

    fifo = tmp_path / "wake.fifo"
    assert notify_worker(fifo) is False
    fd = open_wake_reader(fifo)
    try:
        assert notify_worker(fifo) is True
        assert os.read(fd, 16) == b"\n"
        # wait_for_wake returns promptly once data has been queued, draining it.
        assert notify_worker(fifo) is True
        started = time.monotonic()
        wait_for_wake(fd, 1.0)
        assert time.monotonic() - started < 0.5
        started = time.monotonic()
        wait_for_wake(fd, 0.05)
        assert time.monotonic() - started >= 0.04
    finally:
        os.close(fd)


def test_store_add_wakes_worker_fifo(tmp_path) -> None:
    store = make_store(tmp_path)
    fd = open_wake_reader(store.wake_path)
    try:
        store.add_job("https://example.com/1")
        wait_for_wake(fd, 1.0)
    finally:
        os.close(fd)


def test_worker_lock_is_singleton(tmp_path) -> None:
    lock_path = tmp_path / "worker.lock"
    assert worker_is_running(lock_path) is False
    fd = acquire_worker_lock(lock_path)
    try:
        assert worker_is_running(lock_path) is True
        with pytest.raises(ServiceError, match="already running"):
            acquire_worker_lock(lock_path)
    finally:
        release_worker_lock(fd)
    assert worker_is_running(lock_path) is False
