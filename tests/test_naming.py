"""Human-readable, collision-safe library naming."""

from pathlib import Path

from navity import naming
from navity.keys import short_hash


def test_safe_name_sanitizes_and_falls_back() -> None:
    assert naming.safe_name("Artist One") == "Artist One"
    assert naming.safe_name("AC/DC") == "AC DC"
    assert naming.safe_name("Album: One") == "Album One"
    assert naming.safe_name("  a   b  ") == "a b"
    assert naming.safe_name("CON") == "CON_"
    assert naming.safe_name("..") == "Unknown"
    assert naming.safe_name("") == "Unknown"
    assert naming.safe_name(None) == "Unknown"


def test_safe_name_truncates_long_names() -> None:
    result = naming.safe_name("A" * 500)
    assert len(result) <= naming.MAX_NAME_LENGTH
    assert result


def test_artist_folder_is_readable_and_collision_safe() -> None:
    first = naming.artist_folder(["AC/DC"])
    second = naming.artist_folder(["AC:DC"])
    assert "AC & DC" in first
    assert first.endswith("]")
    assert first != second
    assert short_hash("AC/DC") in first


def test_display_artist_joins_multiple_and_falls_back() -> None:
    assert naming.display_artist(["A", "B"]) == "A / B"
    assert naming.display_artist([" ", ""]) == "Unknown"
    assert naming.display_artist(None) == "Unknown"


def test_album_folder_disambiguates_by_album_id() -> None:
    first = naming.album_folder(
        "Same Album", album_id="MPREb_1", album_version=None, album_artist="Artist"
    )
    second = naming.album_folder(
        "Same Album", album_id="MPREb_2", album_version=None, album_artist="Artist"
    )
    assert first.startswith("Same Album")
    assert "MPREb_1" not in first
    assert first != second
    assert short_hash("MPREb_1") in first


def test_album_folder_handles_version_and_missing_id() -> None:
    versioned = naming.album_folder(
        "Album", album_id="MPREb_1", album_version="Deluxe", album_artist="Artist"
    )
    assert versioned.startswith("Album (Deluxe)")
    without_id = naming.album_folder(
        "Album", album_id=None, album_version=None, album_artist="Artist"
    )
    assert "Album" in without_id


def test_track_filename_readable_and_collision_safe() -> None:
    first = naming.track_filename("Song One", video_id="v1", track_number=1, index=1)
    second = naming.track_filename("Song One", video_id="v2", track_number=1, index=1)
    assert first.startswith("01 Song One")
    assert first.endswith(".m4a")
    assert "v1" not in first
    assert first != second
    assert short_hash("v1") in first
    fallback = naming.track_filename(None, video_id=None, track_number=None, index=7)
    assert fallback.startswith("07 Unknown")


def test_library_path_builds_artist_album_track_hierarchy(tmp_path: Path) -> None:
    path = naming.library_path(
        tmp_path,
        album_artists=["Artist A", "Artist B"],
        album="Album",
        album_id="MPREb_1",
        album_version=None,
        title="Song",
        video_id="v1",
        track_number=2,
        index=1,
    )
    assert path.parent.parent.parent == tmp_path
    assert path.parent.parent.name.startswith("Artist A & Artist B")
    assert path.parent.name.startswith("Album")
    assert path.name.startswith("02 Song")
    assert path.suffix == ".m4a"
