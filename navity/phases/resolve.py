"""Phase 1 — resolve a playlist into album-backed song metadata."""

import logging
from dataclasses import dataclass, field
from urllib.parse import urlparse

from navity.errors import InvalidInputError, ResolveError
from navity.models import (
    Album,
    AlbumRef,
    Playlist,
    PlaylistResolution,
    SongCredits,
    Track,
    TrackEntry,
)
from navity.normalize import normalize, normalize_title, split_album_version
from navity.services import YouTubeMusicService, is_music_video
from navity.utils import extract_playlist_id, extract_video_id

logger = logging.getLogger(__name__)

# Backwards-compatible aliases for callers / tests that imported the private helpers.
_split_album_version = split_album_version
_normalize_title = normalize_title


@dataclass
class AlbumFetch:
    albums: dict[str, Album | None] = field(default_factory=dict)
    album_track_lists: dict[str, list[Track]] = field(default_factory=dict)
    album_tracks: dict[str, Track] = field(default_factory=dict)
    track_albums: dict[str, str] = field(default_factory=dict)
    album_zero_based: set[str] = field(default_factory=set)


@dataclass
class ResolvedInput:
    playlist_id: str | None = None
    playlist: Playlist | None = None
    song_video_id: str = ""
    album: Album | None = None
    tracks: list[Track] = field(default_factory=list)
    forced_album_id: str | None = None


def _fetch_albums(svc: YouTubeMusicService, album_ids: set[str]) -> AlbumFetch:
    """Fetch every album of ``album_ids`` (skipping failures) plus their audio tracks."""
    result = AlbumFetch()
    ordered_ids = sorted(album_ids)
    for i, aid in enumerate(ordered_ids, 1):
        try:
            album = svc.get_album(aid)
            result.albums[aid] = album
            artists = ", ".join(a.name or "" for a in album.artists if a.name)
            logger.info(
                "  [%d/%d] %s %s  %s — %s",
                i,
                len(ordered_ids),
                "✓",
                aid,
                album.title or "Unknown",
                artists,
            )
        except Exception as exc:
            result.albums[aid] = None
            logger.error("  [%d/%d] ✗ %s  %s", i, len(ordered_ids), aid, exc)

    for aid, album in sorted(result.albums.items()):
        if album is None:
            continue
        try:
            ats = svc.get_album_audio_tracks(album)
        except Exception as exc:
            logger.warning("  ✗ %s  audio playlist failed, using album tracks: %s", aid, exc)
            ats = list(album.tracks)
        result.album_track_lists[aid] = ats
        for at in ats:
            if at.videoId:
                result.album_tracks[at.videoId] = at
                result.track_albums[at.videoId] = aid

    for aid, ats in sorted(result.album_track_lists.items()):
        album = result.albums.get(aid)
        # Track numbers come from the album's own track list; audio playlist items
        # often carry no track numbers.
        numbers = [
            t.trackNumber for t in (album.tracks if album else []) if t.trackNumber is not None
        ]
        if not numbers:
            numbers = [at.trackNumber for at in ats if at.trackNumber is not None]
        if numbers and min(numbers) == 0:
            result.album_zero_based.add(aid)

    return result


def _resolve_input(svc: YouTubeMusicService, playlist_url: str) -> ResolvedInput:
    resolved = ResolvedInput()
    try:
        playlist_id = extract_playlist_id(playlist_url)
    except ValueError:
        playlist_id = None

    if playlist_id is not None:
        resolved.playlist_id = playlist_id
        try:
            playlist = svc.get_playlist(playlist_id)
        except Exception as exc:
            raise ResolveError(f"Could not fetch playlist {playlist_id}: {exc}") from exc
        resolved.playlist = playlist
        logger.info("resolving playlist: %s (%s)", playlist.title or "Unknown", playlist_id)
        resolved.tracks = playlist.tracks
        return resolved

    # Any other YouTube URL (song / album / bare video): a song resolves to its album.
    song_video_id = extract_video_id(playlist_url) or ""
    resolved.song_video_id = song_video_id
    album: Album | None = None
    if song_video_id:
        try:
            album = svc.get_song_album(song_video_id)
        except Exception as exc:
            logger.warning("Could not resolve album for song %s: %s", song_video_id, exc)
            album = None
    if album is None and not song_video_id:
        # Album-style URL (e.g. /album/MPREb_...) — fetch the album directly.
        album_segment = next(
            (seg for seg in urlparse(playlist_url).path.split("/") if seg.startswith("MPRE")),
            None,
        )
        if album_segment is None:
            raise InvalidInputError(f"Could not understand YouTube URL: {playlist_url}")
        try:
            album = svc.get_album(album_segment)
        except Exception as exc:
            raise ResolveError(f"Could not fetch album {album_segment}: {exc}") from exc
        if album is None:
            raise ResolveError(f"Could not fetch album {album_segment}")

    if album is not None and album.id:
        logger.info("resolving song album: %s (%s)", album.title or "Unknown", album.id)
        resolved.album = album
        resolved.forced_album_id = album.id
        try:
            audio_tracks = svc.get_album_audio_tracks(album) or []
        except Exception as exc:
            logger.warning("Could not fetch audio tracks for album %s: %s", album.id, exc)
            audio_tracks = list(album.tracks)
        resolved.tracks = [t for t in audio_tracks if t and t.videoId]
    else:
        logger.info("resolving song: %s", song_video_id or playlist_url)
        resolved.tracks = [Track(videoId=song_video_id or None, title=song_video_id or "Unknown")]
    return resolved


def _collect_sources(tracks: list[Track], album_ids: set[str], fetched: AlbumFetch) -> list[Track]:
    sources: list[Track] = []
    seen: set[str] = set()
    if not album_ids:
        candidates = tracks
    else:
        candidates = [
            at for aid in sorted(fetched.albums) for at in fetched.album_track_lists.get(aid) or []
        ] + list(tracks)
    for track in candidates:
        if track.videoId and track.videoId not in seen:
            sources.append(track)
            seen.add(track.videoId)
    return sources


def _swap_music_video(
    svc: YouTubeMusicService,
    t: Track,
    track: Track,
    vid: str,
    processed: set[str],
) -> tuple[Track, str, str | None, bool]:
    """Replace a music video with its audio track; return (src, audio_vid, mv_of, skip)."""
    if not is_music_video(track):
        return track, vid, None, False
    related = svc.get_music_video_audio(vid, t.title, t.artists[0].name if t.artists else None)
    if related is None or not related.videoId:
        logger.info("  ♪ music video %s (%s) could not be resolved to an audio track", vid, t.title)
        return track, vid, None, False
    audio_vid = related.videoId
    if audio_vid != vid and audio_vid in processed:
        logger.info("  ⏭  %s  (audio track %s already resolved)", t.title, audio_vid)
        return related, audio_vid, vid, True
    logger.info("  ♪ music video → audio track  %s  %s  →  %s", vid, t.title, audio_vid)
    return related, audio_vid, vid, False


def _track_number_for(
    entry_album: Album | None,
    aid: str | None,
    fetched: AlbumFetch,
    audio_vid: str,
    vid: str | None,
    title: str | None,
) -> int | None:
    if entry_album is None:
        return None
    base = 1 if aid in fetched.album_zero_based else 0
    album_ats = entry_album.tracks or []
    ids = {value for value in (audio_vid, vid) if value}
    for at in album_ats:
        if at.videoId in ids and at.trackNumber is not None:
            return at.trackNumber + base
    if not title:
        return None
    exact_target = normalize(title)
    for at in album_ats:
        if at.trackNumber is not None and normalize(at.title) == exact_target:
            return at.trackNumber + base
    loose_target = normalize_title(title)
    for at in album_ats:
        if at.trackNumber is not None and normalize_title(at.title) == loose_target:
            return at.trackNumber + base
    return None


def _fetch_credits(
    svc: YouTubeMusicService, sid: str, audio_vid: str, idx: int, total: int
) -> SongCredits | None:
    if not sid:
        return None
    try:
        credits = svc.get_song(sid)
    except Exception as exc:
        logger.error("  [%d/%d] ✗ song %s  %s", idx, total, audio_vid, exc)
        return None
    return credits if isinstance(credits, SongCredits) else None


def _build_entry(
    svc: YouTubeMusicService,
    t: Track,
    src: Track,
    audio_vid: str,
    music_video_of: str | None,
    is_music: bool,
    idx: int,
    total: int,
    fetched: AlbumFetch,
) -> TrackEntry:
    vid = t.videoId
    artists = [a.name or "" for a in src.artists]
    artist_names = [a for a in artists if a]
    artist = artist_names[0] if artist_names else "Unknown"

    raw_album = src.album
    album_nm = (
        raw_album.name
        if isinstance(raw_album, AlbumRef)
        else (raw_album if isinstance(raw_album, str) else None)
    )
    album_art = None
    album_description = None
    year = None
    track_tot = None

    aid = fetched.track_albums.get(audio_vid) or fetched.track_albums.get(vid or "")
    if not aid and isinstance(t.album, AlbumRef):
        # Playlist tracks reference their album via an AlbumRef even when the videoId
        # is not part of the fetched album track list (e.g. album-version swaps).
        aid = t.album.id
    entry_album = fetched.albums.get(aid) if aid else None
    if entry_album is not None:
        album_nm = entry_album.title or album_nm
        album_art = [a.name for a in entry_album.artists if a.name] or [artist]
        album_description = entry_album.description
        year = entry_album.year
        track_tot = entry_album.trackCount
    track_no = _track_number_for(entry_album, aid, fetched, audio_vid, vid, src.title)

    sid = src.creditsBrowseId or t.creditsBrowseId or audio_vid or ""
    song_credits = _fetch_credits(svc, sid, audio_vid, idx, total)

    # A track can list a single artist while the song credits list several
    # (e.g. "Empire State of Mind" — Jay-Z + Alicia Keys); prefer the credits then.
    if len(artist_names) <= 1 and song_credits is not None:
        performed = song_credits.performed_by
        credit_names = [n for n in (performed.data if performed else []) if n]
        if len(credit_names) > len(artist_names):
            artist_names = credit_names
            artist = artist_names[0]

    written_by: list[str] = []
    produced_by: list[str] = []
    if song_credits is not None:
        written_by = [
            n for n in (song_credits.written_by.data if song_credits.written_by else []) if n
        ]
        produced_by = [
            n for n in (song_credits.produced_by.data if song_credits.produced_by else []) if n
        ]

    album_version, album_nm = split_album_version(album_nm)

    return TrackEntry(
        index=idx,
        videoId=audio_vid or "",
        title=src.title or t.title or "Unknown",
        artist=artist,
        artists=artist_names,
        album=album_nm or "Unknown",
        albumId=aid or None,
        albumArtist=list(album_art) if album_art else [artist],
        albumDescription=album_description,
        trackNumber=track_no,
        trackTotal=track_tot,
        year=year,
        duration=src.duration or t.duration,
        durationSeconds=src.duration_seconds or t.duration_seconds,
        isExplicit=bool(src.isExplicit or t.isExplicit),
        isAvailable=src.isAvailable or t.isAvailable,
        videoType=src.videoType or t.videoType,
        isMusicVideo=is_music,
        musicVideoOf=music_video_of,
        creditsBrowseId=src.creditsBrowseId or t.creditsBrowseId,
        writtenBy=written_by,
        producedBy=produced_by,
        albumVersion=album_version,
    )


def phase_resolve(
    playlist_url: str, service: YouTubeMusicService | None = None
) -> PlaylistResolution:
    """Collect all albums of a playlist and save every song of every resolved album.

    Every song of every resolved album is part of the resolution — not just the songs the
    playlist happens to feature: a playlist holding 2 songs from 2 albums resolves to all
    songs of both albums (each album is saved in full).

    Music videos encountered along the way are swapped for their actual audio track.
    """
    svc = service or YouTubeMusicService()
    resolved = _resolve_input(svc, playlist_url)
    playlist_id = resolved.playlist_id

    album_ids: set[str] = set()
    if resolved.forced_album_id:
        album_ids = {resolved.forced_album_id}
    else:
        for t in resolved.tracks:
            if isinstance(t.album, AlbumRef) and t.album.id:
                album_ids.add(t.album.id)

    logger.info("")
    logger.info("%s", "=" * 60)
    logger.info("PHASE 1 — Resolve albums  (%d album(s))", len(album_ids))
    logger.info("%s", "=" * 60)

    fetched = _fetch_albums(svc, album_ids)
    logger.info("")
    logger.info("Resolving tracks from albums  (%d album(s))", len(album_ids))

    sources = _collect_sources(resolved.tracks, album_ids, fetched)

    entries: list[TrackEntry] = []
    processed: set[str] = set()
    total = len(sources)

    for idx, t in enumerate(sources, 1):
        vid = t.videoId
        if not vid or vid in processed:
            continue
        processed.add(vid)
        logger.info("  [%d/%d] ✓ %s  (%s)", idx, total, t.title, vid)
        track = fetched.album_tracks.get(vid) or t
        is_music = is_music_video(track)
        src, audio_vid, music_video_of, skipped = _swap_music_video(svc, t, track, vid, processed)
        if skipped:
            continue
        if audio_vid:
            processed.add(audio_vid)
        entries.append(
            _build_entry(
                svc,
                t,
                src,
                audio_vid,
                music_video_of,
                is_music,
                idx,
                total,
                fetched,
            )
        )

    source_title = (
        resolved.playlist.title
        if resolved.playlist is not None
        else (resolved.album.title if resolved.album is not None else None)
    )
    resolution = PlaylistResolution(
        playlistId=playlist_id or resolved.song_video_id or "unknown",
        playlistTitle=source_title or "Unknown",
        totalTracks=len(entries),
        uniqueAlbums=len(album_ids),
        tracks=entries,
    )

    with_no_album = sum(1 for m in resolution.tracks if m.trackNumber is None)
    music_vids = sum(1 for m in resolution.tracks if m.isMusicVideo)
    logger.info("")
    logger.info(
        "Resolved  : %d/%d have track numbers",
        len(resolution.tracks) - with_no_album,
        len(resolution.tracks),
    )
    if with_no_album:
        logger.warning(
            "  ⚠  %d tracks missing album/track# (likely singles, uploads, or unavailable)",
            with_no_album,
        )
    if music_vids:
        logger.info("  ♪  %d track(s) were music videos — swapped for audio tracks", music_vids)

    return resolution
