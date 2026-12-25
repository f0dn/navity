"""Storage path helpers."""

from pathlib import Path

from navity import paths


def test_find_cover_returns_none_when_missing(tmp_path: Path) -> None:
    assert paths.find_cover(tmp_path) is None


def test_find_cover_returns_first_existing_extension(tmp_path: Path) -> None:
    (tmp_path / "audio.png").write_bytes(b"png")
    assert paths.find_cover(tmp_path) == tmp_path / "audio.png"
    (tmp_path / "audio.jpg").write_bytes(b"jpg")
    assert paths.find_cover(tmp_path) == tmp_path / "audio.jpg"
    (tmp_path / "audio.webp").write_bytes(b"webp")
    assert paths.find_cover(tmp_path) == tmp_path / "audio.webp"


def test_find_cover_ignores_directories(tmp_path: Path) -> None:
    (tmp_path / "audio.webp").mkdir()
    assert paths.find_cover(tmp_path) is None
