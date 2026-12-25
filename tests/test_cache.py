"""Tests for the raw YouTube Music metadata disk cache."""

from pathlib import Path

import pytest

from navity import cache
from navity.keys import cache_key


def test_load_raw_returns_none_when_missing(tmp_path: Path) -> None:
    assert cache.load_raw(tmp_path / "missing.json") is None


def test_load_raw_returns_none_for_corrupt_json(tmp_path: Path) -> None:
    broken = tmp_path / "broken.json"
    broken.write_text("{not json")
    assert cache.load_raw(broken) is None
    broken.write_text("[]")
    assert cache.load_raw(broken) is None


def test_save_load_raw_roundtrip(tmp_path: Path) -> None:
    data = {"videoId": "abc", "title": "Song"}
    cache.save_raw(tmp_path / "abc.json", data)
    assert cache.load_raw(tmp_path / "abc.json") == data


def test_load_album_uses_album_dir(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(cache, "ALBUM_DIR", tmp_path)
    cache.save_album("ALB1", {"id": "ALB1"})
    assert cache.load_album("ALB1") == {"id": "ALB1"}


def test_load_song_uses_song_dir(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(cache, "SONG_DIR", tmp_path)
    cache.save_song("S1", {"id": "S1"})
    assert cache.load_song("S1") == {"id": "S1"}


def test_load_audio_playlist_roundtrip(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(cache, "AUDIOPLAYLIST_DIR", tmp_path)
    assert cache.load_audio_playlist("OLAK1") is None
    cache.save_audio_playlist("OLAK1", {"tracks": []})
    assert cache.load_audio_playlist("OLAK1") == {"tracks": []}


def test_save_raw_creates_parent_directories(tmp_path: Path) -> None:
    target = tmp_path / "nested" / "dir" / "data.json"
    cache.save_raw(target, {"a": 1})
    assert target.is_file()
    assert cache.load_raw(target) == {"a": 1}


def test_load_raw_returns_none_on_read_error(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "data.json"
    path.write_text("{}")

    def explode(*args, **kwargs):
        raise OSError("denied")

    monkeypatch.setattr(Path, "read_text", explode)
    assert cache.load_raw(path) is None


def test_album_cache_keys_are_hashed_and_path_safe(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(cache, "ALBUM_DIR", tmp_path)
    evil = "../../outside"
    cache.save_album(evil, {"id": evil})
    stored = list(tmp_path.iterdir())
    assert len(stored) == 1
    assert stored[0].parent == tmp_path
    assert stored[0].name == f"{cache_key(evil)}.json"
    assert cache.load_album(evil) == {"id": evil}
    assert not (tmp_path.parent.parent / "outside.json").exists()


def test_save_raw_is_atomic_on_replace_failure(tmp_path: Path, monkeypatch) -> None:
    target = tmp_path / "data.json"
    target.write_text('{"old": true}')

    def fail_replace(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(cache.os, "replace", fail_replace)
    with pytest.raises(OSError):
        cache.save_raw(target, {"new": True})
    assert target.read_text() == '{"old": true}'
    assert list(tmp_path.iterdir()) == [target]
