"""Phase 3 — download audio via yt-dlp Python API."""

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

from navity.keys import cache_key
from navity.models import PlaylistResolution, TrackEntry
from navity.phases import download as download_phase


def _resolution() -> PlaylistResolution:
    return PlaylistResolution(
        playlistId="PLabc",
        playlistTitle="Test",
        totalTracks=1,
        uniqueAlbums=1,
        tracks=[TrackEntry(index=1, videoId="atv1", title="Song One", isAvailable=True)],
    )


def test_download_uses_yt_dlp_python_api(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    ydl_opts = {
        "format": "bestaudio[ext=m4a]/bestaudio",
        "merge_output_format": "m4a",
        "writethumbnail": True,
        "outtmpl": "/raw/atv1/audio.m4a",
        "noplaylist": True,
    }
    expected_dir = raw_dir / cache_key("atv1")
    with (
        patch("navity.phases.download.RAW_DIR", raw_dir),
        patch("navity.phases.download.yt_dlp.parse_options") as mock_parse,
        patch("navity.phases.download.yt_dlp.YoutubeDL") as mock_ydl,
    ):
        mock_parse.return_value = (MagicMock(), MagicMock(), [], ydl_opts)
        instance = MagicMock()
        instance.download.return_value = 0
        mock_ydl.return_value.__enter__.return_value = instance

        result = download_phase.phase_download(_resolution())

        assert result is not None
        mock_parse.assert_called_once_with(None)
        assert mock_ydl.call_count == 1
        opts = mock_ydl.call_args.args[0]
        assert opts["format"] == "bestaudio[ext=m4a]/bestaudio"
        assert opts["merge_output_format"] == "m4a"
        assert opts["writethumbnail"] is True
        assert opts["noplaylist"] is True
        assert str(expected_dir) in str(opts["outtmpl"])
        assert "atv1" not in str(opts["outtmpl"])
        assert str(opts["outtmpl"]).endswith("audio.%(ext)s")
        assert any(
            pp.get("key") == "FFmpegExtractAudio" and pp.get("preferredcodec") == "m4a"
            for pp in opts["postprocessors"]
        )
        instance.download.assert_called_once_with(["https://www.youtube.com/watch?v=atv1"])


def test_download_skips_when_audio_and_cover_exist(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    track_dir = raw_dir / cache_key("atv1")
    track_dir.mkdir(parents=True)
    (track_dir / "audio.m4a").write_bytes(b"audio")
    (track_dir / "audio.jpg").write_bytes(b"cover")

    with (
        patch("navity.phases.download.RAW_DIR", raw_dir),
        patch("navity.phases.download.yt_dlp.parse_options") as mock_parse,
        patch("navity.phases.download.yt_dlp.YoutubeDL") as mock_ydl,
    ):
        mock_parse.return_value = (MagicMock(), MagicMock(), [], {})
        download_phase.phase_download(_resolution())

    mock_ydl.assert_not_called()


def test_yt_dlp_options_restores_argv(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["prog", "url", "/lib"])
    parsed = (MagicMock(), MagicMock(), [], {"format": "best"})
    with patch("navity.phases.download.yt_dlp.parse_options", return_value=parsed) as mock_parse:
        opts = download_phase._yt_dlp_options()
    assert opts == {"format": "best"}
    mock_parse.assert_called_once_with(None)
    assert sys.argv == ["prog", "url", "/lib"]


def test_download_skips_unavailable_and_music_video_tracks(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    resolution = PlaylistResolution(
        playlistId="PLabc",
        playlistTitle="Test",
        totalTracks=3,
        uniqueAlbums=1,
        tracks=[
            TrackEntry(index=1, videoId="unavail", title="Unavailable", isAvailable=False),
            TrackEntry(
                index=2,
                videoId="omv1",
                title="Video",
                videoType="MUSIC_VIDEO_TYPE_OMV",
                isAvailable=True,
            ),
            TrackEntry(
                index=3,
                videoId="omv2",
                title="Resolved video",
                videoType="MUSIC_VIDEO_TYPE_ATV",
                isMusicVideo=True,
                musicVideoOf="omv2",
                isAvailable=True,
            ),
        ],
    )
    with (
        patch("navity.phases.download.RAW_DIR", raw_dir),
        patch("navity.phases.download.yt_dlp.parse_options") as mock_parse,
        patch("navity.phases.download.yt_dlp.YoutubeDL") as mock_ydl,
    ):
        mock_parse.return_value = (MagicMock(), MagicMock(), [], {})
        download_phase.phase_download(resolution)

    assert mock_ydl.call_count == 1
    downloaded_url = mock_ydl.call_args.kwargs or {}
    instance = mock_ydl.return_value.__enter__.return_value
    assert instance.download.call_args.args[0] == ["https://www.youtube.com/watch?v=omv2"]
    assert downloaded_url == {}


def test_download_replaces_existing_extract_postprocessor(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    base = {
        "postprocessors": [
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3"},
            {"key": "Other"},
        ]
    }
    with (
        patch("navity.phases.download.RAW_DIR", raw_dir),
        patch("navity.phases.download.yt_dlp.parse_options") as mock_parse,
        patch("navity.phases.download.yt_dlp.YoutubeDL") as mock_ydl,
    ):
        mock_parse.return_value = (MagicMock(), MagicMock(), [], base)
        instance = MagicMock()
        mock_ydl.return_value.__enter__.return_value = instance
        download_phase.phase_download(_resolution())

    opts = mock_ydl.call_args.args[0]
    extract = [pp for pp in opts["postprocessors"] if pp.get("key") == "FFmpegExtractAudio"]
    assert len(extract) == 1
    assert extract[0]["preferredcodec"] == "m4a"
    assert any(pp.get("key") == "Other" for pp in opts["postprocessors"])


def test_download_continues_after_track_error(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    resolution = PlaylistResolution(
        playlistId="PLabc",
        playlistTitle="Test",
        totalTracks=2,
        uniqueAlbums=1,
        tracks=[
            TrackEntry(index=1, videoId="v1", title="First", isAvailable=True),
            TrackEntry(index=2, videoId="v2", title="Second", isAvailable=True),
        ],
    )
    instances = [MagicMock(), MagicMock()]
    instances[0].download.side_effect = RuntimeError("boom")
    with (
        patch("navity.phases.download.RAW_DIR", raw_dir),
        patch("navity.phases.download.yt_dlp.parse_options") as mock_parse,
        patch("navity.phases.download.yt_dlp.YoutubeDL") as mock_ydl,
    ):
        mock_parse.return_value = (MagicMock(), MagicMock(), [], {})
        mock_ydl.return_value.__enter__.side_effect = instances
        result = download_phase.phase_download(resolution)

    assert result is resolution
    assert instances[0].download.call_count == 1
    assert instances[1].download.call_count == 1


def test_download_redownloads_when_cover_is_missing(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    track_dir = raw_dir / cache_key("atv1")
    track_dir.mkdir(parents=True)
    (track_dir / "audio.m4a").write_bytes(b"audio")
    with (
        patch("navity.phases.download.RAW_DIR", raw_dir),
        patch("navity.phases.download.yt_dlp.parse_options") as mock_parse,
        patch("navity.phases.download.yt_dlp.YoutubeDL") as mock_ydl,
    ):
        mock_parse.return_value = (MagicMock(), MagicMock(), [], {})
        instance = MagicMock()
        mock_ydl.return_value.__enter__.return_value = instance
        download_phase.phase_download(_resolution())
    assert mock_ydl.call_count == 1


def test_download_hides_yt_dlp_output_with_capture_logger(tmp_path: Path) -> None:
    raw_dir = tmp_path / "raw"
    with (
        patch("navity.phases.download.RAW_DIR", raw_dir),
        patch("navity.phases.download.yt_dlp.parse_options") as mock_parse,
        patch("navity.phases.download.yt_dlp.YoutubeDL") as mock_ydl,
    ):
        mock_parse.return_value = (MagicMock(), MagicMock(), [], {})
        instance = MagicMock()
        mock_ydl.return_value.__enter__.return_value = instance
        download_phase.phase_download(_resolution())

    opts = mock_ydl.call_args.args[0]
    assert opts["quiet"] is True
    assert opts["no_warnings"] is True
    assert opts["noprogress"] is True
    capture = opts["logger"]
    capture.debug("[download] progress")
    capture.info("normal output")
    capture.warning("Warning: something")
    assert capture.messages == ["Warning: something"]


def test_download_logs_only_failed_song_with_yt_dlp_message(tmp_path: Path, caplog) -> None:
    raw_dir = tmp_path / "raw"
    resolution = PlaylistResolution(
        playlistId="PLabc",
        playlistTitle="Test",
        totalTracks=2,
        uniqueAlbums=1,
        tracks=[
            TrackEntry(index=1, videoId="good", title="Good Song", isAvailable=True),
            TrackEntry(index=2, videoId="bad", title="Bad Song", isAvailable=True),
        ],
    )
    instances = [MagicMock(), MagicMock()]

    def fail_download(url):
        capture = mock_ydl.call_args_list[1].args[0]["logger"]
        capture.error("ERROR: Video unavailable")
        raise RuntimeError("download exploded")

    instances[1].download.side_effect = fail_download
    with (
        patch("navity.phases.download.RAW_DIR", raw_dir),
        patch("navity.phases.download.yt_dlp.parse_options") as mock_parse,
        patch("navity.phases.download.yt_dlp.YoutubeDL") as mock_ydl,
        caplog.at_level("INFO", logger="navity.phases.download"),
    ):
        mock_parse.return_value = (MagicMock(), MagicMock(), [], {})
        mock_ydl.return_value.__enter__.side_effect = instances
        download_phase.phase_download(resolution)

    records = [r for r in caplog.records if r.name == "navity.phases.download"]
    messages = [r.getMessage() for r in records]
    assert any(
        "Bad Song: download failed" in message and "ERROR: Video unavailable" in message
        for message in messages
    )
    assert not any("Good Song" in message for message in messages)
