"""Tests for the background queue worker."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from navity.config import save_config
from navity.discovery import DiscoveryResult, LibrarySeed
from navity.errors import ConfigError, ResolveError, ServiceError
from navity.queue import QueueStore, acquire_worker_lock, release_worker_lock
from navity.worker import execute_job, run_worker


def make_store(tmp_path, *, configure: bool = True) -> QueueStore:
    store = QueueStore(
        tmp_path / "queue.json",
        lock_path=tmp_path / "queue.lock",
        wake_path=tmp_path / "wake.fifo",
        worker_lock_path=tmp_path / "worker.lock",
        config_path=tmp_path / "config.json",
    )
    if configure:
        save_config("/tmp/lib", store.config_path)
    return store


def fake_resolution(title="Album", total=2):
    return SimpleNamespace(
        playlistTitle=title,
        totalTracks=total,
        tracks=[SimpleNamespace(videoId="a"), SimpleNamespace(videoId="b")][:total],
    )


def test_worker_once_processes_all_queued_jobs(tmp_path, monkeypatch) -> None:
    store = make_store(tmp_path)
    first = store.add_job("https://example.com/1")
    second = store.add_job("https://example.com/2")
    calls = []
    resolution = fake_resolution()

    monkeypatch.setattr(
        "navity.worker.resolve.phase_resolve",
        lambda url, progress=None: calls.append(("resolve", url)) or resolution,
    )
    monkeypatch.setattr(
        "navity.worker.download.phase_download",
        lambda res, progress=None: calls.append(("download", res)),
    )
    monkeypatch.setattr(
        "navity.worker.library.phase_library",
        lambda res, lib, progress=None: calls.append(("library", lib)) or Path(lib),
    )

    processed = run_worker(store, once=True)
    assert processed == 2
    assert calls == [
        ("resolve", "https://example.com/1"),
        ("download", resolution),
        ("library", "/tmp/lib"),
        ("resolve", "https://example.com/2"),
        ("download", resolution),
        ("library", "/tmp/lib"),
    ]
    for job_id in (first.id, second.id):
        job = store.get_job(job_id)
        assert job.status == "completed"
        assert job.stage == "done"
        assert job.title == "Album"
        assert job.total_tracks == 2
        assert job.error is None
        assert job.finished_at is not None


def test_worker_once_returns_zero_when_queue_empty(tmp_path) -> None:
    assert run_worker(make_store(tmp_path), once=True) == 0


def test_worker_requires_configured_library(tmp_path, monkeypatch) -> None:
    store = make_store(tmp_path, configure=False)
    store.add_job("https://example.com/1")
    with pytest.raises(ConfigError, match="No library path configured"):
        run_worker(store, once=True)


def test_worker_config_error_does_not_claim_job(tmp_path, monkeypatch) -> None:
    store = make_store(tmp_path)
    job = store.add_job("https://example.com/1")
    calls = 0

    def fail_after_startup(config_path):
        nonlocal calls
        calls += 1
        if calls == 1:
            return "/tmp/lib"
        raise ConfigError("config removed")

    monkeypatch.setattr("navity.worker.configured_library_path", fail_after_startup)
    with pytest.raises(ConfigError, match="config removed"):
        run_worker(store, once=True)
    assert store.get_job(job.id).status == "queued"


def test_worker_reads_updated_library_path_per_job(tmp_path, monkeypatch) -> None:
    store = make_store(tmp_path)
    store.add_job("https://example.com/1")
    resolution = fake_resolution()
    seen = []
    monkeypatch.setattr(
        "navity.worker.resolve.phase_resolve", lambda url, progress=None: resolution
    )
    monkeypatch.setattr("navity.worker.download.phase_download", lambda res, progress=None: None)
    monkeypatch.setattr(
        "navity.worker.library.phase_library",
        lambda res, lib, progress=None: seen.append(lib) or Path(lib),
    )
    save_config("/tmp/new-library", store.config_path)
    run_worker(store, once=True)
    assert seen == ["/tmp/new-library"]


def test_execute_job_records_navity_error(tmp_path, monkeypatch) -> None:
    store = make_store(tmp_path)
    job = store.add_job("https://example.com/1")
    claimed = store.claim_next_job()
    assert claimed.id == job.id

    def fail(url, progress=None):
        raise ResolveError("could not resolve")

    monkeypatch.setattr("navity.worker.resolve.phase_resolve", fail)
    final = execute_job(claimed, store)
    assert final.status == "failed"
    assert final.error == "could not resolve"
    assert final.stage == "failed"
    assert final.finished_at is not None


def test_execute_job_records_unexpected_error(tmp_path, monkeypatch) -> None:
    store = make_store(tmp_path)
    store.add_job("https://example.com/1")
    claimed = store.claim_next_job()

    def boom(url, progress=None):
        raise RuntimeError("boom")

    monkeypatch.setattr("navity.worker.resolve.phase_resolve", boom)
    final = execute_job(claimed, store)
    assert final.status == "failed"
    assert final.error == "Unexpected error: boom"


def test_worker_recovers_interrupted_job_on_start(tmp_path, monkeypatch) -> None:
    store = make_store(tmp_path)
    job = store.add_job("https://example.com/1")
    store.claim_next_job()  # simulate a crash while running
    resolution = fake_resolution()

    monkeypatch.setattr(
        "navity.worker.resolve.phase_resolve", lambda url, progress=None: resolution
    )
    monkeypatch.setattr("navity.worker.download.phase_download", lambda res, progress=None: None)
    monkeypatch.setattr(
        "navity.worker.library.phase_library",
        lambda res, lib, progress=None: Path(lib),
    )

    assert run_worker(store, once=True) == 1
    final = store.get_job(job.id)
    assert final.status == "completed"
    assert final.attempts == 2


def test_worker_rejects_second_instance(tmp_path) -> None:
    store = make_store(tmp_path)
    fd = acquire_worker_lock(store.worker_lock_path)
    try:
        with pytest.raises(ServiceError, match="already running"):
            run_worker(store, once=True)
    finally:
        release_worker_lock(fd)


def test_worker_rejects_non_positive_poll_interval(tmp_path) -> None:
    with pytest.raises(Exception, match="poll interval"):
        run_worker(make_store(tmp_path), poll_interval=0)


def test_worker_discovers_after_queue_drains_when_enabled(tmp_path, monkeypatch) -> None:
    from navity.worker import DISCOVERY_INTERVAL_SECONDS

    store = make_store(tmp_path)
    save_config("/tmp/lib", store.config_path, discover=True)
    resolution = fake_resolution()
    calls = []

    def fake_discover(library_path, queue):
        calls.append(("discover", library_path))
        job = queue.add_job("https://music.youtube.com/browse/MPREb_NEW")
        return DiscoveryResult(seed=LibrarySeed("MPREb_A", "vid_a", "MPREb_A"), enqueued=[job])

    monkeypatch.setattr("navity.worker.discovery.discover_from_library", fake_discover)
    monkeypatch.setattr(
        "navity.worker.resolve.phase_resolve",
        lambda url, progress=None: calls.append(("resolve", url)) or resolution,
    )
    monkeypatch.setattr("navity.worker.download.phase_download", lambda res, progress=None: None)
    monkeypatch.setattr(
        "navity.worker.library.phase_library",
        lambda res, lib, progress=None: calls.append(("library", lib)) or Path(lib),
    )

    assert DISCOVERY_INTERVAL_SECONDS > 0
    processed = run_worker(store, once=True)

    assert processed == 1
    assert calls == [
        ("discover", "/tmp/lib"),
        ("resolve", "https://music.youtube.com/browse/MPREb_NEW"),
        ("library", "/tmp/lib"),
    ]
    jobs = store.list_jobs()
    assert len(jobs) == 1
    assert jobs[0].status == "completed"


def test_worker_does_not_discover_when_disabled(tmp_path, monkeypatch) -> None:
    store = make_store(tmp_path)

    def fail_discovery(library_path, queue):
        raise AssertionError("discovery should not run")

    monkeypatch.setattr("navity.worker.discovery.discover_from_library", fail_discovery)
    assert run_worker(store, once=True) == 0


def test_worker_waits_before_repeating_empty_discovery(tmp_path, monkeypatch) -> None:
    store = make_store(tmp_path)
    save_config("/tmp/lib", store.config_path, discover=True)
    calls = []

    def empty_discovery(library_path, queue):
        calls.append(library_path)
        return DiscoveryResult()

    class StopLoop(Exception):
        pass

    waits = 0

    def stop_after_two_waits(fd, timeout):
        nonlocal waits
        waits += 1
        if waits >= 2:
            raise StopLoop

    monkeypatch.setattr("navity.worker.discovery.discover_from_library", empty_discovery)
    monkeypatch.setattr("navity.worker.wait_for_wake", stop_after_two_waits)

    with pytest.raises(StopLoop):
        run_worker(store, once=False, poll_interval=0.01)

    assert calls == ["/tmp/lib"]


def test_worker_survives_discovery_error(tmp_path, monkeypatch) -> None:
    store = make_store(tmp_path)
    save_config("/tmp/lib", store.config_path, discover=True)

    def broken_discovery(library_path, queue):
        raise RuntimeError("discovery boom")

    monkeypatch.setattr("navity.worker.discovery.discover_from_library", broken_discovery)
    assert run_worker(store, once=True) == 0
