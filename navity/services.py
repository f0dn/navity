"""YouTube Music service: typed access to ytmusicapi with caching of raw metadata."""

import logging
import time

from ytmusicapi import YTMusic
from ytmusicapi.models.content.enums import VideoType

from navity.cache import (
    load_album,
    load_audio_playlist,
    load_song,
    save_album,
    save_audio_playlist,
    save_song,
)
from navity.models import Album, AlbumRef, Playlist, SongCredits, SongPlayback, Track
from navity.normalize import normalize

logger = logging.getLogger(__name__)

MUSIC_VIDEO_TYPE_OMV = VideoType.OMV.value
MUSIC_VIDEO_TYPE_ATV = VideoType.ATV.value
MUSIC_VIDEO_TYPE_OFFICIAL_SOURCE_MUSIC = VideoType.OFFICIAL_SOURCE_MUSIC.value

AUDIO_VIDEO_TYPES = frozenset({MUSIC_VIDEO_TYPE_ATV, MUSIC_VIDEO_TYPE_OFFICIAL_SOURCE_MUSIC})

SPEED = 0.5  # seconds between API calls (be nice to YouTube)


def is_music_video(track: Track) -> bool:
    """True when the track points at a music video (e.g. ``MUSIC_VIDEO_TYPE_OMV``)
    instead of an actual audio track (``MUSIC_VIDEO_TYPE_ATV``)."""
    if track.videoType is None:
        return False
    # actual audio tracks (MUSIC_VIDEO_TYPE_ATV / MUSIC_VIDEO_TYPE_OFFICIAL_SOURCE_MUSIC)
    # are saved directly; anything else (e.g. MUSIC_VIDEO_TYPE_OMV) is a music video
    return track.videoType not in AUDIO_VIDEO_TYPES


def _cached(load, save, key: str, fetch):
    """Load a raw cached response, fetching and persisting it on a cache miss.

    The cache is an optimization: a failed write is logged and does not abort the
    sync, since the freshly fetched response is still usable.
    """
    raw = load(key)
    if raw is None:
        time.sleep(SPEED)
        raw = fetch()
        try:
            save(key, raw)
        except OSError as exc:
            logger.warning("Could not write cache entry %s: %s", key, exc)
    return raw


def _collect_related_tracks(items) -> list[Track]:
    candidates: list[Track] = []

    def collect(entries) -> None:
        for item in entries or []:
            if not isinstance(item, dict):
                continue
            if item.get("videoId"):
                candidates.append(Track.model_validate(item))
            collect(item.get("contents"))

    collect(items)
    return candidates


def _prefer_same_artist(candidates: list[Track], omv_artist: str | None) -> list[Track]:
    if not omv_artist:
        return candidates
    artist_key = normalize(omv_artist)
    same_artist = [
        c for c in candidates if normalize(c.artists[0].name if c.artists else None) == artist_key
    ]
    return same_artist or candidates


def _match_candidate(pool: list[Track], omv_title: str | None) -> Track | None:
    if omv_title:
        target = normalize(omv_title)
        for c in pool:
            if c.videoType == MUSIC_VIDEO_TYPE_ATV and normalize(c.title) == target:
                return c
        # no ATV with a matching title — fall back to the official music video of
        # the same song (e.g. the artist's own upload) and treat it as the audio
        for c in pool:
            if c.videoType == MUSIC_VIDEO_TYPE_OMV and normalize(c.title) == target:
                return c
    return next((c for c in pool if c.videoType == MUSIC_VIDEO_TYPE_ATV), None)


class YouTubeMusicService:
    """Typed wrapper around ``ytmusicapi`` with a disk cache for raw metadata responses."""

    def __init__(self) -> None:
        self.yt = YTMusic()

    # ─── playlists (not cached — derived per run) ────────────────────

    def get_playlist(self, playlist_id: str) -> Playlist:
        time.sleep(SPEED)
        return Playlist.model_validate(self.yt.get_playlist(playlist_id, limit=None))

    def get_watch_playlist(self, video_id: str) -> dict:
        time.sleep(SPEED)
        return self.yt.get_watch_playlist(videoId=video_id)

    def get_related_album_ids(self, video_id: str) -> list[str]:
        """Return unique album ids referenced by a song's watch playlist.

        The watch playlist contains the seed song plus YouTube Music's related tracks;
        each track entry carries its exact album reference. Order is preserved so callers
        can deterministically bound how many related albums to follow.
        """
        if not video_id:
            return []
        watch = self.get_watch_playlist(video_id)
        tracks = watch.get("tracks") if isinstance(watch, dict) else None
        if not isinstance(tracks, list):
            return []
        album_ids: list[str] = []
        seen: set[str] = set()
        for item in tracks:
            if not isinstance(item, dict):
                continue
            album = item.get("album")
            if not isinstance(album, dict):
                continue
            album_id = album.get("id")
            if not isinstance(album_id, str) or not album_id or album_id in seen:
                continue
            seen.add(album_id)
            album_ids.append(album_id)
        return album_ids

    # ─── albums (cached raw responses) ───────────────────────────────

    def get_album(self, album_id: str) -> Album:
        raw = _cached(load_album, save_album, album_id, lambda: self.yt.get_album(album_id))
        return Album.model_validate(raw).model_copy(update={"id": album_id})

    def get_audio_playlist(self, audio_playlist_id: str) -> list[Track]:
        """Get the tracks of an audio playlist (``yt.get_playlist``), cached raw response."""
        raw = _cached(
            load_audio_playlist,
            save_audio_playlist,
            audio_playlist_id,
            lambda: self.yt.get_playlist(audio_playlist_id, limit=None),
        )
        tracks: list[Track] = []
        for item in (raw or {}).get("tracks") or []:
            if isinstance(item, dict) and item.get("videoId"):
                tracks.append(Track.model_validate(item))
        return tracks

    def get_album_audio_tracks(self, album: Album | None) -> list[Track]:
        """Return the tracks of an album's audio-only playlist (``audioPlaylistId``).

        The album track list can surface music videos (``MUSIC_VIDEO_TYPE_OMV``) even for
        songs that are not music videos; the audio playlist linked via ``audioPlaylistId``
        only contains actual audio tracks, so album tracks are resolved from there.

        The raw audio playlist response is cached like any other raw metadata response.
        Falls back to the album's own track list when the album has no audio playlist id,
        or when the audio playlist cannot be fetched / is empty.
        """
        if album is None:
            return []
        if not album.audioPlaylistId:
            return list(album.tracks)
        try:
            tracks = self.get_audio_playlist(album.audioPlaylistId)
        except Exception as exc:
            logger.warning(
                "Could not fetch audio playlist %s (%s); using album tracks",
                album.audioPlaylistId,
                exc,
            )
            tracks = []
        return tracks or list(album.tracks)

    # ─── songs (cached raw responses) ─────────────────────────────────

    def get_song_credits(self, browse_id: str) -> SongCredits:
        raw = _cached(
            load_song,
            save_song,
            browse_id,
            lambda: self.yt.get_song_credits(browse_id),
        )
        return SongCredits.model_validate(raw)

    def get_song_by_video_id(self, video_id: str) -> SongPlayback:
        raw = _cached(
            load_song,
            save_song,
            video_id,
            lambda: self.yt.get_song(video_id),
        )
        return SongPlayback.model_validate(raw)

    def get_song(self, song_id: str) -> SongCredits | SongPlayback:
        """Get a song's credits or playback metadata. ``song_id`` is either a credits
        browse id (``MPTC...``) or a YouTube ``videoId``."""
        if song_id.startswith("MPTC"):
            return self.get_song_credits(song_id)
        return self.get_song_by_video_id(song_id)

    def _watch_track(self, video_id: str) -> Track | None:
        """Return the watch-playlist entry for ``video_id`` (which carries its album)."""
        try:
            watch = self.get_watch_playlist(video_id)
        except Exception as exc:
            logger.warning("Could not fetch watch playlist for %s: %s", video_id, exc)
            return None
        tracks = watch.get("tracks") if isinstance(watch, dict) else None
        if not isinstance(tracks, list):
            return None
        for item in tracks:
            if isinstance(item, dict) and item.get("videoId") == video_id:
                try:
                    return Track.model_validate(item)
                except Exception:
                    return None
        return None

    @staticmethod
    def _album_ref_id(track: Track | None) -> str | None:
        if track is None:
            return None
        album = track.album
        if isinstance(album, AlbumRef) and album.id:
            return album.id
        return None

    def _album_from_artist(self, video_id: str) -> Album | None:
        """Fallback: scan the artist's top releases for one containing ``video_id``."""
        playback = self.get_song(video_id)
        details = playback.videoDetails if isinstance(playback, SongPlayback) else None
        channel_id = details.channelId if details else None
        if not channel_id:
            return None
        time.sleep(SPEED)
        try:
            artist = self.yt.get_artist(channel_id)
        except Exception as exc:
            logger.warning("Could not fetch artist %s for song %s: %s", channel_id, video_id, exc)
            return None
        if not isinstance(artist, dict):
            return None
        seen: set[str] = set()
        for section in artist.values():
            if not isinstance(section, dict):
                continue
            for res in section.get("results") or []:
                browse_id = res.get("browseId") if isinstance(res, dict) else None
                if not browse_id or not browse_id.startswith("MPRE") or browse_id in seen:
                    continue
                seen.add(browse_id)
                try:
                    album = self.get_album(browse_id)
                except Exception as exc:
                    logger.debug(
                        "Skipping artist release %s for song %s: %s", browse_id, video_id, exc
                    )
                    continue
                if album is None:
                    continue
                if any((t.videoId or "") == video_id for t in album.tracks or []):
                    return album
        return None

    def get_song_album(self, video_id: str) -> Album | None:
        """Resolve the album a song (YouTube ``videoId``) belongs to.

        The watch playlist entry for a song carries an exact album reference, which is
        much more reliable than scanning the artist's top releases (deep-catalog albums
        are often not listed there). Music videos have no album on their watch entry,
        so their related audio track is resolved first. The artist-release scan remains
        as a fallback when the watch playlist has no usable album reference.
        """
        if not video_id:
            return None

        track = self._watch_track(video_id)
        album_id = self._album_ref_id(track)
        if album_id is None and track is not None and is_music_video(track):
            omv_artist = track.artists[0].name if track.artists else None
            related = self.get_music_video_audio(video_id, track.title, omv_artist)
            if related is not None and related.videoId and related.videoId != video_id:
                album_id = self._album_ref_id(related)
                if album_id is None:
                    album_id = self._album_ref_id(self._watch_track(related.videoId))

        if album_id:
            try:
                return self.get_album(album_id)
            except Exception as exc:
                logger.warning("Could not fetch album %s for song %s: %s", album_id, video_id, exc)

        return self._album_from_artist(video_id)

    # ─── music videos → audio tracks ─────────────────────────────────

    def get_music_video_audio(
        self, video_id: str, omv_title: str | None = None, omv_artist: str | None = None
    ) -> Track | None:
        """Music videos (``MUSIC_VIDEO_TYPE_OMV``) are videos, not audio tracks.
        Whenever we hit one, follow the watch page's related tracks to find the
        actual audio track (``MUSIC_VIDEO_TYPE_ATV``) that belongs to the same song."""
        try:
            watch = self.get_watch_playlist(video_id)
        except Exception as exc:
            logger.warning("Could not fetch watch playlist for %s: %s", video_id, exc)
            return None

        related_id = watch.get("related") if isinstance(watch, dict) else None
        if not related_id:
            return None

        try:
            time.sleep(SPEED)
            sections = self.yt.get_song_related(related_id) or []
        except Exception as exc:
            logger.warning("Could not fetch related tracks for %s: %s", video_id, exc)
            return None

        candidates = _collect_related_tracks(sections)
        pool = _prefer_same_artist(candidates, omv_artist)
        chosen = _match_candidate(pool, omv_title)
        if chosen is None and pool:
            # related tracks are not always parsed with a video type; fall back to the
            # first related track and treat it as the audio track of the music video
            chosen = pool[0]
        if chosen is None:
            return None
        if chosen.videoType != MUSIC_VIDEO_TYPE_ATV:
            chosen = chosen.model_copy(update={"videoType": MUSIC_VIDEO_TYPE_ATV})
        return chosen
