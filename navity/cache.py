"""Disk cache for raw YouTube Music metadata responses.

Only what comes back from ``ytmusicapi`` is cached (album, song and audio-playlist
responses). Everything derived from those responses (resolutions, downloads, …) is
kept in memory only and never persisted here.

Cache entries are stored under hashed YouTube ids and written atomically so a crash
cannot leave a partially-written JSON file behind.
"""

import json
import os
import tempfile
from pathlib import Path

from navity.keys import cache_key
from navity.paths import ALBUM_DIR, AUDIOPLAYLIST_DIR, SONG_DIR


def load_raw(path: Path) -> dict | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError, json.JSONDecodeError, UnicodeDecodeError:
        return None
    return data if isinstance(data, dict) else None


def save_raw(path: Path, data: dict) -> None:
    """Atomically write JSON to ``path`` (temp file in the same directory + replace)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _entry_path(directory: Path, key: str) -> Path:
    return directory / f"{cache_key(key)}.json"


def load_album(album_id: str) -> dict | None:
    """Load a cached raw album response (``yt.get_album``), if any."""
    return load_raw(_entry_path(ALBUM_DIR, album_id))


def save_album(album_id: str, album: dict) -> None:
    save_raw(_entry_path(ALBUM_DIR, album_id), album)


def load_song(song_id: str) -> dict | None:
    """Load a cached raw song response (``yt.get_song`` / ``yt.get_song_credits``), if any."""
    return load_raw(_entry_path(SONG_DIR, song_id))


def save_song(song_id: str, song: dict) -> None:
    save_raw(_entry_path(SONG_DIR, song_id), song)


def load_audio_playlist(playlist_id: str) -> dict | None:
    """Load a cached raw audio-playlist response (``yt.get_playlist`` of an album's
    ``audioPlaylistId``), if any."""
    return load_raw(_entry_path(AUDIOPLAYLIST_DIR, playlist_id))


def save_audio_playlist(playlist_id: str, data: dict) -> None:
    save_raw(_entry_path(AUDIOPLAYLIST_DIR, playlist_id), data)
