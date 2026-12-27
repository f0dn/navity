"""Persistent download queue shared by the CLI and the background worker.

The queue is a single JSON document guarded by an advisory ``flock`` and replaced
atomically on every write.  A FIFO next to the queue lets the CLI wake an idle worker
immediately after enqueuing / retrying a job while the worker still falls back to
polling, so nothing is ever missed if the worker is not running yet.
"""

from __future__ import annotations

import fcntl
import json
import os
import stat
import tempfile
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator, Literal

from pydantic import BaseModel, Field, ValidationError

from navity import paths
from navity.errors import QueueError, ServiceError

QUEUE_SCHEMA_VERSION = 1
MAX_STARTUP_RETRIES = 3

JobStatus = Literal["queued", "running", "completed", "failed"]

STATUS_QUEUED: JobStatus = "queued"
STATUS_RUNNING: JobStatus = "running"
STATUS_COMPLETED: JobStatus = "completed"
STATUS_FAILED: JobStatus = "failed"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Job(BaseModel):
    """One queued download: a YouTube URL waiting for the service to process it."""

    id: str
    url: str
    status: JobStatus = STATUS_QUEUED
    created_at: str = Field(default_factory=_now)
    started_at: str | None = None
    finished_at: str | None = None
    attempts: int = 0
    error: str | None = None
    stage: str | None = None
    title: str | None = None
    total_tracks: int | None = None


class QueueState(BaseModel):
    version: int = QUEUE_SCHEMA_VERSION
    jobs: list[Job] = Field(default_factory=list)


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


@contextmanager
def file_lock(lock_path: Path) -> Iterator[None]:
    """Hold an exclusive advisory lock on ``lock_path``."""
    try:
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as exc:
        raise QueueError(f"Could not open queue lock {lock_path}: {exc}") from exc
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except OSError as exc:
            raise QueueError(f"Could not lock queue {lock_path}: {exc}") from exc
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


# ─── worker wake-up FIFO ────────────────────────────────────────────────


def ensure_wake_fifo(path: Path) -> None:
    """Create the wake FIFO if needed, replacing any non-FIFO file at ``path``."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and not stat.S_ISFIFO(path.stat().st_mode):
            path.unlink()
        if not path.exists():
            os.mkfifo(path, 0o600)
    except FileExistsError:
        pass
    except OSError as exc:
        raise ServiceError(f"Could not create wake pipe {path}: {exc}") from exc


def open_wake_reader(path: Path) -> int:
    """Open the wake FIFO for the worker.

    Opening read/write non-blocking (instead of read-only) keeps a writer reference
    alive for the lifetime of the worker, avoiding an immediate EOF/readable condition
    and allowing the CLI to connect even when the worker is idle.
    """
    ensure_wake_fifo(path)
    try:
        return os.open(path, os.O_RDWR | os.O_NONBLOCK)
    except OSError as exc:
        raise ServiceError(f"Could not open wake pipe {path}: {exc}") from exc


def notify_worker(path: Path | None) -> bool:
    """Best-effort wake of a running worker; returns False when none is listening."""
    if path is None:
        return False
    try:
        fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        os.write(fd, b"\n")
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def wait_for_wake(fd: int | None, timeout: float) -> None:
    """Sleep until the wake FIFO becomes readable or ``timeout`` elapses."""
    import select

    if fd is None:
        import time

        time.sleep(timeout)
        return
    try:
        readable, _, _ = select.select([fd], [], [], timeout)
        if readable:
            while True:
                try:
                    if not os.read(fd, 4096):
                        break
                except BlockingIOError:
                    break
    except OSError, ValueError:
        import time

        time.sleep(timeout)


# ─── worker process lock ────────────────────────────────────────────────


def acquire_worker_lock(lock_path: Path | None = None) -> int:
    """Acquire the singleton worker lock and return its file descriptor."""
    path = lock_path or paths.WORKER_LOCK_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
    except OSError as exc:
        raise ServiceError(f"Could not open worker lock {path}: {exc}") from exc
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        raise ServiceError("Another Navity worker is already running") from None
    return fd


def release_worker_lock(fd: int) -> None:
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        os.close(fd)


def worker_is_running(lock_path: Path | None = None) -> bool:
    """Return True when another process currently holds the worker lock."""
    path = lock_path or paths.WORKER_LOCK_FILE
    try:
        fd = os.open(path, os.O_RDWR)
    except OSError:
        return False
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return True
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    finally:
        os.close(fd)


# ─── persistent store ───────────────────────────────────────────────────


class QueueStore:
    """Read / mutate the persistent download queue."""

    def __init__(
        self,
        path: Path,
        *,
        lock_path: Path | None = None,
        wake_path: Path | None = None,
        worker_lock_path: Path | None = None,
        config_path: Path | None = None,
        discovery_path: Path | None = None,
    ) -> None:
        self.path = Path(path)
        self.lock_path = (
            Path(lock_path) if lock_path is not None else self.path.with_suffix(".lock")
        )
        self.wake_path = Path(wake_path) if wake_path is not None else None
        self.worker_lock_path = (
            Path(worker_lock_path)
            if worker_lock_path is not None
            else self.path.parent / "worker.lock"
        )
        self.config_path = (
            Path(config_path) if config_path is not None else self.path.parent / "config.json"
        )
        self.discovery_path = (
            Path(discovery_path)
            if discovery_path is not None
            else self.path.parent / "discovery.json"
        )

    def _lock(self):
        return file_lock(self.lock_path)

    def _load_unlocked(self) -> QueueState:
        if not self.path.exists():
            return QueueState()
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            state = QueueState.model_validate(raw)
        except (OSError, ValueError, ValidationError) as exc:
            raise QueueError(f"Could not read queue {self.path}: {exc}") from exc
        if state.version > QUEUE_SCHEMA_VERSION:
            raise QueueError(
                f"Queue at {self.path} has newer version v{state.version} "
                f"(this Navity supports v{QUEUE_SCHEMA_VERSION})"
            )
        state.version = QUEUE_SCHEMA_VERSION
        return state

    def _save_unlocked(self, state: QueueState) -> None:
        try:
            _atomic_write_json(self.path, state.model_dump(mode="json"))
        except OSError as exc:
            raise QueueError(f"Could not write queue {self.path}: {exc}") from exc

    def _mutate(self, callback):
        with self._lock():
            state = self._load_unlocked()
            result = callback(state)
            self._save_unlocked(state)
            return result

    def notify(self) -> bool:
        return notify_worker(self.wake_path)

    # ── reads ────────────────────────────────────────────────────────

    def load(self) -> QueueState:
        with self._lock():
            return self._load_unlocked()

    def list_jobs(self, status: str | None = None) -> list[Job]:
        jobs = self.load().jobs
        if status is not None:
            jobs = [job for job in jobs if job.status == status]
        return [job.model_copy(deep=True) for job in jobs]

    def get_job(self, job_id: str) -> Job | None:
        for job in self.load().jobs:
            if job.id == job_id:
                return job.model_copy(deep=True)
        return None

    def status_counts(self) -> dict[str, int]:
        counts = {
            STATUS_QUEUED: 0,
            STATUS_RUNNING: 0,
            STATUS_COMPLETED: 0,
            STATUS_FAILED: 0,
        }
        for job in self.load().jobs:
            counts[job.status] = counts.get(job.status, 0) + 1
        return counts

    # ── mutations ────────────────────────────────────────────────────

    def add_job(self, url: str) -> Job:
        url = (url or "").strip()
        if not url:
            raise QueueError("A YouTube URL is required")

        def add(state: QueueState) -> Job:
            existing = {job.id for job in state.jobs}
            job_id = uuid.uuid4().hex[:12]
            while job_id in existing:
                job_id = uuid.uuid4().hex[:12]
            job = Job(id=job_id, url=url)
            state.jobs.append(job)
            return job

        job = self._mutate(add)
        self.notify()
        return job

    def remove_job(self, job_id: str) -> Job:
        def remove(state: QueueState) -> Job:
            for index, job in enumerate(state.jobs):
                if job.id != job_id:
                    continue
                if job.status == STATUS_RUNNING:
                    raise QueueError(f"Job {job_id} is running; stop the worker before removing it")
                removed = state.jobs.pop(index)
                return removed
            raise QueueError(f"No job with id {job_id}")

        return self._mutate(remove)

    def retry_job(self, job_id: str) -> Job:
        def retry(state: QueueState) -> Job:
            for index, job in enumerate(state.jobs):
                if job.id != job_id:
                    continue
                if job.status != STATUS_FAILED:
                    raise QueueError(
                        f"Job {job_id} is {job.status}; only failed jobs can be retried"
                    )
                updated = job.model_copy(
                    update={
                        "status": STATUS_QUEUED,
                        "error": None,
                        "stage": None,
                        "started_at": None,
                        "finished_at": None,
                    }
                )
                state.jobs[index] = updated
                return updated
            raise QueueError(f"No job with id {job_id}")

        job = self._mutate(retry)
        self.notify()
        return job

    def claim_next_job(self) -> Job | None:
        def claim(state: QueueState) -> Job | None:
            for index, job in enumerate(state.jobs):
                if job.status != STATUS_QUEUED:
                    continue
                updated = job.model_copy(
                    update={
                        "status": STATUS_RUNNING,
                        "started_at": _now(),
                        "finished_at": None,
                        "attempts": job.attempts + 1,
                        "error": None,
                        "stage": "resolving",
                    }
                )
                state.jobs[index] = updated
                return updated
            return None

        return self._mutate(claim)

    def update_job(self, job_id: str, **changes) -> Job:
        allowed = set(Job.model_fields)
        unknown = set(changes) - allowed
        if unknown:
            raise QueueError(f"Unknown job field(s): {', '.join(sorted(unknown))}")

        def update(state: QueueState) -> Job:
            for index, job in enumerate(state.jobs):
                if job.id != job_id:
                    continue
                updated = job.model_copy(update=changes)
                state.jobs[index] = updated
                return updated
            raise QueueError(f"No job with id {job_id}")

        return self._mutate(update)

    def complete_job(
        self,
        job_id: str,
        *,
        title: str | None = None,
        total_tracks: int | None = None,
    ) -> Job:
        changes: dict = {
            "status": STATUS_COMPLETED,
            "stage": "done",
            "finished_at": _now(),
            "error": None,
        }
        if title is not None:
            changes["title"] = title
        if total_tracks is not None:
            changes["total_tracks"] = total_tracks
        return self.update_job(job_id, **changes)

    def fail_job(self, job_id: str, error: str) -> Job:
        return self.update_job(
            job_id,
            status=STATUS_FAILED,
            stage="failed",
            finished_at=_now(),
            error=error,
        )

    def recover_interrupted_jobs(self, *, max_attempts: int = MAX_STARTUP_RETRIES) -> int:
        """Requeue jobs left ``running`` by a crashed/stopped worker.

        Jobs that already reached ``max_attempts`` are marked failed instead of
        retrying forever across repeated service restarts.
        """
        recovered = 0

        def recover(state: QueueState) -> int:
            nonlocal recovered
            for index, job in enumerate(state.jobs):
                if job.status != STATUS_RUNNING:
                    continue
                recovered += 1
                if job.attempts >= max_attempts:
                    updated = job.model_copy(
                        update={
                            "status": STATUS_FAILED,
                            "stage": "failed",
                            "finished_at": _now(),
                            "error": (
                                f"Worker stopped while job was running "
                                f"(after {job.attempts} attempts)"
                            ),
                        }
                    )
                else:
                    updated = job.model_copy(
                        update={
                            "status": STATUS_QUEUED,
                            "stage": "requeued",
                            "started_at": None,
                            "error": None,
                        }
                    )
                state.jobs[index] = updated
            return recovered

        with self._lock():
            state = self._load_unlocked()
            count = recover(state)
            if count:
                self._save_unlocked(state)
        return count


def default_store() -> QueueStore:
    """Queue store at the platform state directory (``NAVITY_STATE_DIR`` overrides)."""
    return QueueStore(
        paths.QUEUE_FILE,
        lock_path=paths.QUEUE_LOCK_FILE,
        wake_path=paths.WAKE_FIFO,
        worker_lock_path=paths.WORKER_LOCK_FILE,
        config_path=paths.SERVICE_CONFIG_FILE,
        discovery_path=paths.DISCOVERY_FILE,
    )
