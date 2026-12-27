"""Shared pytest fixtures."""

import logging

import pytest


@pytest.fixture(autouse=True)
def _restore_navity_logging():
    logger = logging.getLogger("navity")
    handlers = list(logger.handlers)
    level = logger.level
    propagate = logger.propagate
    yield
    logger.handlers = handlers
    logger.setLevel(level)
    logger.propagate = propagate


@pytest.fixture
def isolated_state(tmp_path, monkeypatch):
    """Point the persistent queue / worker state files at a temporary directory."""
    from navity import paths

    monkeypatch.setattr(paths, "STATE_ROOT", tmp_path)
    monkeypatch.setattr(paths, "QUEUE_FILE", tmp_path / "queue.json")
    monkeypatch.setattr(paths, "QUEUE_LOCK_FILE", tmp_path / "queue.lock")
    monkeypatch.setattr(paths, "WORKER_LOCK_FILE", tmp_path / "worker.lock")
    monkeypatch.setattr(paths, "WAKE_FIFO", tmp_path / "wake.fifo")
    monkeypatch.setattr(paths, "SERVICE_CONFIG_FILE", tmp_path / "config.json")
    monkeypatch.setattr(paths, "DISCOVERY_FILE", tmp_path / "discovery.json")
    return tmp_path
