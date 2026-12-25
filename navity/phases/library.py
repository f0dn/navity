"""Phase 4 — write the resolved tracks into a Navidrome-compatible library."""

import io
import logging
import shutil
from pathlib import Path
from typing import Any

from mutagen import File as MutagenFile
from mutagen.mp4 import MP4 as MP4Tag, MP4Cover
from PIL import Image, ImageOps

from navity import naming
from navity.keys import cache_key
from navity.migrations import prepare_library
from navity.models import PlaylistResolution, TrackEntry
from navity.paths import RAW_DIR, find_cover
from navity.services import is_music_video

logger = logging.getLogger(__name__)


def _artist_list(entry: TrackEntry) -> list[str]:
    """Individual artists of a track (credits-expanded), fallback to the main artist."""
    artists = entry.artists or ([entry.artist] if entry.artist else [])
    return naming.clean_artists(artists)


def _album_artist_list(entry: TrackEntry, fallback: list[str]) -> list[str]:
    artists = [a.strip() for a in (entry.albumArtist or []) if (a or "").strip()]
    return artists or fallback


def _display_artist(entry: TrackEntry) -> str:
    """Artist folder name from the album artists (falling back to the track artists).

    Multiple artists are joined with ``" / "`` (e.g. ``"Alice / Bob"``); a single
    artist is used as-is.
    """
    artists = _album_artist_list(entry, _artist_list(entry))
    return naming.display_artist(artists)


def _tag_values(entry: TrackEntry) -> dict[str, Any]:
    """Map a resolved track onto simple Navidrome tag names (see mappings.yaml)."""
    artist_list = _artist_list(entry)
    album_artist_list = _album_artist_list(entry, artist_list)
    values: dict[str, Any] = {
        "title": entry.title or "Unknown",
        "artists": artist_list,
        "albumartists": album_artist_list,
        "album": entry.album or "Unknown",
    }
    if entry.trackNumber is not None:
        values["track"] = entry.trackNumber
        values["tracktotal"] = entry.trackTotal or entry.trackNumber
    if entry.year is not None:
        values["releasedate"] = entry.year
    if entry.writtenBy:
        # Navidrome treats WRITER as an alias of COMPOSER
        values["composer"] = "; ".join(entry.writtenBy)
    if entry.producedBy:
        values["producer"] = "; ".join(entry.producedBy)
    if entry.albumVersion:
        values["albumversion"] = entry.albumVersion
    if entry.isExplicit:
        values["explicitstatus"] = 1
    if entry.albumDescription:
        values["comment"] = entry.albumDescription
    if entry.albumId:
        values["yt_album_id"] = entry.albumId
    if entry.videoId:
        values["yt_id"] = entry.videoId
    return values


def _open_mp4(path: Path) -> Any | None:
    try:
        tag = MutagenFile(path)
    except Exception as exc:
        logger.warning("Could not read tags from %s: %s", path, exc)
        return None
    if not isinstance(tag, MP4Tag):
        # Only MP4 (m4a) files can be tagged for now.
        return None
    try:
        if tag.tags is None:
            tag.add_tags()
    except Exception as exc:
        logger.warning("Could not initialize tags on %s: %s", path, exc)
        return None
    return tag


def _apply_tag_values(mp4: Any, values: dict[str, Any]) -> None:
    def set_atom(key: str, value: Any) -> None:
        if value is None:
            return
        mp4[key] = str(value)

    def set_freeform(key: str, value: Any) -> None:
        if value is None:
            return
        if isinstance(value, list):
            mp4[key] = [str(v).encode("utf-8") for v in value]
        else:
            mp4[key] = str(value).encode("utf-8")

    set_atom("\N{COPYRIGHT SIGN}nam", values.get("title"))
    # Only the plural artist tags are kept; drop any singular tags from the source.
    mp4.pop("\N{COPYRIGHT SIGN}ART", None)
    mp4.pop("aART", None)
    set_freeform("----:com.apple.iTunes:artists", values.get("artists") or [])
    set_freeform("----:com.apple.iTunes:albumartists", values.get("albumartists") or [])
    set_atom("\N{COPYRIGHT SIGN}alb", values.get("album"))
    set_atom("\N{COPYRIGHT SIGN}wrt", values.get("composer"))
    set_freeform("----:com.apple.iTunes:producer", values.get("producer"))
    set_freeform("----:com.apple.iTunes:albumversion", values.get("albumversion"))
    set_atom("\N{COPYRIGHT SIGN}day", values.get("releasedate"))
    if values.get("track") is not None and values.get("tracktotal") is not None:
        mp4["trkn"] = [(int(values["track"]), int(values["tracktotal"]))]
    if values.get("explicitstatus") is not None:
        mp4["rtng"] = [int(values["explicitstatus"])]
    set_atom("\N{COPYRIGHT SIGN}cmt", values.get("comment"))
    set_freeform("----:com.apple.iTunes:yt_album_id", values.get("yt_album_id"))
    set_freeform("----:com.apple.iTunes:yt_id", values.get("yt_id"))


def _cover_png(cover: Path | None) -> bytes | None:
    if not cover or not cover.is_file():
        return None
    try:
        with Image.open(cover) as img:
            # Album covers are square — take the middle of the (YouTube video) thumbnail.
            w, h = img.size
            side = min(w, h)
            square = ImageOps.fit(img, (side, side))
            buffer = io.BytesIO()
            square.save(buffer, format="PNG")
            return buffer.getvalue()
    except Exception as exc:
        logger.warning("Could not prepare cover %s: %s", cover, exc)
        return None


def _tag_and_embed(path: Path, values: dict[str, Any], cover: Path | None) -> bool:
    """Write tags and optionally embed cover art in a single open/save pass."""
    tag = _open_mp4(path)
    if tag is None:
        return False
    try:
        _apply_tag_values(tag.tags, values)
        data = _cover_png(cover)
        if data is not None:
            tag.tags["covr"] = [MP4Cover(data, imageformat=MP4Cover.FORMAT_PNG)]
        tag.save()
    except Exception as exc:
        logger.warning("Could not write tags to %s: %s", path, exc)
        return False
    return True


def _write_tags(path: Path, values: dict[str, Any]) -> bool:
    """Write Navidrome-compatible tags into an audio file (MP4 / m4a)."""
    return _tag_and_embed(path, values, None)


def _embed_cover(path: Path, cover: Path | None) -> bool:
    """Embed album art (square) into an MP4 / m4a file. Returns True on success."""
    if not cover or not cover.is_file():
        return False
    data = _cover_png(cover)
    if data is None:
        return False
    tag = _open_mp4(path)
    if tag is None:
        return False
    try:
        tag.tags["covr"] = [MP4Cover(data, imageformat=MP4Cover.FORMAT_PNG)]
        tag.save()
    except Exception as exc:
        logger.warning("Could not embed cover into %s: %s", path, exc)
        return False
    return True


def _entry_library_path(library: Path, entry: TrackEntry) -> Path:
    return naming.library_path(
        library,
        album_artists=_album_artist_list(entry, _artist_list(entry)),
        album=entry.album or "Unknown",
        album_id=entry.albumId,
        album_version=entry.albumVersion,
        title=entry.title or "Unknown",
        video_id=entry.videoId or None,
        track_number=entry.trackNumber,
        index=entry.index,
    )


def phase_library(resolution: PlaylistResolution, library_path: str | Path) -> Path:
    """Write the resolved tracks into a Navidrome-compatible library.

    Creates an ``artist / album / song`` directory structure under ``library_path`` and
    copies + tags the downloaded audio tracks accordingly (Navidrome tag mapping).
    """
    lib = prepare_library(library_path)

    logger.info("")
    logger.info("%s", "=" * 60)
    logger.info("PHASE 4 — Write library  (%d tracks)", len(resolution.tracks))
    logger.info("%s", "=" * 60)

    written = 0
    skipped = 0
    n = len(resolution.tracks)
    for i, entry in enumerate(resolution.tracks, 1):
        if not entry.isAvailable:
            skipped += 1
            logger.info("  [%d/%d] ⏭  %s  (unavailable)", i, n, entry.title)
            continue
        if (entry.isMusicVideo or is_music_video(entry)) and not entry.musicVideoOf:
            # Music video → audio track could not be resolved, nothing to save.
            skipped += 1
            logger.info("  [%d/%d] ⏭  %s  (music video not resolved)", i, n, entry.title)
            continue
        if not entry.videoId:
            skipped += 1
            logger.info("  [%d/%d] ⏭  %s  (no video id)", i, n, entry.title)
            continue
        raw_track_dir = RAW_DIR / cache_key(entry.videoId)
        src_file = raw_track_dir / "audio.m4a"
        if not src_file.is_file():
            skipped += 1
            logger.info("  [%d/%d] ⏭  %s  (not downloaded)", i, n, entry.title)
            continue
        # yt-dlp wrote the pulled album art next to the audio (audio.m4a → audio.webp).
        cover_file = find_cover(raw_track_dir)

        dest = _entry_library_path(lib, entry)
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dest)
        except OSError as exc:
            skipped += 1
            logger.error("  [%d/%d] ✗ %s  %s", i, n, entry.title, exc)
            continue
        _tag_and_embed(dest, _tag_values(entry), cover_file)
        written += 1
        logger.info("  [%d/%d] ✓ %s  (%s)", i, n, entry.title, entry.videoId)

    logger.info(
        "Navidrome library written → %s  (%d track(s), %d skipped)",
        lib,
        written,
        skipped,
    )
    return lib
