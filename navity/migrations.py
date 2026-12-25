"""Versioned migrations for the on-disk cache and Navidrome libraries.

Both stores carry a schema version marker:

* cache: ``$CACHE_ROOT/version`` (plain integer), current layout under ``v<version>/``;
* library: ``<library>/.navity.json`` (``{"version": <int>}``).

Older versions are migrated step-by-step (1 -> 2 -> ...) so future layout changes can
add a new migration function without touching existing ones.
"""

import argparse
import json
import logging
import os
import re
import shutil
from pathlib import Path
from typing import Any, Callable

from mutagen.mp4 import MP4 as MP4File
from rich.console import Console

from navity import naming, paths
from navity.errors import MigrationError, NavityError
from navity.keys import cache_key

logger = logging.getLogger(__name__)

LIBRARY_SCHEMA_VERSION = 2
LIBRARY_VERSION_FILE = ".navity.json"

_YT_ID_TAG = "----:com.apple.iTunes:yt_id"
_YT_ALBUM_ID_TAG = "----:com.apple.iTunes:yt_album_id"
_ARTISTS_TAG = "----:com.apple.iTunes:artists"
_ALBUM_ARTISTS_TAG = "----:com.apple.iTunes:albumartists"
_ALBUM_VERSION_TAG = "----:com.apple.iTunes:albumversion"
_COPYRIGHT = "\N{COPYRIGHT SIGN}"


# ─── generic helpers ────────────────────────────────────────────────────


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _read_int_version(path: Path, *, default: int = 1) -> int:
    if not path.exists():
        return default
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError) as exc:
        logger.warning("Could not read version marker %s (%s); assuming v%d", path, exc, default)
        return default


def _read_library_version(path: Path, *, default: int = 1) -> int:
    if not path.exists():
        return default
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return int(data["version"])
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        logger.warning("Could not read library marker %s (%s); assuming v%d", path, exc, default)
        return default


def _remove_empty_dir(path: Path) -> None:
    try:
        path.rmdir()
    except OSError:
        pass


# ─── cache migrations ───────────────────────────────────────────────────


def _migrate_cache_1_to_2(root: Path) -> None:
    """v1: readable ids as file / folder names -> v2: hashed ids under ``v2/``."""
    v2 = root / "v2"
    moved = 0

    for kind in ("albums", "songs", "audioplaylists"):
        old_dir = root / "metadata" / kind
        if not old_dir.is_dir():
            continue
        new_dir = v2 / "metadata" / kind
        for src in sorted(old_dir.iterdir()):
            if not src.is_file() or src.suffix != ".json":
                logger.debug("Skipping unexpected cache entry %s", src)
                continue
            new_dir.mkdir(parents=True, exist_ok=True)
            target = new_dir / f"{cache_key(src.stem)}.json"
            if target.exists():
                src.unlink()
            else:
                shutil.move(str(src), str(target))
            moved += 1

    old_raw = root / "raw"
    if old_raw.is_dir():
        new_raw = v2 / "raw"
        for src in sorted(old_raw.iterdir()):
            if not src.is_dir():
                logger.debug("Skipping unexpected cache entry %s", src)
                continue
            new_raw.mkdir(parents=True, exist_ok=True)
            target = new_raw / cache_key(src.name)
            if target.exists():
                shutil.rmtree(src)
            else:
                shutil.move(str(src), str(target))
            moved += 1

    # Remove now-empty legacy directories (deepest first).
    legacy_dirs = [
        root / "raw",
        root / "metadata" / "albums",
        root / "metadata" / "songs",
        root / "metadata" / "audioplaylists",
        root / "metadata",
    ]
    for directory in sorted(legacy_dirs, key=lambda p: len(p.parts), reverse=True):
        _remove_empty_dir(directory)

    logger.info("Migrated %d cache entr%s to cache v2 layout", moved, "y" if moved == 1 else "ies")


CACHE_MIGRATIONS: dict[int, Callable[[Path], None]] = {
    1: _migrate_cache_1_to_2,
}


def _migrate_legacy_cache_location(cache_root: Path) -> None:
    """Move a pre-platformdirs cache (XDG-style path) into the platform cache root."""
    legacy = paths.LEGACY_CACHE_ROOT
    try:
        if legacy.resolve() == cache_root.resolve():
            return
    except OSError:
        return
    if not legacy.is_dir():
        return
    # Never merge into a cache that already has a schema marker.
    if (cache_root / paths.CACHE_VERSION_FILE).exists():
        return
    try:
        cache_root.mkdir(parents=True, exist_ok=True)
        moved = 0
        for child in sorted(legacy.iterdir()):
            target = cache_root / child.name
            if target.exists():
                logger.warning("Skipping legacy cache entry %s: %s already exists", child, target)
                continue
            shutil.move(str(child), str(target))
            moved += 1
        _remove_empty_dir(legacy)
        if moved:
            logger.info(
                "Moved %d legacy cache entr%s into %s",
                moved,
                "y" if moved == 1 else "ies",
                cache_root,
            )
    except OSError as exc:
        raise MigrationError(
            f"Could not move legacy cache {legacy} to {cache_root}: {exc}"
        ) from exc


def migrate_cache(root: Path | None = None) -> int:
    """Migrate the cache at ``root`` to :data:`navity.paths.CACHE_SCHEMA_VERSION`."""
    cache_root = Path(root) if root is not None else paths.CACHE_ROOT
    try:
        cache_root.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise MigrationError(f"Could not create cache directory {cache_root}: {exc}") from exc
    if root is None:
        _migrate_legacy_cache_location(cache_root)

    marker = cache_root / paths.CACHE_VERSION_FILE
    version = _read_int_version(marker)
    if version > paths.CACHE_SCHEMA_VERSION:
        raise MigrationError(
            f"Cache at {cache_root} has newer version v{version} "
            f"(this Navity supports v{paths.CACHE_SCHEMA_VERSION})"
        )
    while version < paths.CACHE_SCHEMA_VERSION:
        migration = CACHE_MIGRATIONS.get(version)
        if migration is None:
            raise MigrationError(f"No cache migration registered from v{version}")
        try:
            migration(cache_root)
        except MigrationError:
            raise
        except OSError as exc:
            raise MigrationError(
                f"Cache migration v{version} -> v{version + 1} failed: {exc}"
            ) from exc
        version += 1
        try:
            _atomic_write_text(marker, f"{version}\n")
        except OSError as exc:
            raise MigrationError(f"Could not write cache version marker {marker}: {exc}") from exc
    return version


# ─── library migrations ─────────────────────────────────────────────────


def _decode(value: Any) -> str | None:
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


def _decode_list(value: Any) -> list[str]:
    if value is None:
        return []
    items = value if isinstance(value, (list, tuple)) else [value]
    decoded: list[str] = []
    for item in items:
        text = _decode(item)
        if text:
            decoded.append(text)
    return decoded


def _read_mp4_tags(path: Path) -> dict[str, Any] | None:
    try:
        audio = MP4File(path)
    except Exception as exc:
        logger.debug("Skipping unreadable file %s: %s", path, exc)
        return None
    tags = audio.tags
    if tags is None:
        return None

    artists = _decode_list(tags.get(_ARTISTS_TAG))
    album_artists = _decode_list(tags.get(_ALBUM_ARTISTS_TAG))

    track_number: int | None = None
    trkn = tags.get("trkn")
    if trkn:
        try:
            first = trkn[0]
            track_number = int(first[0])
        except IndexError, TypeError, ValueError:
            track_number = None

    return {
        "title": _decode(tags.get(f"{_COPYRIGHT}nam")),
        "album": _decode(tags.get(f"{_COPYRIGHT}alb")),
        "artists": artists,
        "album_artists": album_artists,
        "album_version": _decode(tags.get(_ALBUM_VERSION_TAG)),
        "yt_id": _decode(tags.get(_YT_ID_TAG)),
        "yt_album_id": _decode(tags.get(_YT_ALBUM_ID_TAG)),
        "track": track_number,
    }


def _library_destination(library: Path, src: Path, tags: dict[str, Any]) -> Path:
    title = tags["title"] or src.stem
    track = tags["track"]
    if track is None:
        match = re.match(r"^(\d+)", src.name)
        if match:
            track = int(match.group(1))

    album = tags["album"]
    if not album:
        relative = src.relative_to(library)
        album = relative.parts[-2] if len(relative.parts) >= 2 else None

    album_artists = tags["album_artists"] or tags["artists"]
    if not album_artists:
        relative = src.relative_to(library)
        fallback_artist = relative.parts[0] if len(relative.parts) >= 3 else "Unknown"
        album_artists = [fallback_artist]

    return naming.library_path(
        library,
        album_artists=album_artists,
        album=album,
        album_id=tags["yt_album_id"],
        album_version=tags["album_version"],
        title=title,
        video_id=tags["yt_id"],
        track_number=track,
        index=track or 1,
    )


def _files_identical(first: Path, second: Path) -> bool:
    try:
        if first.stat().st_size != second.stat().st_size:
            return False
        return first.read_bytes() == second.read_bytes()
    except OSError:
        return False


def _cleanup_empty_parents(parents: set[Path], library: Path) -> None:
    for parent in sorted(parents, key=lambda p: len(p.parts), reverse=True):
        current = parent
        while current != library and library in current.parents:
            try:
                current.rmdir()
            except OSError:
                break
            current = current.parent


def _migrate_library_1_to_2(library: Path) -> None:
    """v1: underscore folder names, no id hashes -> v2: sanitized names + id hashes.

    Only files carrying Navity tags (``yt_id`` / ``yt_album_id``) are touched, so
    unrelated music already in the Navidrome library is left alone.
    """
    moved = 0
    parents: set[Path] = set()
    for src in sorted(library.rglob("*.m4a")):
        if not src.is_file():
            continue
        tags = _read_mp4_tags(src)
        if tags is None:
            continue
        if not (tags["yt_id"] or tags["yt_album_id"]):
            continue
        try:
            destination = _library_destination(library, src, tags)
        except Exception as exc:
            logger.warning("Could not migrate %s: %s", src, exc)
            continue
        if destination == src:
            continue
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.exists():
                if _files_identical(src, destination):
                    src.unlink()
                else:
                    logger.warning(
                        "Skipping migration of %s: destination %s already exists",
                        src,
                        destination,
                    )
                    continue
            else:
                shutil.move(str(src), str(destination))
            parents.add(src.parent)
            moved += 1
        except OSError as exc:
            logger.warning("Could not move %s to %s: %s", src, destination, exc)

    _cleanup_empty_parents(parents, library)
    logger.info("Migrated %d library file%s to library v2 layout", moved, "" if moved == 1 else "s")


LIBRARY_MIGRATIONS: dict[int, Callable[[Path], None]] = {
    1: _migrate_library_1_to_2,
}


def prepare_library(library_path: str | Path) -> Path:
    """Prepare a library for writing without migrating old layouts.

    A fresh / empty library gets the current version marker. Libraries already marked
    with an older version must be migrated with the migration script first.
    """
    library = Path(library_path).expanduser()
    try:
        created = not library.exists()
        library.mkdir(parents=True, exist_ok=True)
        marker = library / LIBRARY_VERSION_FILE
        if marker.exists():
            version = _read_library_version(marker)
            if version > LIBRARY_SCHEMA_VERSION:
                raise MigrationError(
                    f"Library at {library} has newer version v{version} "
                    f"(this Navity supports v{LIBRARY_SCHEMA_VERSION})"
                )
            if version < LIBRARY_SCHEMA_VERSION:
                raise MigrationError(
                    f"Library at {library} is v{version}; run `navity-migrate {library}` first"
                )
        elif created or not any(library.iterdir()):
            _atomic_write_text(
                marker, json.dumps({"version": LIBRARY_SCHEMA_VERSION}, indent=2) + "\n"
            )
    except OSError as exc:
        raise MigrationError(f"Could not prepare library directory {library}: {exc}") from exc
    return library


def migrate_library(library_path: str | Path) -> Path:
    """Migrate a Navidrome library to :data:`LIBRARY_SCHEMA_VERSION`."""
    library = Path(library_path).expanduser()
    try:
        library.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise MigrationError(f"Could not create library directory {library}: {exc}") from exc

    marker = library / LIBRARY_VERSION_FILE
    version = _read_library_version(marker)
    if version > LIBRARY_SCHEMA_VERSION:
        raise MigrationError(
            f"Library at {library} has newer version v{version} "
            f"(this Navity supports v{LIBRARY_SCHEMA_VERSION})"
        )
    while version < LIBRARY_SCHEMA_VERSION:
        migration = LIBRARY_MIGRATIONS.get(version)
        if migration is None:
            raise MigrationError(f"No library migration registered from v{version}")
        try:
            migration(library)
        except MigrationError:
            raise
        except OSError as exc:
            raise MigrationError(
                f"Library migration v{version} -> v{version + 1} failed: {exc}"
            ) from exc
        version += 1
        try:
            _atomic_write_text(marker, json.dumps({"version": version}, indent=2) + "\n")
        except OSError as exc:
            raise MigrationError(f"Could not write library marker {marker}: {exc}") from exc
    return library


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="navity-migrate",
        description="Migrate older Navity caches and Navidrome libraries to the current layout.",
    )
    parser.add_argument(
        "libraries",
        nargs="*",
        metavar="LIBRARY",
        help="Navidrome library directory to migrate (may be given multiple times)",
    )
    parser.add_argument(
        "--cache-root",
        metavar="PATH",
        help="cache directory to migrate (defaults to the platform cache directory)",
    )
    parser.add_argument(
        "--skip-cache",
        action="store_true",
        help="do not migrate the metadata/download cache",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="count",
        default=0,
        help="enable debug logging",
    )
    return parser


def main(argv: list[str] | None = None) -> None:
    from navity.log import configure_logging

    args = build_parser().parse_args(argv)
    logger = configure_logging(verbose=args.verbose > 0)
    console = Console()
    try:
        if not args.skip_cache:
            cache_root = Path(args.cache_root).expanduser() if args.cache_root else None
            version = migrate_cache(cache_root)
            console.print(f"Cache migrated to v{version}")
        for library_path in args.libraries:
            path = migrate_library(library_path)
            console.print(f"Library migrated → {path}")
    except NavityError as exc:
        logger.error("Error: %s", exc)
        raise SystemExit(1) from None
    except KeyboardInterrupt:
        logger.error("Cancelled")
        raise SystemExit(130) from None
    except Exception as exc:
        logger.exception("Unexpected error: %s", exc)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
