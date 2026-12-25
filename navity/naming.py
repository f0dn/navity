"""Human-readable, collision-safe library path names.

Folder and file names keep the readable artist / album / track title (sanitized with
``pathvalidate``) and carry a short hash of the YouTube id (or, for artists which have
no id in the resolved entry, of the artist identity) so that sanitization or duplicate
names can never cause two entities to share a path.
"""

import re
from pathlib import Path

from pathvalidate import sanitize_filename

from navity.keys import short_hash

MAX_NAME_LENGTH = 100


def safe_name(name: str | None, *, max_len: int = MAX_NAME_LENGTH) -> str:
    """Sanitize a human-readable file / folder component for all platforms."""
    text = re.sub(r"\s+", " ", (name or "").strip())
    cleaned = sanitize_filename(text, replacement_text=" ", max_len=max_len)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned or cleaned in {".", ".."}:
        return "Unknown"
    return cleaned


def clean_artists(names: list[str] | None) -> list[str]:
    cleaned = [name.strip() for name in (names or []) if name and name.strip()]
    return cleaned or ["Unknown"]


def display_artist(names: list[str] | None) -> str:
    """Join multiple artists for display / folder names; defaults to ``Unknown``."""
    return " / ".join(clean_artists(names))


def artist_folder(album_artists: list[str] | None) -> str:
    display = display_artist(album_artists)
    folder_name = safe_name(display.replace("/", " & "))
    return f"{folder_name} [{short_hash(display)}]"


def album_folder(
    album: str | None,
    *,
    album_id: str | None,
    album_version: str | None,
    album_artist: str,
) -> str:
    name = album or "Unknown"
    if album_version:
        name = f"{name} ({album_version})"
    key = album_id or f"{album_artist}\0{name}"
    return f"{safe_name(name)} [{short_hash(key)}]"


def track_filename(
    title: str | None,
    *,
    video_id: str | None,
    track_number: int | None,
    index: int,
) -> str:
    number = track_number if track_number is not None else index
    key = video_id or f"{number}\0{title or 'Unknown'}"
    return f"{number:02d} {safe_name(title)} [{short_hash(key)}].m4a"


def library_path(
    library_root: str | Path,
    *,
    album_artists: list[str] | None,
    album: str | None,
    album_id: str | None,
    album_version: str | None,
    title: str | None,
    video_id: str | None,
    track_number: int | None,
    index: int,
) -> Path:
    artists = clean_artists(album_artists)
    artist = display_artist(artists)
    return (
        Path(library_root)
        / artist_folder(artists)
        / album_folder(
            album,
            album_id=album_id,
            album_version=album_version,
            album_artist=artist,
        )
        / track_filename(
            title,
            video_id=video_id,
            track_number=track_number,
            index=index,
        )
    )
