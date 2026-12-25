"""Tests for navity URL / playlist-id utilities."""

import pytest

from navity.utils import extract_playlist_id, extract_video_id


def test_extract_playlist_id_from_query_param() -> None:
    assert extract_playlist_id("https://www.youtube.com/playlist?list=PLabc123") == "PLabc123"


def test_extract_playlist_id_from_path_segment() -> None:
    assert extract_playlist_id("https://www.youtube.com/playlist/PLxyz789") == "PLxyz789"


def test_extract_playlist_id_from_owner_prefix() -> None:
    assert extract_playlist_id("https://music.youtube.com/playlist/OLAK5def") == "OLAK5def"


def test_extract_playlist_id_raises_without_id() -> None:
    with pytest.raises(ValueError):
        extract_playlist_id("https://www.youtube.com/playlist")


def test_extract_video_id_from_watch_url() -> None:
    assert extract_video_id("https://www.youtube.com/watch?v=abc12345678") == "abc12345678"


def test_extract_video_id_from_short_url() -> None:
    assert extract_video_id("https://youtu.be/abc12345678") == "abc12345678"


def test_extract_video_id_from_shorts_url() -> None:
    assert extract_video_id("https://www.youtube.com/shorts/abc12345678") == "abc12345678"


def test_extract_video_id_from_live_url_and_whitespace() -> None:
    assert extract_video_id("  https://www.youtube.com/live/abc12345678  ") == "abc12345678"


def test_extract_video_id_returns_none_for_playlist_url() -> None:
    assert extract_video_id("https://www.youtube.com/playlist?list=PLabc123") is None


def test_extract_playlist_id_from_rdam_path_and_whitespace() -> None:
    assert extract_playlist_id("  https://music.youtube.com/playlist/RDAMmix  ") == "RDAMmix"


def test_extract_playlist_id_prefers_query_param() -> None:
    url = "https://www.youtube.com/watch?v=abc&list=PLquery"
    assert extract_playlist_id(url) == "PLquery"


def test_extract_video_id_from_embed_and_v_paths() -> None:
    assert extract_video_id("https://www.youtube.com/embed/abc12345678") == "abc12345678"
    assert extract_video_id("https://www.youtube.com/v/abc12345678") == "abc12345678"


def test_extract_video_id_from_bare_id_path() -> None:
    assert extract_video_id("https://www.youtube.com/abc12345678") == "abc12345678"


def test_extract_video_id_returns_none_for_unrelated_url() -> None:
    assert extract_video_id("https://www.youtube.com/channel/UC123") is None
    assert extract_video_id("https://example.com/abc12345678") is None
    assert extract_video_id("not a url") is None
