"""Storage locations for cached / downloaded / generated YouTube Music metadata."""

import os
from pathlib import Path

# XDG cache home ($XDG_CACHE_HOME, defaulting to ~/.cache), with a `youtubemetadata`
# subdirectory holding all of our artifacts.
CACHE_ROOT = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "youtubemetadata"

RAW_DIR = CACHE_ROOT / "raw"
METADATA_DIR = CACHE_ROOT / "metadata"
ALBUM_DIR = METADATA_DIR / "albums"
SONG_DIR = METADATA_DIR / "songs"
AUDIOPLAYLIST_DIR = METADATA_DIR / "audioplaylists"

# yt-dlp writes the thumbnail next to the audio file, keeping the audio basename
# (e.g. audio.m4a → audio.webp, or audio.jpg if thumbnails are converted).
COVER_EXTENSIONS = (".webp", ".jpg", ".jpeg", ".png")


def find_cover(track_dir: Path) -> Path | None:
    """Return the cover / thumbnail file yt-dlp wrote into ``track_dir``, if any."""
    for ext in COVER_EXTENSIONS:
        candidate = track_dir / f"audio{ext}"
        if candidate.is_file():
            return candidate
    return None
