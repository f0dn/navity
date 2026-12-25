"""Versioned cache and library migrations."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from navity import naming
from navity import migrations
from navity.errors import MigrationError
from navity.keys import cache_key


def test_migrate_cache_moves_legacy_entries_to_hashed_layout(tmp_path: Path) -> None:
    root = tmp_path / "cache"
    albums = root / "metadata" / "albums"
    songs = root / "metadata" / "songs"
    playlists = root / "metadata" / "audioplaylists"
    raw = root / "raw" / "video1"
    for directory in (albums, songs, playlists, raw):
        directory.mkdir(parents=True)
    (albums / "MPREb_1.json").write_text('{"id": "MPREb_1"}')
    (songs / "MPTC1.json").write_text('{"id": "MPTC1"}')
    (playlists / "OLAK1.json").write_text('{"id": "OLAK1"}')
    (raw / "audio.m4a").write_bytes(b"audio")
    (raw / "audio.webp").write_bytes(b"cover")

    assert migrations.migrate_cache(root) == 2

    new_root = root / "v2"
    assert (new_root / "metadata" / "albums" / f"{cache_key('MPREb_1')}.json").is_file()
    assert (new_root / "metadata" / "songs" / f"{cache_key('MPTC1')}.json").is_file()
    assert (new_root / "metadata" / "audioplaylists" / f"{cache_key('OLAK1')}.json").is_file()
    assert (new_root / "raw" / cache_key("video1") / "audio.m4a").read_bytes() == b"audio"
    assert (new_root / "raw" / cache_key("video1") / "audio.webp").read_bytes() == b"cover"
    assert (root / "version").read_text().strip() == "2"
    assert not (root / "metadata").exists()
    assert not (root / "raw").exists()


def test_migrate_cache_is_idempotent(tmp_path: Path) -> None:
    root = tmp_path / "cache"
    (root / "metadata" / "albums").mkdir(parents=True)
    (root / "metadata" / "albums" / "MPREb_1.json").write_text("{}")
    migrations.migrate_cache(root)
    migrations.migrate_cache(root)
    files = list((root / "v2" / "metadata" / "albums").iterdir())
    assert [f.name for f in files] == [f"{cache_key('MPREb_1')}.json"]


def test_migrate_cache_fresh_root_writes_version(tmp_path: Path) -> None:
    root = tmp_path / "fresh"
    assert migrations.migrate_cache(root) == 2
    assert (root / "version").read_text().strip() == "2"
    assert not (root / "v2").exists()


def test_migrate_cache_rejects_newer_version(tmp_path: Path) -> None:
    root = tmp_path / "cache"
    root.mkdir()
    (root / "version").write_text("99\n")
    with pytest.raises(MigrationError, match="newer version v99"):
        migrations.migrate_cache(root)


def test_migrate_cache_moves_pre_platformdirs_location(tmp_path: Path, monkeypatch) -> None:
    from navity import paths

    legacy = tmp_path / "xdg" / "navity"
    old = legacy / "metadata" / "albums"
    old.mkdir(parents=True)
    (old / "MPREb_1.json").write_text('{"id": "MPREb_1"}')
    (legacy / "raw" / "video1").mkdir(parents=True)
    (legacy / "raw" / "video1" / "audio.m4a").write_bytes(b"audio")
    current = tmp_path / "platform" / "navity"
    monkeypatch.setattr(paths, "LEGACY_CACHE_ROOT", legacy)
    monkeypatch.setattr(paths, "CACHE_ROOT", current)

    assert migrations.migrate_cache() == 2

    assert (current / "v2" / "metadata" / "albums" / f"{cache_key('MPREb_1')}.json").is_file()
    assert (current / "v2" / "raw" / cache_key("video1") / "audio.m4a").read_bytes() == b"audio"
    assert (current / "version").read_text().strip() == "2"
    assert not legacy.exists()


def test_migrate_cache_removes_duplicate_legacy_entry(tmp_path: Path) -> None:
    root = tmp_path / "cache"
    old = root / "metadata" / "albums" / "MPREb_1.json"
    old.parent.mkdir(parents=True)
    old.write_text('{"old": true}')
    new = root / "v2" / "metadata" / "albums" / f"{cache_key('MPREb_1')}.json"
    new.parent.mkdir(parents=True)
    new.write_text('{"new": true}')
    migrations.migrate_cache(root)
    assert not old.exists()
    assert json.loads(new.read_text()) == {"new": True}


def _fake_mp4(tags_by_path: dict[Path, dict]):
    def mp4_file(path):
        return SimpleNamespace(tags=tags_by_path.get(Path(path)))

    return mp4_file


def _old_tags(*, title="Old Song", album="Old Album", video_id="atv1", album_id="MPREb_1"):
    return {
        f"{migrations._COPYRIGHT}nam": [title],
        f"{migrations._COPYRIGHT}alb": [album],
        migrations._ARTISTS_TAG: [b"Artist One"],
        migrations._ALBUM_ARTISTS_TAG: [b"Artist One"],
        migrations._ALBUM_VERSION_TAG: [b"Deluxe"],
        migrations._YT_ID_TAG: [video_id.encode()],
        migrations._YT_ALBUM_ID_TAG: [album_id.encode()],
        "trkn": [(3, 10)],
    }


def test_migrate_library_moves_tagged_files_and_leaves_other_music(tmp_path: Path) -> None:
    lib = tmp_path / "library"
    old_file = lib / "Artist_One" / "Old_Album_MPREb_1" / "03_Old_Song.m4a"
    old_file.parent.mkdir(parents=True)
    old_file.write_bytes(b"old-audio")
    other = lib / "Other" / "keep.m4a"
    other.parent.mkdir(parents=True)
    other.write_bytes(b"other-music")

    tags = {old_file: _old_tags()}
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(migrations, "MP4File", _fake_mp4(tags))
        assert migrations.migrate_library(lib) == lib

    expected = naming.library_path(
        lib,
        album_artists=["Artist One"],
        album="Old Album",
        album_id="MPREb_1",
        album_version="Deluxe",
        title="Old Song",
        video_id="atv1",
        track_number=3,
        index=3,
    )
    assert expected.is_file()
    assert expected.read_bytes() == b"old-audio"
    assert not old_file.exists()
    assert not (lib / "Artist_One").exists()
    assert other.read_bytes() == b"other-music"
    marker = json.loads((lib / migrations.LIBRARY_VERSION_FILE).read_text())
    assert marker == {"version": 2}


def test_migrate_library_is_idempotent(tmp_path: Path) -> None:
    lib = tmp_path / "library"
    file = lib / "old.m4a"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"audio")
    tags = {file: _old_tags()}
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(migrations, "MP4File", _fake_mp4(tags))
        migrations.migrate_library(lib)
        moved = list(lib.rglob("*.m4a"))[0]
        migrations.migrate_library(lib)
    assert moved.is_file()
    assert len(list(lib.rglob("*.m4a"))) == 1


def test_migrate_library_identical_destination_removes_old_duplicate(tmp_path: Path) -> None:
    lib = tmp_path / "library"
    old = lib / "old.m4a"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"same")
    tags = {old: _old_tags()}
    expected = naming.library_path(
        lib,
        album_artists=["Artist One"],
        album="Old Album",
        album_id="MPREb_1",
        album_version="Deluxe",
        title="Old Song",
        video_id="atv1",
        track_number=3,
        index=3,
    )
    expected.parent.mkdir(parents=True)
    expected.write_bytes(b"same")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(migrations, "MP4File", _fake_mp4(tags))
        migrations.migrate_library(lib)
    assert not old.exists()
    assert expected.read_bytes() == b"same"


def test_migrate_library_keeps_old_file_when_different_destination_exists(tmp_path: Path) -> None:
    lib = tmp_path / "library"
    old = lib / "old.m4a"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"old")
    tags = {old: _old_tags()}
    expected = naming.library_path(
        lib,
        album_artists=["Artist One"],
        album="Old Album",
        album_id="MPREb_1",
        album_version="Deluxe",
        title="Old Song",
        video_id="atv1",
        track_number=3,
        index=3,
    )
    expected.parent.mkdir(parents=True)
    expected.write_bytes(b"new")
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(migrations, "MP4File", _fake_mp4(tags))
        migrations.migrate_library(lib)
    assert old.exists()
    assert expected.read_bytes() == b"new"


def test_migrate_library_rejects_newer_version(tmp_path: Path) -> None:
    lib = tmp_path / "library"
    lib.mkdir()
    (lib / migrations.LIBRARY_VERSION_FILE).write_text(json.dumps({"version": 99}))
    with pytest.raises(MigrationError, match="newer version v99"):
        migrations.migrate_library(lib)


def test_migrate_library_handles_corrupt_marker(tmp_path: Path) -> None:
    lib = tmp_path / "library"
    lib.mkdir()
    (lib / migrations.LIBRARY_VERSION_FILE).write_text("not json")
    assert migrations.migrate_library(lib) == lib
    marker = json.loads((lib / migrations.LIBRARY_VERSION_FILE).read_text())
    assert marker == {"version": 2}


def test_migrate_library_skips_untagged_and_unreadable_files(tmp_path: Path) -> None:
    lib = tmp_path / "library"
    file = lib / "bad.m4a"
    file.parent.mkdir(parents=True)
    file.write_bytes(b"not mp4")

    def raise_bad(path):
        raise ValueError("bad")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(migrations, "MP4File", raise_bad)
        migrations.migrate_library(lib)
    assert file.exists()


def test_migration_cli_parses_arguments() -> None:
    args = migrations.build_parser().parse_args(
        ["lib1", "lib2", "--skip-cache", "--cache-root", "/c"]
    )
    assert args.libraries == ["lib1", "lib2"]
    assert args.skip_cache is True
    assert args.cache_root == "/c"


def test_migration_cli_migrates_cache_and_libraries(tmp_path: Path, monkeypatch, capsys) -> None:
    calls: list[tuple] = []

    def fake_cache(root):
        calls.append(("cache", root))
        return 2

    def fake_library(path):
        calls.append(("library", path))
        return Path(path)

    monkeypatch.setattr(migrations, "migrate_cache", fake_cache)
    monkeypatch.setattr(migrations, "migrate_library", fake_library)
    lib1 = tmp_path / "lib1"
    lib2 = tmp_path / "lib2"
    migrations.main([str(lib1), str(lib2)])
    assert calls == [("cache", None), ("library", str(lib1)), ("library", str(lib2))]
    out = capsys.readouterr().out
    assert "Cache migrated to v2" in out
    assert out.count("Library migrated →") == 2
    assert str(lib1) in out
    assert str(lib2) in out


def test_migration_cli_can_skip_cache_and_set_root(tmp_path: Path, monkeypatch) -> None:
    calls: list[tuple] = []
    monkeypatch.setattr(
        migrations,
        "migrate_cache",
        lambda root: calls.append(("cache", root)) or 2,
    )
    monkeypatch.setattr(migrations, "migrate_library", lambda path: Path(path))
    migrations.main(["--skip-cache"])
    assert calls == []
    root = tmp_path / "custom"
    migrations.main(["--cache-root", str(root)])
    assert calls == [("cache", root)]


def test_migration_cli_reports_migration_error(monkeypatch) -> None:
    def fail(root):
        raise MigrationError("nope")

    monkeypatch.setattr(migrations, "migrate_cache", fail)
    with pytest.raises(SystemExit) as excinfo:
        migrations.main([])
    assert excinfo.value.code == 1
