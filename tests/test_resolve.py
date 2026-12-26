"""Phase 1 — resolve a playlist into album-backed song metadata."""

from navity.models import Album, CreditSection, Playlist, SongCredits, Track
from navity.phases import resolve as resolve_phase


class FakeService:
    def get_playlist(self, playlist_id: str):
        return Playlist.model_validate(
            {
                "title": "Test Playlist",
                "trackCount": 2,
                "duration_seconds": 600,
                "tracks": [
                    {
                        "videoId": "esom",
                        "title": "Empire State of Mind",
                        "artists": [{"name": "Jay-Z", "id": "UCjayz"}],
                        "album": {"name": "Album One", "id": "MPREb_123"},
                        "duration": "4:00",
                        "duration_seconds": 240,
                        "isAvailable": True,
                        "isExplicit": False,
                        "videoType": "MUSIC_VIDEO_TYPE_ATV",
                        "creditsBrowseId": "MPTCesom",
                    },
                    {
                        "videoId": "omv3",
                        "title": "Song Three",
                        "artists": [{"name": "Artist", "id": "UCabc"}],
                        "album": {"name": "Album One", "id": "MPREb_123"},
                        "duration": "3:00",
                        "duration_seconds": 180,
                        "isAvailable": True,
                        "isExplicit": False,
                        "videoType": "MUSIC_VIDEO_TYPE_OMV",
                        "creditsBrowseId": "MPTCsong3",
                    },
                ],
            }
        )

    def get_album(self, album_id: str):
        if album_id == "MPREb_123":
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
                            "album": "Album One",
                            "duration": "4:00",
                            "duration_seconds": 240,
                            "trackNumber": 1,
                            "isAvailable": True,
                            "isExplicit": False,
                            "videoType": "MUSIC_VIDEO_TYPE_ATV",
                            "creditsBrowseId": "MPTCesom",
                        },
                        {
                            "videoId": "omv3",
                            "title": "Song Three",
                            "artists": [{"name": "Artist", "id": "UCabc"}],
                            "album": "Album One",
                            "duration": "3:00",
                            "duration_seconds": 180,
                            "trackNumber": 3,
                            "isAvailable": True,
                            "isExplicit": False,
                            "videoType": "MUSIC_VIDEO_TYPE_OMV",
                            "creditsBrowseId": "MPTCsong3",
                        },
                    ],
                }
            ).model_copy(update={"id": album_id})
        return None

    def get_album_audio_tracks(self, album) -> list:
        if album is None:
            return []
        if not album.audioPlaylistId:
            return list(album.tracks or [])
        # the audio-only playlist contains actual audio tracks — drop music videos; audio
        # playlist items carry no track numbers (those come from the album track list)
        return [
            t.model_copy(update={"trackNumber": None})
            for t in (album.tracks or [])
            if t.videoType in ("MUSIC_VIDEO_TYPE_ATV", "MUSIC_VIDEO_TYPE_OFFICIAL_SOURCE_MUSIC")
        ]

    def get_music_video_audio(
        self, video_id: str, omv_title: str | None = None, omv_artist: str | None = None
    ):
        if video_id == "omv3":
            return Track.model_validate(
                {
                    "videoId": "atv3",
                    "title": "Song Three",
                    "artists": [{"name": "Artist", "id": "UCabc"}],
                    "isAvailable": True,
                    "isExplicit": False,
                    "videoType": "MUSIC_VIDEO_TYPE_ATV",
                    "trackNumber": 3,
                    "creditsBrowseId": "MPTCsong3",
                }
            )
        return None

    def get_song_album(self, video_id: str):
        if video_id in ("esom", "omv3"):
            return self.get_album("MPREb_123")
        return None

    def get_song(self, song_id: str):
        return SongCredits(
            performed_by=CreditSection(
                localized_title="Performed by", data=["Jay-Z", "Alicia Keys"]
            ),
            written_by=CreditSection(localized_title="Written by", data=["Jay-Z", "Alicia Keys"]),
            produced_by=CreditSection(localized_title="Produced by", data=["Various"]),
        )


class TwoAlbumService:
    """Playlist with 2 songs from 2 different albums; each album holds a second song."""

    def get_playlist(self, playlist_id: str):
        return Playlist.model_validate(
            {
                "title": "Two Album Playlist",
                "trackCount": 2,
                "duration_seconds": 600,
                "tracks": [
                    {
                        "videoId": "s1",
                        "title": "First Song",
                        "artists": [{"name": "Artist A", "id": "UCaa"}],
                        "album": {"name": "Album A", "id": "MPREb_aaa"},
                        "duration": "3:00",
                        "duration_seconds": 180,
                        "isAvailable": True,
                        "isExplicit": False,
                        "videoType": "MUSIC_VIDEO_TYPE_ATV",
                        "creditsBrowseId": "MPTCs1",
                    },
                    {
                        "videoId": "s2",
                        "title": "Second Song",
                        "artists": [{"name": "Artist B", "id": "UCbb"}],
                        "album": {"name": "Album B", "id": "MPREb_bbb"},
                        "duration": "3:00",
                        "duration_seconds": 180,
                        "isAvailable": True,
                        "isExplicit": False,
                        "videoType": "MUSIC_VIDEO_TYPE_ATV",
                        "creditsBrowseId": "MPTCs2",
                    },
                ],
            }
        )

    def get_album(self, album_id: str):
        if album_id == "MPREb_aaa":
            return Album.model_validate(
                {
                    "title": "Album A",
                    "type": "Album",
                    "year": "2020",
                    "trackCount": 2,
                    "duration": "6:00",
                    "duration_seconds": 360,
                    "audioPlaylistId": "OLAK5uy_aaa",
                    "artists": [{"name": "Artist A", "id": "UCaa"}],
                    "tracks": [
                        {
                            "videoId": "s1",
                            "title": "First Song",
                            "artists": [{"name": "Artist A", "id": "UCaa"}],
                            "album": "Album A",
                            "duration": "3:00",
                            "duration_seconds": 180,
                            "trackNumber": 1,
                            "isAvailable": True,
                            "isExplicit": False,
                            "videoType": "MUSIC_VIDEO_TYPE_ATV",
                            "creditsBrowseId": "MPTCs1",
                        },
                        {
                            "videoId": "s1b",
                            "title": "First Song (Acoustic)",
                            "artists": [{"name": "Artist A", "id": "UCaa"}],
                            "album": "Album A",
                            "duration": "2:30",
                            "duration_seconds": 150,
                            "trackNumber": 2,
                            "isAvailable": True,
                            "isExplicit": False,
                            "videoType": "MUSIC_VIDEO_TYPE_ATV",
                            "creditsBrowseId": "MPTCs1b",
                        },
                    ],
                }
            ).model_copy(update={"id": album_id})
        if album_id == "MPREb_bbb":
            return Album.model_validate(
                {
                    "title": "Album B",
                    "type": "Album",
                    "year": "2021",
                    "trackCount": 2,
                    "duration": "6:00",
                    "duration_seconds": 360,
                    "audioPlaylistId": "OLAK5uy_bbb",
                    "artists": [{"name": "Artist B", "id": "UCbb"}],
                    "tracks": [
                        {
                            "videoId": "s2",
                            "title": "Second Song",
                            "artists": [{"name": "Artist B", "id": "UCbb"}],
                            "album": "Album B",
                            "duration": "3:00",
                            "duration_seconds": 180,
                            "trackNumber": 1,
                            "isAvailable": True,
                            "isExplicit": False,
                            "videoType": "MUSIC_VIDEO_TYPE_ATV",
                            "creditsBrowseId": "MPTCs2",
                        },
                        {
                            "videoId": "s2b",
                            "title": "Second Song (Live)",
                            "artists": [{"name": "Artist B", "id": "UCbb"}],
                            "album": "Album B",
                            "duration": "3:30",
                            "duration_seconds": 210,
                            "trackNumber": 2,
                            "isAvailable": True,
                            "isExplicit": False,
                            "videoType": "MUSIC_VIDEO_TYPE_ATV",
                            "creditsBrowseId": "MPTCs2b",
                        },
                    ],
                }
            ).model_copy(update={"id": album_id})
        return None

    def get_music_video_audio(
        self, video_id: str, omv_title: str | None = None, omv_artist: str | None = None
    ):
        return None

    def get_song_album(self, video_id: str):
        if video_id == "s1":
            return self.get_album("MPREb_aaa")
        if video_id == "s2":
            return self.get_album("MPREb_bbb")
        return None

    def get_album_audio_tracks(self, album) -> list:
        if album is None:
            return []
        if not album.audioPlaylistId:
            return list(album.tracks or [])
        # the audio-only playlist contains actual audio tracks — drop music videos; audio
        # playlist items carry no track numbers (those come from the album track list)
        return [
            t.model_copy(update={"trackNumber": None})
            for t in (album.tracks or [])
            if t.videoType in ("MUSIC_VIDEO_TYPE_ATV", "MUSIC_VIDEO_TYPE_OFFICIAL_SOURCE_MUSIC")
        ]

    def get_song(self, song_id: str):
        return SongCredits(
            performed_by=CreditSection(localized_title="Performed by", data=["Artist A"]),
            written_by=CreditSection(localized_title="Written by", data=["Artist A"]),
            produced_by=CreditSection(localized_title="Produced by", data=["Various"]),
        )


def test_resolve_swaps_music_video_for_audio_track() -> None:
    resolution = resolve_phase.phase_resolve(
        "https://www.youtube.com/playlist?list=PLabc", service=FakeService()
    )
    entry = resolution.tracks[0]
    assert entry.videoId == "esom"
    assert entry.isMusicVideo is False
    assert entry.musicVideoOf is None

    mv_entry = resolution.tracks[1]
    assert mv_entry.isMusicVideo is True
    assert mv_entry.musicVideoOf == "omv3"
    assert mv_entry.videoId == "atv3"


def test_resolve_uses_song_credits_for_multiple_artists() -> None:
    resolution = resolve_phase.phase_resolve(
        "https://www.youtube.com/playlist?list=PLabc", service=FakeService()
    )
    entry = resolution.tracks[0]
    assert entry.artist == "Jay-Z"
    assert entry.artists == ["Jay-Z", "Alicia Keys"]
    assert entry.albumArtist == ["Jay-Z"]
    assert entry.albumDescription is None
    assert entry.trackNumber == 1
    assert entry.trackTotal == 2
    assert entry.writtenBy == ["Jay-Z", "Alicia Keys"]
    assert entry.producedBy == ["Various"]


def test_album_version_detection() -> None:
    assert resolve_phase._split_album_version("Song (Deluxe Version)") == ("Deluxe", "Song")
    assert resolve_phase._split_album_version("Song (Remastered)") == ("Remastered", "Song")
    assert resolve_phase._split_album_version("Song") == (None, "Song")
    assert resolve_phase._split_album_version(None) == (None, "")
    # parentheticals without a version tag are kept as-is
    assert resolve_phase._split_album_version("Song (Night)") == (None, "Song (Night)")
    assert resolve_phase._split_album_version("Song (Single Version)") == ("Single", "Song")
    # every parenthetical is checked; all are stripped once a version is found
    assert resolve_phase._split_album_version("Song (Explicit) (Deluxe)") == ("Deluxe", "Song")
    assert resolve_phase._split_album_version("Song (Night) (Live)") == ("Live", "Song")


def test_normalize_title_strips_version_parentheticals_only() -> None:
    # version tags are stripped for fuzzy album-track matching
    assert resolve_phase._normalize_title("Song (Deluxe Version)") == "song"
    assert resolve_phase._normalize_title("First Song (Acoustic)") == "firstsong"
    # parentheticals without a version tag are kept
    assert resolve_phase._normalize_title("Song (Night)") == "songnight"


def test_resolve_expands_playlist_to_all_album_songs() -> None:
    """A playlist with 2 songs from 2 albums resolves to all songs of both albums."""
    resolution = resolve_phase.phase_resolve(
        "https://www.youtube.com/playlist?list=PLabc", service=TwoAlbumService()
    )
    saved = {t.videoId: t for t in resolution.tracks}
    # every song of both albums made it into the resolution — nothing was skipped
    assert set(saved) == {"s1", "s1b", "s2", "s2b"}
    assert len(resolution.tracks) == 4

    first_song = saved["s1"]
    assert first_song.trackNumber == 1
    assert first_song.trackTotal == 2
    assert first_song.album == "Album A"
    assert first_song.albumId == "MPREb_aaa"

    acoustic = saved["s1b"]
    assert acoustic.trackNumber == 2
    assert acoustic.album == "Album A"

    second_song = saved["s2"]
    assert second_song.trackNumber == 1
    assert second_song.trackTotal == 2
    assert second_song.album == "Album B"

    live = saved["s2b"]
    assert live.trackNumber == 2
    assert live.album == "Album B"


def test_resolve_keeps_playlist_tracks_without_album_as_is() -> None:
    """Tracks that cannot be tied to an album (singles) are still resolved."""

    class SingleService:
        def get_playlist(self, playlist_id: str):
            return Playlist.model_validate(
                {
                    "title": "Singles",
                    "trackCount": 1,
                    "tracks": [
                        {
                            "videoId": "single1",
                            "title": "Lonely Song",
                            "artists": [{"name": "Artist C", "id": "UCC"}],
                            "duration": "3:00",
                            "duration_seconds": 180,
                            "isAvailable": True,
                            "isExplicit": False,
                            "videoType": "MUSIC_VIDEO_TYPE_ATV",
                            "creditsBrowseId": "MPTCsingle1",
                        },
                    ],
                }
            )

        def get_album(self, album_id: str):
            return None

        def get_music_video_audio(self, video_id: str, omv_title=None, omv_artist=None):
            return None

        def get_song(self, song_id: str):
            return None

    resolution = resolve_phase.phase_resolve(
        "https://www.youtube.com/playlist?list=PLabc", service=SingleService()
    )
    assert len(resolution.tracks) == 1
    entry = resolution.tracks[0]
    assert entry.videoId == "single1"
    assert entry.isAvailable is True


def test_resolve_album_browse_url_with_query_still_resolves_album() -> None:
    resolution = resolve_phase.phase_resolve(
        "https://music.youtube.com/browse/MPREb_123?si=abc", service=FakeService()
    )
    assert resolution.playlistTitle == "Album One"
    assert [t.videoId for t in resolution.tracks] == ["esom"]
    assert resolution.tracks[0].albumId == "MPREb_123"


def test_resolve_song_url_resolves_the_songs_of_the_songs_album() -> None:
    """A song url resolves to the album it belongs to (full album is saved)."""
    resolution = resolve_phase.phase_resolve(
        "https://www.youtube.com/watch?v=esom", service=FakeService()
    )
    assert len(resolution.tracks) == 1
    entry = resolution.tracks[0]
    assert entry.videoId == "esom"
    assert entry.trackNumber == 1
    assert entry.trackTotal == 2
    assert entry.artist == "Jay-Z"
    assert entry.artists == ["Jay-Z", "Alicia Keys"]


def test_resolve_song_url_expands_to_whole_album() -> None:
    """A song url resolves to all songs of the song's album, like a playlist would."""
    resolution = resolve_phase.phase_resolve(
        "https://www.youtube.com/watch?v=s1", service=TwoAlbumService()
    )
    saved = {t.videoId: t for t in resolution.tracks}
    assert set(saved) == {"s1", "s1b"}
    assert saved["s1"].trackNumber == 1
    assert saved["s1"].trackTotal == 2
    assert saved["s1b"].trackNumber == 2
    assert resolution.playlistTitle == "Album A"


def test_resolve_skips_duplicate_when_music_video_maps_to_resolved_audio() -> None:
    """An OMV that swaps to an ATV already resolved from the album must not be duplicated."""

    class DuplicateService(FakeService):
        def get_album_audio_tracks(self, album) -> list:
            if album is None:
                return []
            return [t for t in (album.tracks or []) if t.videoId in ("esom", "atv3")]

        def get_album(self, album_id: str):
            album = super().get_album(album_id)
            if album is None:
                return None
            atv3 = Track.model_validate(
                {
                    "videoId": "atv3",
                    "title": "Song Three",
                    "artists": [{"name": "Artist", "id": "UCabc"}],
                    "album": "Album One",
                    "duration": "3:00",
                    "duration_seconds": 180,
                    "trackNumber": 3,
                    "isAvailable": True,
                    "isExplicit": False,
                    "videoType": "MUSIC_VIDEO_TYPE_ATV",
                    "creditsBrowseId": "MPTCsong3",
                }
            )
            return album.model_copy(update={"tracks": [*album.tracks, atv3]})

    resolution = resolve_phase.phase_resolve(
        "https://www.youtube.com/playlist?list=PLabc", service=DuplicateService()
    )
    video_ids = [t.videoId for t in resolution.tracks]
    assert video_ids.count("atv3") == 1
    assert set(video_ids) == {"esom", "atv3"}


def test_normalize_title_handles_empty() -> None:
    assert resolve_phase._normalize_title(None) == ""
    assert resolve_phase._normalize_title("") == ""
    assert resolve_phase._normalize_title("  Hello, World! ") == "helloworld"


def test_resolve_offsets_zero_based_track_numbers() -> None:
    class ZeroBasedService(TwoAlbumService):
        def get_album(self, album_id: str):
            album = super().get_album(album_id)
            if album is None:
                return None
            tracks = [t.model_copy(update={"trackNumber": i}) for i, t in enumerate(album.tracks)]
            return album.model_copy(update={"tracks": tracks})

    resolution = resolve_phase.phase_resolve(
        "https://www.youtube.com/playlist?list=PLabc", service=ZeroBasedService()
    )
    saved = {t.videoId: t for t in resolution.tracks}
    assert saved["s1"].trackNumber == 1
    assert saved["s1b"].trackNumber == 2
    assert saved["s2"].trackNumber == 1
    assert saved["s2b"].trackNumber == 2


def test_resolve_matches_track_number_by_normalized_title() -> None:
    class TitleOnlyService(TwoAlbumService):
        def get_album(self, album_id: str):
            album = super().get_album(album_id)
            if album is None:
                return None
            tracks = list(album.tracks)
            tracks[1] = tracks[1].model_copy(update={"title": "A Different Song"})
            return album.model_copy(update={"tracks": tracks})

        def get_album_audio_tracks(self, album) -> list:
            # Audio playlist gives a different video id than the album's track list
            return [
                t.model_copy(update={"videoId": f"{t.videoId}-audio", "trackNumber": None})
                for t in (album.tracks or [])
            ]

    resolution = resolve_phase.phase_resolve(
        "https://www.youtube.com/playlist?list=PLabc", service=TitleOnlyService()
    )
    saved = {t.videoId: t for t in resolution.tracks}
    assert saved["s1-audio"].trackNumber == 1
    assert saved["s1b-audio"].trackNumber == 2
    assert saved["s1-audio"].album == "Album A"


def test_resolve_keeps_full_metadata_fields() -> None:
    resolution = resolve_phase.phase_resolve(
        "https://www.youtube.com/playlist?list=PLabc", service=TwoAlbumService()
    )
    entry = resolution.tracks[0]
    assert entry.albumDescription is None
    assert entry.year == "2020"
    assert entry.duration == "3:00"
    assert entry.durationSeconds == 180
    assert entry.isExplicit is False
    assert entry.isAvailable is True
    assert entry.videoType == "MUSIC_VIDEO_TYPE_ATV"
    assert entry.albumArtist == ["Artist A"]
    assert entry.creditsBrowseId == "MPTCs1"


def test_resolve_preserves_unavailable_tracks() -> None:
    class UnavailableService(TwoAlbumService):
        def get_album_audio_tracks(self, album) -> list:
            tracks = super().get_album_audio_tracks(album)
            return [tracks[0].model_copy(update={"isAvailable": False})]

    resolution = resolve_phase.phase_resolve(
        "https://www.youtube.com/playlist?list=PLabc", service=UnavailableService()
    )
    assert len(resolution.tracks) == 2
    assert resolution.tracks[0].isAvailable is False


def test_resolve_bare_video_id_without_album_resolves_directly() -> None:
    class BareService:
        def get_song_album(self, video_id: str):
            return None

        def get_song(self, song_id: str):
            return None

        def get_music_video_audio(self, video_id: str, omv_title=None, omv_artist=None):
            return None

    resolution = resolve_phase.phase_resolve(
        "https://www.youtube.com/watch?v=abc12345678", service=BareService()
    )
    assert len(resolution.tracks) == 1
    entry = resolution.tracks[0]
    assert entry.videoId == "abc12345678"
    assert entry.title == "abc12345678"


def test_resolve_handles_album_fetch_and_audio_playlist_errors() -> None:
    class FailingService(FakeService):
        def get_album(self, album_id: str):
            if album_id == "MPREb_123":
                raise RuntimeError("album boom")
            return super().get_album(album_id)

    resolution = resolve_phase.phase_resolve(
        "https://www.youtube.com/playlist?list=PLabc", service=FailingService()
    )
    assert {t.videoId for t in resolution.tracks} == {"esom", "atv3"}


def test_resolve_falls_back_when_audio_playlist_fetch_fails() -> None:
    class AudioFailService(TwoAlbumService):
        def get_album_audio_tracks(self, album) -> list:
            if album and album.audioPlaylistId:
                raise RuntimeError("audio boom")
            return super().get_album_audio_tracks(album)

    resolution = resolve_phase.phase_resolve(
        "https://www.youtube.com/playlist?list=PLabc", service=AudioFailService()
    )
    assert len(resolution.tracks) == 4


def test_resolve_continues_when_song_credits_fail() -> None:
    class CreditsFailService(TwoAlbumService):
        def get_song(self, song_id: str):
            raise RuntimeError("credits boom")

    resolution = resolve_phase.phase_resolve(
        "https://www.youtube.com/playlist?list=PLabc", service=CreditsFailService()
    )
    assert len(resolution.tracks) == 4
    assert resolution.tracks[0].writtenBy == []
    assert resolution.tracks[0].producedBy == []


def test_resolve_dedupes_playlist_track_already_in_album() -> None:
    resolution = resolve_phase.phase_resolve(
        "https://www.youtube.com/playlist?list=PLabc", service=TwoAlbumService()
    )
    video_ids = [t.videoId for t in resolution.tracks]
    assert len(video_ids) == len(set(video_ids))


def test_resolve_album_url_fetch_error_raises_resolve_error() -> None:
    import pytest

    from navity.errors import ResolveError

    class AlbumFailService(FakeService):
        def get_album(self, album_id: str):
            raise RuntimeError("boom")

    with pytest.raises(ResolveError, match="Could not fetch album MPREb_123"):
        resolve_phase.phase_resolve(
            "https://music.youtube.com/browse/MPREb_123", service=AlbumFailService()
        )


def test_resolve_invalid_url_raises_invalid_input() -> None:
    import pytest

    from navity.errors import InvalidInputError

    class UnusedService:
        pass

    with pytest.raises(InvalidInputError, match="Could not understand YouTube URL"):
        resolve_phase.phase_resolve("https://example.com/not-youtube", service=UnusedService())


def test_resolve_playlist_fetch_error_raises_resolve_error() -> None:
    import pytest

    from navity.errors import ResolveError

    class PlaylistFailService:
        def get_playlist(self, playlist_id: str):
            raise RuntimeError("network down")

    with pytest.raises(ResolveError, match="Could not fetch playlist PLabc"):
        resolve_phase.phase_resolve(
            "https://www.youtube.com/playlist?list=PLabc",
            service=PlaylistFailService(),
        )


def test_resolve_matches_second_album_track_number_by_title() -> None:
    class TitleOnlyService(TwoAlbumService):
        def get_album(self, album_id: str):
            album = super().get_album(album_id)
            if album is None:
                return None
            tracks = list(album.tracks)
            tracks[0] = tracks[0].model_copy(update={"title": "Intro"})
            return album.model_copy(update={"tracks": tracks})

        def get_album_audio_tracks(self, album) -> list:
            return [
                t.model_copy(update={"videoId": f"{t.videoId}-audio", "trackNumber": None})
                for t in (album.tracks or [])
            ]

    resolution = resolve_phase.phase_resolve(
        "https://www.youtube.com/playlist?list=PLabc", service=TitleOnlyService()
    )
    saved = {t.videoId: t for t in resolution.tracks}
    assert saved["s1-audio"].trackNumber == 1
    assert saved["s1b-audio"].trackNumber == 2


def test_resolve_song_url_with_radio_list_param_still_expands_album() -> None:
    """A watch URL copied from the player includes a list=RD... parameter; the song's
    album must win over that radio playlist."""

    class WatchListService(TwoAlbumService):
        def get_playlist(self, playlist_id: str):
            raise AssertionError("watch URL with a list param must resolve as a song")

    resolution = resolve_phase.phase_resolve(
        "https://music.youtube.com/watch?v=s1&list=RDAMVMabcdef",
        service=WatchListService(),
    )
    assert {t.videoId for t in resolution.tracks} == {"s1", "s1b"}
    assert resolution.playlistTitle == "Album A"


def test_resolve_short_song_url_with_list_param_expands_album() -> None:
    class WatchListService(TwoAlbumService):
        def get_playlist(self, playlist_id: str):
            raise AssertionError("youtu.be song URL must resolve as a song")

    resolution = resolve_phase.phase_resolve(
        "https://youtu.be/s1?list=RDAMVMabcdef",
        service=WatchListService(),
    )
    assert {t.videoId for t in resolution.tracks} == {"s1", "s1b"}
