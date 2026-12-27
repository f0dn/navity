"""Background queue worker used by the systemd service (and ``navity worker``)."""

from __future__ import annotations

import logging
import os
import time

from rich.console import Console

from navity import discovery
from navity.config import configured_library_path, load_config
from navity.errors import NavityError, QueueError
from navity.phases import download, library, resolve
from navity.progress import ProgressTracker, make_progress
from navity.queue import (
    Job,
    QueueStore,
    acquire_worker_lock,
    default_store,
    open_wake_reader,
    release_worker_lock,
    wait_for_wake,
)

logger = logging.getLogger(__name__)

# After a discovery pass finds nothing new, try the next library seed after this delay.
DISCOVERY_INTERVAL_SECONDS = 60 * 60


def execute_job(
    job: Job,
    store: QueueStore,
    progress: ProgressTracker | None = None,
    *,
    library_path: str | None = None,
) -> Job:
    """Run resolve, download and library for one claimed job and persist the outcome."""
    tracker = progress or ProgressTracker()
    try:
        target_library = library_path or configured_library_path(store.config_path)
        resolution = resolve.phase_resolve(job.url, progress=tracker)
        store.update_job(
            job.id,
            title=resolution.playlistTitle,
            total_tracks=resolution.totalTracks or len(resolution.tracks),
            stage="downloading",
        )
        download.phase_download(resolution, progress=tracker)
        store.update_job(job.id, stage="writing library")
        lib = library.phase_library(resolution, target_library, progress=tracker)
        final = store.complete_job(
            job.id,
            title=resolution.playlistTitle,
            total_tracks=resolution.totalTracks or len(resolution.tracks),
        )
        logger.info("Job %s: wrote %s", job.id, lib)
        return final
    except NavityError as exc:
        logger.error("Job %s failed: %s", job.id, exc)
        return store.fail_job(job.id, str(exc))
    except Exception as exc:
        logger.exception("Job %s failed unexpectedly: %s", job.id, exc)
        return store.fail_job(job.id, f"Unexpected error: {exc}")


def run_worker(
    store: QueueStore | None = None,
    *,
    once: bool = False,
    poll_interval: float = 2.0,
    show_progress: bool = False,
) -> int:
    """Consume queued jobs forever (or until the queue is empty with ``once``).

    Only one worker may run at a time (enforced by an advisory lock). Jobs that were
    left ``running`` by a previous crash are recovered before processing starts.
    Returns the number of jobs processed (useful with ``once``).
    """
    if poll_interval <= 0:
        raise QueueError("poll interval must be greater than zero")
    queue = store or default_store()
    lock_fd = acquire_worker_lock(queue.worker_lock_path)
    wake_fd: int | None = None
    processed = 0
    try:
        if queue.wake_path is not None:
            wake_fd = open_wake_reader(queue.wake_path)
        recovered = queue.recover_interrupted_jobs()
        if recovered:
            logger.info("Recovered %d interrupted job(s)", recovered)

        # Fail fast when the service has no library configured; the config is also
        # re-read for each job so re-running `navity service install` updates the target.
        configured_library_path(queue.config_path)
        discovery_due = True
        discovery_ran_in_once = False
        discover_enabled = False
        next_discovery_at = 0.0
        while True:
            service_config = load_config(queue.config_path)
            library_path = configured_library_path(queue.config_path)
            now_enabled = bool(service_config and service_config.discover)
            if now_enabled and not discover_enabled:
                discovery_due = True
            discover_enabled = now_enabled

            job = queue.claim_next_job()
            if job is not None:
                processed += 1
                if show_progress:
                    progress = make_progress(Console(stderr=True))
                    tracker = ProgressTracker(progress)
                    with progress:
                        execute_job(job, queue, tracker, library_path=library_path)
                else:
                    execute_job(job, queue, None, library_path=library_path)
                # Re-check discovery once the queue has drained after this job.
                discovery_due = True
                continue

            if discover_enabled and discovery_due and not (once and discovery_ran_in_once):
                if once:
                    discovery_ran_in_once = True
                try:
                    result = discovery.discover_from_library(library_path, queue)
                except Exception as exc:
                    logger.warning("Discovery failed: %s", exc)
                    result = None
                if result is not None and result.enqueued:
                    discovery_due = True
                    continue
                discovery_due = False
                next_discovery_at = time.monotonic() + DISCOVERY_INTERVAL_SECONDS
            elif (
                discover_enabled
                and not discovery_due
                and not once
                and time.monotonic() >= next_discovery_at
            ):
                discovery_due = True
                continue

            if once:
                break
            wait_for_wake(wake_fd, poll_interval)
    finally:
        if wake_fd is not None:
            try:
                os.close(wake_fd)
            except OSError:
                pass
        release_worker_lock(lock_fd)
    return processed
