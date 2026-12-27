"""Tests for the YouTube Music service helpers."""

from unittest.mock import patch

from navity import cache
from navity.models import (
    Album,
    CreditSection,
    Playlist,
    SongCredits,
    SongPlayback,
    Track,
)
from navity.services import YouTubeMusicService, is_music_video


def _song_playback(channel_id: str | None) -> SongPlayback:
    return SongPlayback.model_validate(
        {
            "videoDetails": {"videoId": "v1", "channelId": channel_id, "author": "Artist"},
        }
    )


def _watch_playlist(
    video_id: str = "v1",
    *,
    album_id: str | None = None,
    video_id_in_list: str | None = None,
    video_type: str = "MUSIC_VIDEO_TYPE_ATV",
) -> dict:
    track: dict = {
        "videoId": video_id_in_list if video_id_in_list is not None else video_id,
        "title": "Song",
        "videoType": video_type,
        "artists": [{"name": "Artist"}],
    }
    if album_id is not None:
        track["album"] = {"name": "Album One", "id": album_id}
    return {"tracks": [track]}


def _album_one() -> Album:
    return Album.model_validate(
        {
            "title": "Album One",
            "type": "Album",
            "year": "2009",
            "trackCount": 2,
            "duration": "8:00",
            "duration_seconds": 480,
            "audioPlaylistId": "OLAK5uy_abc",
            "artists": [{"name": "Jay-Z", "id": "UCjayz"}],
            "tracks": [
                {
                    "videoId": "esom",
                    "title": "Empire State of Mind",
                    "artists": [{"name": "Jay-Z", "id": "UCjayz"}],
                    "album": {"name": "Album One", "id": "MPREb_123"},
                    "duration": "4:00",
                    "duration_seconds": 240,
                    "trackNumber": 1,
                    "isAvailable": True,
                    "isExplicit": False,
                    "videoType": "MUSIC_VIDEO_TYPE_ATV",
                    "creditsBrowseId": "MPTCesom",
                },
            ],
        }
    )


def test_get_song_album_uses_watch_playlist_album_reference() -> None:
    svc = YouTubeMusicService()
    album = _album_one()
    with (
        patch.object(
            svc,
            "get_watch_playlist",
            return_value=_watch_playlist("esom", album_id="MPREb_123"),
        ) as mock_watch,
        patch.object(svc, "get_album", return_value=album) as mock_album,
        patch.object(svc, "get_song") as mock_song,
        patch.object(svc.yt, "get_artist") as mock_artist,
    ):
        assert svc.get_song_album("esom") == album
    mock_watch.assert_called_once_with("esom")
    mock_album.assert_called_once_with("MPREb_123")
    # The watch playlist album reference avoids the slow/unreliable artist scan.
    mock_song.assert_not_called()
    mock_artist.assert_not_called()


def test_get_song_album_only_accepts_the_requested_watch_track() -> None:
    svc = YouTubeMusicService()
    album = _album_one()
    watch = {
        "tracks": [
            {"videoId": "other", "album": {"name": "Wrong", "id": "MPREb_wrong"}},
            {
                "videoId": "esom",
                "title": "Empire State of Mind",
                "videoType": "MUSIC_VIDEO_TYPE_ATV",
                "album": {"name": "Album One", "id": "MPREb_123"},
            },
        ]
    }
    with (
        patch.object(svc, "get_watch_playlist", return_value=watch),
        patch.object(svc, "get_album", return_value=album) as mock_album,
    ):
        assert svc.get_song_album("esom") == album
    mock_album.assert_called_once_with("MPREb_123")


def test_get_song_album_resolves_music_video_to_audio_track_album() -> None:
    svc = YouTubeMusicService()
    album = _album_one()
    related = Track.model_validate(
        {
            "videoId": "atv1",
            "title": "Song",
            "videoType": "MUSIC_VIDEO_TYPE_ATV",
            "album": {"name": "Album One", "id": "MPREb_123"},
        }
    )
    with (
        patch.object(
            svc,
            "get_watch_playlist",
            return_value=_watch_playlist("omv1", video_type="MUSIC_VIDEO_TYPE_OMV"),
        ) as mock_watch,
        patch.object(svc, "get_music_video_audio", return_value=related) as mock_related,
        patch.object(svc, "get_album", return_value=album) as mock_album,
    ):
        assert svc.get_song_album("omv1") == album
    mock_watch.assert_called_once_with("omv1")
    mock_related.assert_called_once_with("omv1", "Song", "Artist")
    mock_album.assert_called_once_with("MPREb_123")


def test_get_song_album_looks_up_watch_album_for_resolved_audio_track() -> None:
    svc = YouTubeMusicService()
    album = _album_one()
    related = Track.model_validate(
        {"videoId": "atv1", "title": "Song", "videoType": "MUSIC_VIDEO_TYPE_ATV"}
    )
    watch_by_id = {
        "omv1": _watch_playlist("omv1", video_type="MUSIC_VIDEO_TYPE_OMV"),
        "atv1": _watch_playlist("atv1", album_id="MPREb_123"),
    }
    with (
        patch.object(
            svc, "get_watch_playlist", side_effect=lambda vid: watch_by_id[vid]
        ) as mock_watch,
        patch.object(svc, "get_music_video_audio", return_value=related),
        patch.object(svc, "get_album", return_value=album) as mock_album,
    ):
        assert svc.get_song_album("omv1") == album
    assert [c.args for c in mock_watch.call_args_list] == [("omv1",), ("atv1",)]
    mock_album.assert_called_once_with("MPREb_123")


def test_get_song_album_returns_none_when_no_album_matches() -> None:
    svc = YouTubeMusicService()
    with (
        patch.object(svc, "get_watch_playlist", return_value={"tracks": []}),
        patch.object(svc, "get_song", return_value=_song_playback("UCjayz")),
        patch("navity.services.time.sleep"),
        patch.object(svc.yt, "get_artist") as mock_artist,
        patch.object(svc, "get_album", return_value=None),
    ):
        mock_artist.return_value = {"albums": {"results": []}}
        assert svc.get_song_album("unknown") is None


def test_get_song_album_searches_singles_section_fallback() -> None:
    svc = YouTubeMusicService()
    album = Album.model_validate(
        {
            "id": "MPREb_single",
            "title": "Single",
            "tracks": [{"videoId": "sv1", "title": "Song"}],
        }
    )
    with (
        patch.object(svc, "get_watch_playlist", return_value={"tracks": []}),
        patch.object(svc, "get_song", return_value=_song_playback("UCjayz")),
        patch("navity.services.time.sleep"),
        patch.object(svc.yt, "get_artist") as mock_artist,
        patch.object(svc, "get_album", return_value=album) as mock_album,
    ):
        mock_artist.return_value = {
            "albums": {"results": []},
            "singles": {"results": [{"browseId": "MPREb_single"}]},
        }
        assert svc.get_song_album("sv1") == album
    mock_album.assert_called_once_with("MPREb_single")


def test_get_song_album_falls_back_to_artist_when_watch_playlist_fails() -> None:
    svc = YouTubeMusicService()
    album = _album_one()
    with (
        patch.object(svc, "get_watch_playlist", side_effect=RuntimeError("watch down")),
        patch.object(svc, "get_song", return_value=_song_playback("UCjayz")),
        patch("navity.services.time.sleep"),
        patch.object(svc.yt, "get_artist") as mock_artist,
        patch.object(svc, "get_album", return_value=album) as mock_album,
    ):
        mock_artist.return_value = {
            "albums": {"results": [{"browseId": "MPREb_123"}]},
        }
        assert svc.get_song_album("esom") == album
    mock_album.assert_called_once_with("MPREb_123")


def test_get_song_album_falls_back_when_album_fetch_fails() -> None:
    svc = YouTubeMusicService()
    album = Album.model_validate(
        {"id": "MPREb_fallback", "title": "Fallback", "tracks": [{"videoId": "v1"}]}
    )

    def get_album(album_id):
        if album_id == "MPREb_broken":
            raise RuntimeError("album boom")
        return album

    with (
        patch.object(
            svc,
            "get_watch_playlist",
            return_value=_watch_playlist("v1", album_id="MPREb_broken"),
        ),
        patch.object(svc, "get_song", return_value=_song_playback("UC1")),
        patch("navity.services.time.sleep"),
        patch.object(svc.yt, "get_artist") as mock_artist,
        patch.object(svc, "get_album", side_effect=get_album) as mock_album,
    ):
        mock_artist.return_value = {
            "albums": {"results": [{"browseId": "MPREb_fallback"}]},
        }
        assert svc.get_song_album("v1") == album
    assert [c.args[0] for c in mock_album.call_args_list] == [
        "MPREb_broken",
        "MPREb_fallback",
    ]


def test_get_album_audio_tracks_falls_back_to_album_tracks() -> None:
    svc = YouTubeMusicService()
    track = Track.model_validate({"videoId": "v1", "title": "Song"})
    album = Album.model_validate(
        {"audioPlaylistId": "OLAK5uy_x", "tracks": [{"videoId": "v1", "title": "Song"}]}
    )
    with patch.object(svc, "get_audio_playlist", side_effect=RuntimeError("boom")):
        tracks = svc.get_album_audio_tracks(album)
    assert [t.videoId for t in tracks] == [track.videoId]


def test_is_music_video_official_source_music_is_audio() -> None:
    track = Track.model_validate(
        {
            "videoId": "v1",
            "title": "Song",
            "videoType": "MUSIC_VIDEO_TYPE_OFFICIAL_SOURCE_MUSIC",
        }
    )
    assert is_music_video(track) is False


def test_is_music_video_atv_is_audio() -> None:
    track = Track.model_validate(
        {"videoId": "v1", "title": "Song", "videoType": "MUSIC_VIDEO_TYPE_ATV"}
    )
    assert is_music_video(track) is False


def test_is_music_video_omv_is_music_video() -> None:
    track = Track.model_validate(
        {"videoId": "v1", "title": "Song", "videoType": "MUSIC_VIDEO_TYPE_OMV"}
    )
    assert is_music_video(track) is True


def test_is_music_video_without_type_is_not_music_video() -> None:
    track = Track.model_validate({"videoId": "v1", "title": "Song"})
    assert is_music_video(track) is False


def test_get_playlist_fetches_all_tracks() -> None:
    svc = YouTubeMusicService()
    raw = {"title": "PL", "tracks": [{"videoId": "v1", "title": "Song"}]}
    with (
        patch("navity.services.time.sleep"),
        patch.object(svc.yt, "get_playlist", return_value=raw) as mock_pl,
    ):
        playlist = svc.get_playlist("PL1")
    mock_pl.assert_called_once_with("PL1", limit=None)
    assert isinstance(playlist, Playlist)
    assert playlist.title == "PL"
    assert [t.videoId for t in playlist.tracks] == ["v1"]


def test_get_watch_playlist_uses_video_id_keyword() -> None:
    svc = YouTubeMusicService()
    with (
        patch("navity.services.time.sleep"),
        patch.object(svc.yt, "get_watch_playlist", return_value={"tracks": []}) as mock_wp,
    ):
        assert svc.get_watch_playlist("v1") == {"tracks": []}
    mock_wp.assert_called_once_with(videoId="v1")


def test_get_album_uses_disk_cache(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cache, "ALBUM_DIR", tmp_path)
    svc = YouTubeMusicService()
    raw = {"title": "Album", "tracks": [{"videoId": "v1"}]}
    with (
        patch("navity.services.time.sleep"),
        patch.object(svc.yt, "get_album", return_value=raw) as mock_album,
    ):
        first = svc.get_album("MPREb_1")
        second = svc.get_album("MPREb_1")
    mock_album.assert_called_once_with("MPREb_1")
    assert first.id == "MPREb_1"
    assert second.id == "MPREb_1"
    assert second.title == "Album"


def test_get_album_continues_when_cache_write_fails(tmp_path, monkeypatch, caplog) -> None:
    monkeypatch.setattr(cache, "ALBUM_DIR", tmp_path)
    svc = YouTubeMusicService()
    raw = {"title": "Album", "tracks": []}

    def fail_save(path, data):
        raise OSError("disk full")

    with (
        patch("navity.services.save_album", fail_save),
        patch("navity.services.time.sleep"),
        patch.object(svc.yt, "get_album", return_value=raw),
        caplog.at_level("WARNING", logger="navity.services"),
    ):
        album = svc.get_album("MPREb_1")
    assert album.title == "Album"
    assert "Could not write cache entry MPREb_1" in caplog.text


def test_get_audio_playlist_caches_and_filters_invalid_items(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cache, "AUDIOPLAYLIST_DIR", tmp_path)
    svc = YouTubeMusicService()
    raw = {
        "tracks": [
            {"videoId": "v1", "title": "Song"},
            {"title": "No id"},
            "not-a-dict",
        ]
    }
    with (
        patch("navity.services.time.sleep"),
        patch.object(svc.yt, "get_playlist", return_value=raw) as mock_pl,
    ):
        first = svc.get_audio_playlist("OLAK1")
        second = svc.get_audio_playlist("OLAK1")
    mock_pl.assert_called_once_with("OLAK1", limit=None)
    assert [t.videoId for t in first] == ["v1"]
    assert [t.videoId for t in second] == ["v1"]


def test_get_album_audio_tracks_without_playlist_id_uses_album_tracks() -> None:
    svc = YouTubeMusicService()
    album = Album.model_validate({"tracks": [{"videoId": "v1"}]})
    assert [t.videoId for t in svc.get_album_audio_tracks(album)] == ["v1"]
    assert svc.get_album_audio_tracks(None) == []


def test_get_album_audio_tracks_prefers_audio_playlist(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cache, "AUDIOPLAYLIST_DIR", tmp_path)
    svc = YouTubeMusicService()
    album = Album.model_validate(
        {"audioPlaylistId": "OLAK1", "tracks": [{"videoId": "album_track"}]}
    )
    with (
        patch("navity.services.time.sleep"),
        patch.object(
            svc.yt, "get_playlist", return_value={"tracks": [{"videoId": "audio_track"}]}
        ) as mock_pl,
    ):
        tracks = svc.get_album_audio_tracks(album)
    mock_pl.assert_called_once_with("OLAK1", limit=None)
    assert [t.videoId for t in tracks] == ["audio_track"]


def test_get_song_credits_caches(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cache, "SONG_DIR", tmp_path)
    svc = YouTubeMusicService()
    raw = {"performed_by": {"localized_title": "Performed by", "data": ["A"]}}
    with (
        patch("navity.services.time.sleep"),
        patch.object(svc.yt, "get_song_credits", return_value=raw) as mock_credits,
    ):
        first = svc.get_song_credits("MPTC1")
        second = svc.get_song_credits("MPTC1")
    mock_credits.assert_called_once_with("MPTC1")
    assert isinstance(first, SongCredits)
    assert first.performed_by.data == ["A"]
    assert second.performed_by.data == ["A"]


def test_get_song_by_video_id_caches(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cache, "SONG_DIR", tmp_path)
    svc = YouTubeMusicService()
    raw = {"videoDetails": {"videoId": "v1", "title": "Song"}}
    with (
        patch("navity.services.time.sleep"),
        patch.object(svc.yt, "get_song", return_value=raw) as mock_song,
    ):
        first = svc.get_song_by_video_id("v1")
        second = svc.get_song_by_video_id("v1")
    mock_song.assert_called_once_with("v1")
    assert isinstance(first, SongPlayback)
    assert second.videoDetails.title == "Song"


def test_get_song_dispatches_credits_and_playback(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cache, "SONG_DIR", tmp_path)
    svc = YouTubeMusicService()
    credits = SongCredits(performed_by=CreditSection(data=["A"]))
    playback = SongPlayback()
    with (
        patch.object(svc, "get_song_credits", return_value=credits) as mock_credits,
        patch.object(svc, "get_song_by_video_id", return_value=playback) as mock_playback,
    ):
        assert svc.get_song("MPTCabc") is credits
        assert svc.get_song("vid123") is playback
    mock_credits.assert_called_once_with("MPTCabc")
    mock_playback.assert_called_once_with("vid123")


def test_get_song_album_no_video_or_channel() -> None:
    svc = YouTubeMusicService()
    assert svc.get_song_album("") is None
    with (
        patch.object(svc, "get_watch_playlist", return_value={"tracks": []}),
        patch.object(svc, "get_song", return_value=_song_playback(None)),
    ):
        assert svc.get_song_album("v1") is None


def test_get_song_album_handles_artist_lookup_failures() -> None:
    svc = YouTubeMusicService()
    with (
        patch.object(svc, "get_watch_playlist", return_value={"tracks": []}),
        patch.object(svc, "get_song", return_value=_song_playback("UC1")),
        patch("navity.services.time.sleep"),
        patch.object(svc.yt, "get_artist", side_effect=RuntimeError("boom")),
    ):
        assert svc.get_song_album("v1") is None
    with (
        patch.object(svc, "get_watch_playlist", return_value={"tracks": []}),
        patch.object(svc, "get_song", return_value=_song_playback("UC1")),
        patch("navity.services.time.sleep"),
        patch.object(svc.yt, "get_artist", return_value=["not", "a", "dict"]),
    ):
        assert svc.get_song_album("v1") is None


def test_get_song_album_handles_malformed_watch_track() -> None:
    svc = YouTubeMusicService()
    with patch.object(
        svc,
        "get_watch_playlist",
        return_value={
            "tracks": [{"videoId": "v1", "album": {"id": "MPREb_123"}, "artists": "bad"}]
        },
    ):
        with (
            patch.object(svc, "get_song", return_value=_song_playback(None)),
        ):
            assert svc.get_song_album("v1") is None


def test_get_song_album_dedupes_and_skips_broken_albums() -> None:
    svc = YouTubeMusicService()
    album = Album.model_validate({"id": "MPREb_2", "tracks": [{"videoId": "v1"}]})
    artist = {
        "albums": {
            "results": [
                {"browseId": "MPREb_1"},
                {"browseId": "MPREb_1"},
                {"browseId": "MPREb_2"},
                "bad",
                {"browseId": "UCnotAnAlbum"},
            ]
        },
        "singles": {"results": [{"browseId": "MPREb_1"}]},
    }

    def get_album(aid):
        if aid == "MPREb_1":
            raise RuntimeError("boom")
        return album

    with (
        patch.object(svc, "get_watch_playlist", return_value={"tracks": []}),
        patch.object(svc, "get_song", return_value=_song_playback("UC1")),
        patch("navity.services.time.sleep"),
        patch.object(svc.yt, "get_artist", return_value=artist),
        patch.object(svc, "get_album", side_effect=get_album) as mock_album,
    ):
        assert svc.get_song_album("v1") == album
    assert [c.args[0] for c in mock_album.call_args_list] == ["MPREb_1", "MPREb_2"]


def test_get_music_video_audio_handles_missing_related_and_errors() -> None:
    svc = YouTubeMusicService()
    with (
        patch("navity.services.time.sleep"),
        patch.object(svc, "get_watch_playlist", side_effect=RuntimeError("boom")),
    ):
        assert svc.get_music_video_audio("v1", "Title", "Artist") is None

    with (
        patch("navity.services.time.sleep"),
        patch.object(svc, "get_watch_playlist", return_value={}),
    ):
        assert svc.get_music_video_audio("v1", "Title", "Artist") is None

    with (
        patch("navity.services.time.sleep"),
        patch.object(svc, "get_watch_playlist", return_value={"related": "REL"}),
        patch.object(svc.yt, "get_song_related", side_effect=RuntimeError("boom")),
    ):
        assert svc.get_music_video_audio("v1", "Title", "Artist") is None


def test_get_music_video_audio_collects_nested_candidates_and_matches_title() -> None:
    svc = YouTubeMusicService()
    watch = {"related": "REL"}
    sections = [
        {
            "contents": [
                {
                    "videoId": "other",
                    "title": "Other",
                    "artists": [{"name": "Someone Else"}],
                    "videoType": "MUSIC_VIDEO_TYPE_ATV",
                },
                {
                    "videoId": "atv",
                    "title": "My Song (Live)",
                    "artists": [{"name": "Artist Name"}],
                    "videoType": "MUSIC_VIDEO_TYPE_ATV",
                },
                {
                    "videoId": "omv",
                    "title": "My Song",
                    "artists": [{"name": "Artist Name"}],
                    "videoType": "MUSIC_VIDEO_TYPE_OMV",
                },
            ]
        }
    ]
    with (
        patch("navity.services.time.sleep"),
        patch.object(svc, "get_watch_playlist", return_value=watch),
        patch.object(svc.yt, "get_song_related", return_value=sections),
    ):
        # prefers same artist; matches normalized title among ATV tracks
        chosen = svc.get_music_video_audio("omv", "My Song", "Artist Name")
    assert chosen is not None

    sections = [
        {
            "contents": [
                {
                    "videoId": "atv",
                    "title": "Different",
                    "artists": [{"name": "Artist"}],
                    "videoType": "MUSIC_VIDEO_TYPE_ATV",
                },
                {
                    "videoId": "omv2",
                    "title": "My Song",
                    "artists": [{"name": "Artist"}],
                    "videoType": "MUSIC_VIDEO_TYPE_OMV",
                },
            ]
        }
    ]
    with (
        patch("navity.services.time.sleep"),
        patch.object(svc, "get_watch_playlist", return_value=watch),
        patch.object(svc.yt, "get_song_related", return_value=sections),
    ):
        chosen = svc.get_music_video_audio("omv", "My Song", "Artist")
    assert chosen is not None
    assert chosen.videoId == "omv2"
    assert chosen.videoType == "MUSIC_VIDEO_TYPE_ATV"


def test_get_music_video_audio_falls_back_to_first_candidate() -> None:
    svc = YouTubeMusicService()
    sections = [
        {
            "contents": [
                {
                    "videoId": "c1",
                    "title": "Unexpected",
                    "artists": [{"name": "Artist"}],
                }
            ]
        }
    ]
    with (
        patch("navity.services.time.sleep"),
        patch.object(svc, "get_watch_playlist", return_value={"related": "REL"}),
        patch.object(svc.yt, "get_song_related", return_value=sections),
    ):
        chosen = svc.get_music_video_audio("omv", "Missing Title", "Artist")
    assert chosen is not None
    assert chosen.videoId == "c1"
    assert chosen.videoType == "MUSIC_VIDEO_TYPE_ATV"


def test_get_music_video_audio_returns_none_without_candidates() -> None:
    svc = YouTubeMusicService()
    with (
        patch("navity.services.time.sleep"),
        patch.object(svc, "get_watch_playlist", return_value={"related": "REL"}),
        patch.object(svc.yt, "get_song_related", return_value=[]),
    ):
        assert svc.get_music_video_audio("omv", "Title", "Artist") is None


def test_service_init_creates_ytmusic() -> None:
    with patch("navity.services.YTMusic") as mock_yt:
        svc = YouTubeMusicService()
    mock_yt.assert_called_once_with()
    assert svc.yt is mock_yt.return_value


def test_get_related_album_ids_returns_unique_album_refs_in_order() -> None:
    svc = YouTubeMusicService()
    watch = {
        "tracks": [
            {"videoId": "a", "album": {"name": "One", "id": "MPREb_1"}},
            {"videoId": "b", "album": {"name": "One", "id": "MPREb_1"}},
            {"videoId": "c", "album": "album title only"},
            {"videoId": "d"},
            {"videoId": "e", "album": {"name": "Two", "id": "MPREb_2"}},
        ]
    }
    with patch.object(svc, "get_watch_playlist", return_value=watch) as mock_watch:
        assert svc.get_related_album_ids("seed") == ["MPREb_1", "MPREb_2"]
    mock_watch.assert_called_once_with("seed")


def test_get_related_album_ids_handles_empty_input() -> None:
    svc = YouTubeMusicService()
    with patch.object(svc, "get_watch_playlist") as mock_watch:
        assert svc.get_related_album_ids("") == []
    mock_watch.assert_not_called()
