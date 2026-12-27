"""Related-album discovery based on the complete Navidrome library.

The worker calls :func:`discover_from_library` whenever its queue drains and automatic
discovery is enabled. A pass selects one library seed in round-robin order (so every
album in the whole library is visited evenly over time), asks YouTube Music for albums
related to a track of that seed, and enqueues albums that are neither already in the
library nor previously discovered/queued.
"""

from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from mutagen.mp4 import MP4 as MP4File
from pydantic import BaseModel, Field, ValidationError

from navity.errors import DiscoveryError
from navity.queue import Job, QueueStore
from navity.services import YouTubeMusicService

logger = logging.getLogger(__name__)

DISCOVERY_SCHEMA_VERSION = 1
MAX_ALBUMS_PER_DISCOVERY = 5

_YT_ID_TAG = "----:com.apple.iTunes:yt_id"
_YT_ALBUM_ID_TAG = "----:com.apple.iTunes:yt_album_id"

ALBUM_URL_TEMPLATE = "https://music.youtube.com/browse/{album_id}"


class DiscoveryState(BaseModel):
    version: int = DISCOVERY_SCHEMA_VERSION
    last_seed: str | None = None
    seen_album_ids: list[str] = Field(default_factory=list)


@dataclass(frozen=True)
class LibrarySeed:
    """One track of one library album used as a discovery seed."""

    key: str
    video_id: str
    album_id: str | None = None


@dataclass(frozen=True)
class LibraryScan:
    seeds: tuple[LibrarySeed, ...] = ()
    album_ids: frozenset[str] = frozenset()


@dataclass(frozen=True)
class DiscoveryResult:
    seed: LibrarySeed | None = None
    enqueued: list[Job] = field(default_factory=list)


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def load_discovery_state(path: Path) -> DiscoveryState:
    """Load discovery progress, starting fresh when the state file does not exist."""
    path = Path(path)
    if not path.exists():
        return DiscoveryState()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        state = DiscoveryState.model_validate(raw)
    except (OSError, ValueError, ValidationError) as exc:
        raise DiscoveryError(f"Could not read discovery state {path}: {exc}") from exc
    if state.version > DISCOVERY_SCHEMA_VERSION:
        raise DiscoveryError(
            f"Discovery state at {path} has newer version v{state.version} "
            f"(this Navity supports v{DISCOVERY_SCHEMA_VERSION})"
        )
    state.version = DISCOVERY_SCHEMA_VERSION
    return state


def save_discovery_state(state: DiscoveryState, path: Path) -> None:
    path = Path(path)
    payload = state.model_dump(mode="json")
    payload["seen_album_ids"] = sorted(set(state.seen_album_ids))
    try:
        _atomic_write_json(path, payload)
    except OSError as exc:
        raise DiscoveryError(f"Could not write discovery state {path}: {exc}") from exc


def _decode_tag(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        if not value:
            return None
        value = value[0]
    if value is None:
        return None
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode("utf-8", errors="replace")
    return str(value)


def scan_library(library_path: str | Path) -> LibraryScan:
    """Read all tagged m4a files of the library and build evenly ordered seeds."""
    library = Path(library_path).expanduser()
    if not library.is_dir():
        return LibraryScan()
    try:
        files = sorted(library.rglob("*.m4a"))
    except OSError as exc:
        raise DiscoveryError(f"Could not scan library {library}: {exc}") from exc

    album_ids: set[str] = set()
    seed_video_ids: dict[str, str] = {}
    for path in files:
        if not path.is_file():
            continue
        try:
            audio = MP4File(path)
            tags = audio.tags or {}
            video_id = (_decode_tag(tags.get(_YT_ID_TAG)) or "").strip()
            album_id = (_decode_tag(tags.get(_YT_ALBUM_ID_TAG)) or "").strip()
        except Exception as exc:
            logger.debug("Skipping untagged/unreadable library file %s: %s", path, exc)
            continue
        if not video_id:
            continue
        if album_id:
            album_ids.add(album_id)
            key = album_id
        else:
            key = f"track:{video_id}"
        current = seed_video_ids.get(key)
        if current is None or video_id < current:
            seed_video_ids[key] = video_id

    seeds = tuple(
        LibrarySeed(
            key=key,
            video_id=seed_video_ids[key],
            album_id=None if key.startswith("track:") else key,
        )
        for key in sorted(seed_video_ids)
    )
    return LibraryScan(seeds=seeds, album_ids=frozenset(album_ids))


def select_next_seed(seeds: tuple[LibrarySeed, ...], last_seed: str | None) -> LibrarySeed | None:
    """Pick the next seed after ``last_seed`` in sorted order, wrapping around."""
    if not seeds:
        return None
    if last_seed is not None:
        for seed in seeds:
            if seed.key > last_seed:
                return seed
    return seeds[0]


def _existing_job_urls(store: QueueStore) -> list[str]:
    """URLs of all queue jobs, used for best-effort album-id deduplication."""
    return [job.url for job in store.list_jobs()]


def _url_mentions_album(url: str, album_id: str) -> bool:
    pattern = rf"(?<![A-Za-z0-9_-]){re.escape(album_id)}(?![A-Za-z0-9_-])"
    return re.search(pattern, url) is not None


def discover_from_library(
    library_path: str | Path,
    store: QueueStore,
    service: YouTubeMusicService | None = None,
    *,
    max_albums: int = MAX_ALBUMS_PER_DISCOVERY,
) -> DiscoveryResult:
    """Run one bounded discovery pass from the next seed of the whole library."""
    scan = scan_library(library_path)
    if not scan.seeds:
        return DiscoveryResult()

    state_path = store.discovery_path
    state = load_discovery_state(state_path)
    seed = select_next_seed(scan.seeds, state.last_seed)
    if seed is None:
        return DiscoveryResult()

    state.last_seed = seed.key
    try:
        svc = service or YouTubeMusicService()
        related_album_ids = svc.get_related_album_ids(seed.video_id)
    except Exception as exc:
        logger.warning("Discovery from seed %s failed: %s", seed.key, exc)
        related_album_ids = []

    known_albums = set(state.seen_album_ids) | set(scan.album_ids)
    if seed.album_id:
        known_albums.add(seed.album_id)
    existing_urls = _existing_job_urls(store)

    candidates: list[str] = []
    for album_id in related_album_ids:
        if not album_id or album_id in known_albums:
            continue
        if any(_url_mentions_album(url, album_id) for url in existing_urls):
            continue
        known_albums.add(album_id)
        candidates.append(album_id)
        if len(candidates) >= max_albums:
            break

    enqueued: list[Job] = []
    for album_id in candidates:
        enqueued.append(store.add_job(ALBUM_URL_TEMPLATE.format(album_id=album_id)))
    if candidates:
        state.seen_album_ids = sorted(set(state.seen_album_ids) | set(candidates))

    save_discovery_state(state, state_path)
    if enqueued:
        logger.info("Discovery queued %d album(s) from library seed %s", len(enqueued), seed.key)
    return DiscoveryResult(seed=seed, enqueued=enqueued)
