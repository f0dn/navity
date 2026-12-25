"""Phase 4 — write a Navidrome-compatible library."""

import io
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image

from navity.keys import cache_key
from navity.models import PlaylistResolution, TrackEntry
from navity.phases import library as library_phase


def _resolution() -> PlaylistResolution:
    return PlaylistResolution(
        playlistId="PLabc",
        playlistTitle="Test",
        totalTracks=1,
        uniqueAlbums=1,
        tracks=[
            TrackEntry(
                index=1,
                videoId="atv1",
                title="Song One",
                artist="Artist One",
                album="Album One",
                albumArtist=["Artist One"],
                trackNumber=1,
                trackTotal=1,
                isAvailable=True,
            )
        ],
    )


def test_phase_library_copies_audio_and_writes_tags(tmp_path: Path) -> None:
    lib = tmp_path / "library"
    raw_root = tmp_path / "raw"
    audio = raw_root / cache_key("atv1") / "audio.m4a"
    audio.parent.mkdir(parents=True)
    audio.write_bytes(b"fake-audio")

    with (
        patch("navity.phases.library.RAW_DIR", raw_root),
        patch("navity.phases.library.MutagenFile") as mock_mutagen,
    ):
        mock_mutagen.return_value = MagicMock()
        result = library_phase.phase_library(_resolution(), lib)

    expected = library_phase._entry_library_path(lib, _resolution().tracks[0])
    assert result == lib
    assert expected.is_file()
    assert expected.read_bytes() == b"fake-audio"
    mock_mutagen.assert_called_once_with(expected)
    assert (lib / ".navity.json").is_file()


def test_phase_library_does_not_clear_existing_library(tmp_path: Path) -> None:
    lib = tmp_path / "library"
    lib.mkdir()
    (lib / "keep.m4a").write_bytes(b"keep")

    with (
        patch("navity.phases.library.RAW_DIR", tmp_path / "raw"),
        patch("navity.phases.library.MutagenFile") as mock_mutagen,
    ):
        mock_mutagen.return_value = MagicMock()
        result = library_phase.phase_library(_resolution(), lib)

    assert result == lib
    assert (lib / "keep.m4a").exists()


def test_phase_library_skips_unavailable_tracks(tmp_path: Path) -> None:
    resolution = _resolution()
    resolution.tracks[0].isAvailable = False
    lib = tmp_path / "library"

    with (
        patch("navity.phases.library.RAW_DIR", tmp_path / "raw"),
        patch("navity.phases.library.MutagenFile") as mock_mutagen,
    ):
        mock_mutagen.return_value = MagicMock()
        result = library_phase.phase_library(resolution, lib)

    assert result == lib
    mock_mutagen.assert_not_called()


def test_phase_library_skips_unresolved_music_videos(tmp_path: Path) -> None:
    resolution = _resolution()
    resolution.tracks[0].isMusicVideo = True
    resolution.tracks[0].musicVideoOf = None
    resolution.tracks[0].videoId = ""
    lib = tmp_path / "library"

    with (
        patch("navity.phases.library.RAW_DIR", tmp_path / "raw"),
        patch("navity.phases.library.MutagenFile") as mock_mutagen,
    ):
        mock_mutagen.return_value = MagicMock()
        result = library_phase.phase_library(resolution, lib)

    assert result == lib
    mock_mutagen.assert_not_called()


def test_phase_library_includes_album_version_in_path(tmp_path: Path) -> None:
    resolution = _resolution()
    resolution.tracks[0].albumVersion = "Deluxe"
    lib = tmp_path / "library"
    raw_root = tmp_path / "raw"
    audio = raw_root / cache_key("atv1") / "audio.m4a"
    audio.parent.mkdir(parents=True)
    audio.write_bytes(b"fake-audio")

    with (
        patch("navity.phases.library.RAW_DIR", raw_root),
        patch("navity.phases.library.MutagenFile") as mock_mutagen,
    ):
        mock_mutagen.return_value = MagicMock()
        result = library_phase.phase_library(resolution, lib)

    expected = library_phase._entry_library_path(lib, resolution.tracks[0])
    assert expected.parent.name.startswith("Album One (Deluxe)")
    assert result == lib
    assert expected.is_file()
    assert expected.read_bytes() == b"fake-audio"


def test_phase_library_disambiguates_same_named_albums_by_album_id(tmp_path: Path) -> None:
    lib = tmp_path / "library"
    raw_root = tmp_path / "raw"
    for vid in ("atv1", "atv2"):
        audio = raw_root / cache_key(vid) / "audio.m4a"
        audio.parent.mkdir(parents=True)
        audio.write_bytes(b"fake-audio")

    resolution = PlaylistResolution(
        playlistId="PLabc",
        playlistTitle="Test",
        totalTracks=2,
        uniqueAlbums=2,
        tracks=[
            TrackEntry(
                index=1,
                videoId="atv1",
                title="Song One",
                artist="Artist One",
                album="Same Album",
                albumId="MPREb_1",
                albumArtist=["Artist One"],
                trackNumber=1,
                trackTotal=1,
                isAvailable=True,
            ),
            TrackEntry(
                index=2,
                videoId="atv2",
                title="Song Two",
                artist="Artist One",
                album="Same Album",
                albumId="MPREb_2",
                albumArtist=["Artist One"],
                trackNumber=1,
                trackTotal=1,
                isAvailable=True,
            ),
        ],
    )

    with (
        patch("navity.phases.library.RAW_DIR", raw_root),
        patch("navity.phases.library.MutagenFile") as mock_mutagen,
    ):
        mock_mutagen.return_value = MagicMock()
        library_phase.phase_library(resolution, lib)

    first = library_phase._entry_library_path(lib, resolution.tracks[0])
    second = library_phase._entry_library_path(lib, resolution.tracks[1])
    assert first != second
    assert first.parent.name.startswith("Same Album") and "[MPREb" not in first.parent.name
    assert first.parent.name != second.parent.name
    assert first.is_file()
    assert second.is_file()


def test_write_tags_sets_navidrome_tags(tmp_path: Path) -> None:
    fake_mp4_class = type("FakeMP4", (), {"save": MagicMock()})
    tag = fake_mp4_class()
    tag.tags = MagicMock()

    with (
        patch("navity.phases.library.MutagenFile", return_value=tag),
        patch("navity.phases.library.MP4Tag", fake_mp4_class),
    ):
        ok = library_phase._write_tags(
            tmp_path / "song.m4a",
            {
                "title": "Song One",
                "artist": "Artist One",
                "artists": ["Artist One"],
                "albumartists": ["Artist One"],
                "track": 1,
                "tracktotal": 12,
                "yt_album_id": "MPREb_123",
                "yt_id": "atv1",
            },
        )

    assert ok is True
    tag.tags.__setitem__.assert_any_call("\N{COPYRIGHT SIGN}nam", "Song One")
    tag.tags.__setitem__.assert_any_call("----:com.apple.iTunes:artists", [b"Artist One"])
    tag.tags.__setitem__.assert_any_call("----:com.apple.iTunes:albumartists", [b"Artist One"])
    assert all(
        call.args[0] not in {"\N{COPYRIGHT SIGN}ART", "aART"}
        for call in tag.tags.__setitem__.call_args_list
    )
    tag.tags.pop.assert_any_call("\N{COPYRIGHT SIGN}ART", None)
    tag.tags.pop.assert_any_call("aART", None)
    tag.tags.__setitem__.assert_any_call("----:com.apple.iTunes:yt_album_id", b"MPREb_123")
    tag.tags.__setitem__.assert_any_call("----:com.apple.iTunes:yt_id", b"atv1")
    tag.tags.__setitem__.assert_any_call("trkn", [(1, 12)])
    tag.save.assert_called_once()


def test_tag_values_map_navidrome_fields() -> None:
    entry = TrackEntry(
        index=1,
        title="Song One",
        artist="Artist One",
        album="Album One",
        albumId="MPREb_123",
        videoId="atv1",
        trackNumber=3,
        trackTotal=12,
        isExplicit=True,
        albumVersion="Deluxe",
        writtenBy=["Writer A"],
        producedBy=["Producer B"],
    )
    values = library_phase._tag_values(entry)
    assert values["title"] == "Song One"
    assert values["artists"] == ["Artist One"]
    assert values["albumartists"] == ["Artist One"]
    assert "artist" not in values
    assert "albumartist" not in values
    assert values["album"] == "Album One"
    assert values["composer"] == "Writer A"
    assert values["producer"] == "Producer B"
    assert values["albumversion"] == "Deluxe"
    assert values["track"] == 3
    assert values["tracktotal"] == 12
    assert values.get("releasedate") is None
    assert values["explicitstatus"] == 1
    assert values.get("comment") is None
    assert values["yt_album_id"] == "MPREb_123"
    assert values["yt_id"] == "atv1"


def test_tag_values_keep_multiple_artists() -> None:
    entry = TrackEntry(
        index=1,
        title="Empire State of Mind",
        artists=["Jay-Z", "Alicia Keys"],
        album="Album One",
        albumArtist=["Jay-Z"],
        trackNumber=1,
        trackTotal=2,
    )
    values = library_phase._tag_values(entry)
    assert values["artists"] == ["Jay-Z", "Alicia Keys"]
    assert values["albumartists"] == ["Jay-Z"]
    assert values["album"] == "Album One"
    assert values["track"] == 1
    assert values["tracktotal"] == 2


def test_display_artist_uses_album_artists_with_fallback() -> None:
    entry = TrackEntry(index=1, artist="Track Artist", artists=["Track Artist"])
    assert library_phase._display_artist(entry) == "Track Artist"
    entry.albumArtist = ["Artist A", "Artist B"]
    assert library_phase._display_artist(entry) == "Artist A / Artist B"


def test_phase_library_embeds_non_webp_cover(tmp_path: Path) -> None:
    lib = tmp_path / "library"
    raw_root = tmp_path / "raw"
    audio = raw_root / cache_key("atv1") / "audio.m4a"
    audio.parent.mkdir(parents=True)
    audio.write_bytes(b"fake-audio")
    Image.new("RGB", (1, 1)).save(raw_root / cache_key("atv1") / "audio.jpg", format="JPEG")

    fake_mp4_class = type("FakeMP4", (), {"save": MagicMock()})
    tag = fake_mp4_class()
    tag.tags = MagicMock()

    with (
        patch("navity.phases.library.RAW_DIR", raw_root),
        patch("navity.phases.library.MutagenFile", return_value=tag),
        patch("navity.phases.library.MP4Tag", fake_mp4_class),
    ):
        library_phase.phase_library(_resolution(), lib)

    assert any(call.args[0] == "covr" for call in tag.tags.__setitem__.call_args_list)


def test_embed_cover_writes_apic(tmp_path: Path) -> None:
    audio = tmp_path / "song.m4a"
    audio.write_bytes(b"fake")
    cover = tmp_path / "art.jpg"
    Image.new("RGB", (1, 1)).save(cover, format="JPEG")

    fake_mp4_class = type("FakeMP4", (), {"save": MagicMock()})
    tag = fake_mp4_class()
    tag.tags = MagicMock()

    with (
        patch("navity.phases.library.MutagenFile", return_value=tag),
        patch("navity.phases.library.MP4Tag", fake_mp4_class),
    ):
        ok = library_phase._embed_cover(audio, cover)

    assert ok is True
    tag.tags.__setitem__.assert_called_once()
    assert tag.tags.__setitem__.call_args.args[0] == "covr"
    tag.save.assert_called_once()


def test_embed_cover_returns_false_without_cover(tmp_path: Path) -> None:
    audio = tmp_path / "song.m4a"
    audio.write_bytes(b"fake")
    assert library_phase._embed_cover(audio, None) is False
    assert library_phase._embed_cover(audio, tmp_path / "missing.webp") is False


def test_artist_list_falls_back_to_primary_artist() -> None:
    assert library_phase._artist_list(TrackEntry(index=1, artist="Solo")) == ["Solo"]
    assert library_phase._artist_list(TrackEntry(index=1)) == ["Unknown"]
    entry = TrackEntry(index=1, artist="Solo", artists=["A", " ", "B"])
    assert library_phase._artist_list(entry) == ["A", "B"]


def test_tag_values_maps_all_optional_fields() -> None:
    entry = TrackEntry(
        index=1,
        title="Title",
        artist="Main",
        artists=["Main", "Guest"],
        album="Album",
        albumArtist=["Main"],
        albumDescription="Description",
        trackNumber=2,
        trackTotal=10,
        year=2024,
        isExplicit=True,
        albumVersion="Deluxe",
        albumId="MPREb_1",
        videoId="v1",
        writtenBy=["Writer"],
        producedBy=["Producer"],
    )
    values = library_phase._tag_values(entry)
    assert values == {
        "title": "Title",
        "artists": ["Main", "Guest"],
        "albumartists": ["Main"],
        "album": "Album",
        "track": 2,
        "tracktotal": 10,
        "releasedate": 2024,
        "composer": "Writer",
        "producer": "Producer",
        "albumversion": "Deluxe",
        "explicitstatus": 1,
        "comment": "Description",
        "yt_album_id": "MPREb_1",
        "yt_id": "v1",
    }


def test_write_tags_returns_false_for_non_mp4(tmp_path: Path) -> None:
    with patch("navity.phases.library.MutagenFile", return_value=MagicMock()):
        assert library_phase._write_tags(tmp_path / "song.m4a", {"title": "x"}) is False


def test_write_tags_returns_false_when_mutagen_raises(tmp_path: Path) -> None:
    with patch("navity.phases.library.MutagenFile", side_effect=RuntimeError("boom")):
        assert library_phase._write_tags(tmp_path / "song.m4a", {"title": "x"}) is False


def test_write_tags_returns_false_when_save_raises(tmp_path: Path) -> None:
    fake_mp4_class = type("FakeMP4", (), {"save": MagicMock(side_effect=RuntimeError("boom"))})
    tag = fake_mp4_class()
    tag.tags = MagicMock()
    with (
        patch("navity.phases.library.MutagenFile", return_value=tag),
        patch("navity.phases.library.MP4Tag", fake_mp4_class),
    ):
        assert library_phase._write_tags(tmp_path / "song.m4a", {"title": "x"}) is False


def test_write_tags_maps_artist_and_album_artist_from_tag_values(tmp_path: Path) -> None:
    fake_mp4_class = type("FakeMP4", (), {"save": MagicMock()})
    tag = fake_mp4_class()
    tag.tags = MagicMock()
    entry = TrackEntry(
        index=1,
        title="Song",
        artist="Main Artist",
        artists=["Main Artist", "Guest"],
        albumArtist=["Main Artist"],
        album="Album",
    )
    with (
        patch("navity.phases.library.MutagenFile", return_value=tag),
        patch("navity.phases.library.MP4Tag", fake_mp4_class),
    ):
        assert library_phase._write_tags(tmp_path / "song.m4a", library_phase._tag_values(entry))
    tag.tags.__setitem__.assert_any_call(
        "----:com.apple.iTunes:artists", [b"Main Artist", b"Guest"]
    )
    tag.tags.__setitem__.assert_any_call("----:com.apple.iTunes:albumartists", [b"Main Artist"])
    assert all(
        call.args[0] not in {"\N{COPYRIGHT SIGN}ART", "aART"}
        for call in tag.tags.__setitem__.call_args_list
    )


def test_embed_cover_center_crops_square_png(tmp_path: Path) -> None:
    audio = tmp_path / "song.m4a"
    audio.write_bytes(b"fake")
    cover = tmp_path / "art.png"
    img = Image.new("RGB", (4, 2), color="red")
    img.putpixel((0, 0), (0, 255, 0))
    img.putpixel((1, 0), (0, 255, 0))
    img.save(cover, format="PNG")

    fake_mp4_class = type("FakeMP4", (), {"save": MagicMock()})
    tag = fake_mp4_class()
    tag.tags = MagicMock()
    with (
        patch("navity.phases.library.MutagenFile", return_value=tag),
        patch("navity.phases.library.MP4Tag", fake_mp4_class),
    ):
        assert library_phase._embed_cover(audio, cover) is True
    saved = bytes(tag.tags.__setitem__.call_args_list[0].args[1][0])
    with Image.open(io.BytesIO(saved)) as out:
        assert out.size == (2, 2)
        assert out.getpixel((0, 0)) == (0, 255, 0)


def test_embed_cover_returns_false_for_corrupt_image(tmp_path: Path) -> None:
    audio = tmp_path / "song.m4a"
    audio.write_bytes(b"fake")
    cover = tmp_path / "art.jpg"
    cover.write_bytes(b"not an image")
    fake_mp4_class = type("FakeMP4", (), {"save": MagicMock()})
    tag = fake_mp4_class()
    tag.tags = MagicMock()
    with (
        patch("navity.phases.library.MutagenFile", return_value=tag),
        patch("navity.phases.library.MP4Tag", fake_mp4_class),
    ):
        assert library_phase._embed_cover(audio, cover) is False


def test_phase_library_skips_missing_download(tmp_path: Path) -> None:
    lib = tmp_path / "library"
    with patch("navity.phases.library.RAW_DIR", tmp_path / "raw"):
        result = library_phase.phase_library(_resolution(), lib)
    assert result == lib
    assert not library_phase._entry_library_path(lib, _resolution().tracks[0]).exists()


def test_phase_library_uses_index_when_no_track_number(tmp_path: Path) -> None:
    lib = tmp_path / "library"
    raw_root = tmp_path / "raw"
    audio = raw_root / cache_key("atv1") / "audio.m4a"
    audio.parent.mkdir(parents=True)
    audio.write_bytes(b"audio")
    resolution = _resolution()
    resolution.tracks[0].trackNumber = None
    resolution.tracks[0].index = 7
    with (
        patch("navity.phases.library.RAW_DIR", raw_root),
        patch("navity.phases.library.MutagenFile", return_value=MagicMock()),
    ):
        library_phase.phase_library(resolution, lib)
    expected = library_phase._entry_library_path(lib, resolution.tracks[0])
    assert expected.is_file()
    assert expected.name.startswith("07 Song One")


def test_phase_library_refuses_old_version_marker(tmp_path: Path) -> None:
    from navity.errors import MigrationError

    lib = tmp_path / "library"
    lib.mkdir()
    (lib / ".navity.json").write_text('{"version": 1}')
    with pytest.raises(MigrationError, match="run `navity-migrate"):
        library_phase.phase_library(_resolution(), lib)


def test_phase_library_does_not_write_marker_into_unmarked_existing_library(
    tmp_path: Path,
) -> None:
    lib = tmp_path / "library"
    lib.mkdir()
    (lib / "keep.m4a").write_bytes(b"keep")
    with patch("navity.phases.library.RAW_DIR", tmp_path / "raw"):
        library_phase.phase_library(_resolution(), lib)
    assert not (lib / ".navity.json").exists()
