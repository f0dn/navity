"""Storage locations for cached / downloaded / generated YouTube Music metadata.

The cache lives in the platform-appropriate user cache directory (via ``platformdirs``)
and is versioned so future layout changes can migrate older caches forward.
"""

import os
from pathlib import Path

from platformdirs import user_cache_dir, user_state_dir

CACHE_SCHEMA_VERSION = 2
CACHE_VERSION_FILE = "version"

# platformdirs uses $XDG_CACHE_HOME on Linux, ~/Library/Caches on macOS, ...
CACHE_ROOT = Path(user_cache_dir("navity"))
CACHE_DIR = CACHE_ROOT / f"v{CACHE_SCHEMA_VERSION}"

# Persistent background queue state (systemd worker + CLI operations). Kept separate
# from the throw-away cache so clearing the cache never loses queued downloads.
STATE_ROOT = Path(os.environ.get("NAVITY_STATE_DIR") or user_state_dir("navity"))
QUEUE_FILE = STATE_ROOT / "queue.json"
QUEUE_LOCK_FILE = STATE_ROOT / "queue.lock"
WORKER_LOCK_FILE = STATE_ROOT / "worker.lock"
WAKE_FIFO = STATE_ROOT / "wake.fifo"
SERVICE_CONFIG_FILE = STATE_ROOT / "config.json"
DISCOVERY_FILE = STATE_ROOT / "discovery.json"

# Pre-platformdirs versions always used the XDG-style location, even on macOS/Windows.
LEGACY_CACHE_ROOT = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "navity"

RAW_DIR = CACHE_DIR / "raw"
METADATA_DIR = CACHE_DIR / "metadata"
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
