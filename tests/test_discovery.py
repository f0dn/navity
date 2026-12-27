"""Tests for related-album discovery from the whole library."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from navity import discovery
from navity.errors import DiscoveryError
from navity.queue import QueueStore


def make_store(tmp_path: Path) -> QueueStore:
    return QueueStore(
        tmp_path / "queue.json",
        lock_path=tmp_path / "queue.lock",
        wake_path=tmp_path / "wake.fifo",
        worker_lock_path=tmp_path / "worker.lock",
        config_path=tmp_path / "config.json",
        discovery_path=tmp_path / "discovery.json",
    )


def _tags(*, video_id: str | None, album_id: str | None) -> dict:
    tags = {}
    if video_id is not None:
        tags[discovery._YT_ID_TAG] = [video_id.encode()]
    if album_id is not None:
        tags[discovery._YT_ALBUM_ID_TAG] = [album_id.encode()]
    return tags


def _fake_mp4(tags_by_path: dict[Path, dict]):
    def mp4_file(path):
        return SimpleNamespace(tags=tags_by_path.get(Path(path)))

    return mp4_file


def _write_library(tmp_path: Path, files: dict[Path, dict]) -> Path:
    library = tmp_path / "library"
    for path in files:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"audio")
    return library


class FakeService:
    def __init__(self, related: dict[str, list[str]] | None = None, error=None) -> None:
        self.related = related or {}
        self.error = error
        self.calls: list[str] = []

    def get_related_album_ids(self, video_id: str) -> list[str]:
        self.calls.append(video_id)
        if self.error is not None:
            raise self.error
        return self.related.get(video_id, [])


def test_scan_library_uses_all_tagged_files_and_groups_by_album(tmp_path, monkeypatch) -> None:
    a1 = tmp_path / "library" / "Artist A" / "Album A" / "01.m4a"
    a2 = tmp_path / "library" / "Artist A" / "Album A" / "02.m4a"
    b1 = tmp_path / "library" / "Artist B" / "Album B" / "01.m4a"
    single = tmp_path / "library" / "Track Only.m4a"
    untagged = tmp_path / "library" / "Other" / "keep.m4a"
    files = {
        a1: _tags(video_id="vid_a2", album_id="MPREb_A"),
        a2: _tags(video_id="vid_a1", album_id="MPREb_A"),
        b1: _tags(video_id="vid_b", album_id="MPREb_B"),
        single: _tags(video_id="vid_single", album_id=None),
        untagged: _tags(video_id=None, album_id=None),
    }
    library = _write_library(tmp_path, files)
    monkeypatch.setattr(discovery, "MP4File", _fake_mp4(files))

    scan = discovery.scan_library(library)

    assert scan.album_ids == frozenset({"MPREb_A", "MPREb_B"})
    # One seed per album (deterministic representative track) plus untagged-album tracks.
    assert [(s.key, s.video_id, s.album_id) for s in scan.seeds] == [
        ("MPREb_A", "vid_a1", "MPREb_A"),
        ("MPREb_B", "vid_b", "MPREb_B"),
        ("track:vid_single", "vid_single", None),
    ]


def test_scan_library_handles_missing_directory_and_unreadable_files(tmp_path, monkeypatch) -> None:
    assert discovery.scan_library(tmp_path / "missing").seeds == ()

    bad = tmp_path / "library" / "bad.m4a"
    bad.parent.mkdir(parents=True)
    bad.write_bytes(b"bad")

    def raise_bad(path):
        raise RuntimeError("not an mp4")

    monkeypatch.setattr(discovery, "MP4File", raise_bad)
    assert discovery.scan_library(tmp_path / "library").seeds == ()


def test_select_next_seed_rotates_evenly_and_wraps() -> None:
    seeds = (
        discovery.LibrarySeed("a", "v1", "a"),
        discovery.LibrarySeed("b", "v2", "b"),
        discovery.LibrarySeed("c", "v3", "c"),
    )
    assert discovery.select_next_seed(seeds, None).key == "a"
    assert discovery.select_next_seed(seeds, "a").key == "b"
    assert discovery.select_next_seed(seeds, "b").key == "c"
    assert discovery.select_next_seed(seeds, "c").key == "a"
    assert discovery.select_next_seed(seeds, "missing").key == "a"
    assert discovery.select_next_seed((), "a") is None


def test_discover_enqueues_new_related_albums_and_advances_seed(tmp_path, monkeypatch) -> None:
    lib_a = tmp_path / "library" / "A.m4a"
    lib_b = tmp_path / "library" / "B.m4a"
    files = {
        lib_a: _tags(video_id="vid_a", album_id="MPREb_A"),
        lib_b: _tags(video_id="vid_b", album_id="MPREb_B"),
    }
    library = _write_library(tmp_path, files)
    monkeypatch.setattr(discovery, "MP4File", _fake_mp4(files))
    store = make_store(tmp_path)
    service = FakeService(
        {
            "vid_a": [
                "MPREb_A",
                "MPREb_NEW1",
                "MPREb_NEW2",
                "MPREb_NEW3",
            ],
            "vid_b": ["MPREb_A", "MPREb_B", "MPREb_NEW1", "MPREb_NEW4"],
        }
    )

    first = discovery.discover_from_library(library, store, service, max_albums=2)

    assert first.seed.key == "MPREb_A"
    assert [job.url for job in first.enqueued] == [
        "https://music.youtube.com/browse/MPREb_NEW1",
        "https://music.youtube.com/browse/MPREb_NEW2",
    ]
    state = discovery.load_discovery_state(store.discovery_path)
    assert state.last_seed == "MPREb_A"
    assert state.seen_album_ids == ["MPREb_NEW1", "MPREb_NEW2"]

    second = discovery.discover_from_library(library, store, service, max_albums=2)

    # The next library album is used next (even rotation), and library/seen/queued
    # albums are all filtered out.
    assert second.seed.key == "MPREb_B"
    assert [job.url for job in second.enqueued] == ["https://music.youtube.com/browse/MPREb_NEW4"]
    assert service.calls == ["vid_a", "vid_b"]


def test_discover_skips_albums_already_in_queue(tmp_path, monkeypatch) -> None:
    lib_file = tmp_path / "library" / "A.m4a"
    files = {lib_file: _tags(video_id="vid_a", album_id="MPREb_A")}
    library = _write_library(tmp_path, files)
    monkeypatch.setattr(discovery, "MP4File", _fake_mp4(files))
    store = make_store(tmp_path)
    store.add_job("https://music.youtube.com/browse/MPREb_QUEUED")
    service = FakeService({"vid_a": ["MPREb_QUEUED", "MPREb_NEW"]})

    result = discovery.discover_from_library(library, store, service)

    assert [job.url for job in result.enqueued] == ["https://music.youtube.com/browse/MPREb_NEW"]


def test_discover_returns_empty_when_library_has_no_seeds(tmp_path) -> None:
    class FailService:
        def get_related_album_ids(self, video_id):
            raise AssertionError("service should not be called")

    store = make_store(tmp_path)
    result = discovery.discover_from_library(tmp_path / "empty-library", store, FailService())
    assert result.seed is None
    assert result.enqueued == []
    assert not store.discovery_path.exists()


def test_discover_advances_seed_when_fetch_fails(tmp_path, monkeypatch, caplog) -> None:
    lib_a = tmp_path / "library" / "A.m4a"
    lib_b = tmp_path / "library" / "B.m4a"
    files = {
        lib_a: _tags(video_id="vid_a", album_id="MPREb_A"),
        lib_b: _tags(video_id="vid_b", album_id="MPREb_B"),
    }
    library = _write_library(tmp_path, files)
    monkeypatch.setattr(discovery, "MP4File", _fake_mp4(files))
    store = make_store(tmp_path)
    service = FakeService(error=RuntimeError("network down"))

    result = discovery.discover_from_library(library, store, service)

    assert result.seed.key == "MPREb_A"
    assert result.enqueued == []
    assert discovery.load_discovery_state(store.discovery_path).last_seed == "MPREb_A"
    assert "network down" in caplog.text


def test_discovery_state_rejects_corrupt_and_newer_files(tmp_path) -> None:
    path = tmp_path / "discovery.json"
    path.write_text("{bad", encoding="utf-8")
    with pytest.raises(DiscoveryError, match="Could not read discovery state"):
        discovery.load_discovery_state(path)

    path.write_text(json.dumps({"version": 99}), encoding="utf-8")
    with pytest.raises(DiscoveryError, match="newer version"):
        discovery.load_discovery_state(path)
