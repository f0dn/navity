"""CLI tests for the pipeline."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from navity.errors import InvalidInputError
from navity.pipeline import build_parser, run
from navity.progress import ProgressTracker


def test_parser_accepts_any_youtube_url_and_library() -> None:
    parser = build_parser()
    args = parser.parse_args(["https://www.youtube.com/watch?v=PLabc", "/tmp/navidrome-library"])
    assert args.url == "https://www.youtube.com/watch?v=PLabc"
    assert args.library_path == "/tmp/navidrome-library"


def test_run_resolves_downloads_and_writes_library(capsys) -> None:
    resolution = MagicMock()
    with (
        patch("navity.pipeline.resolve.phase_resolve", return_value=resolution) as mock_resolve,
        patch("navity.pipeline.download.phase_download") as mock_download,
        patch(
            "navity.pipeline.library.phase_library", return_value=Path("/tmp/lib")
        ) as mock_library,
    ):
        run(["https://www.youtube.com/playlist?list=PLabc", "/tmp/navidrome-library"])

    mock_resolve.assert_called_once()
    assert mock_resolve.call_args.args == ("https://www.youtube.com/playlist?list=PLabc",)
    tracker = mock_resolve.call_args.kwargs["progress"]
    assert isinstance(tracker, ProgressTracker)
    mock_download.assert_called_once_with(resolution, progress=tracker)
    mock_library.assert_called_once_with(resolution, "/tmp/navidrome-library", progress=tracker)
    assert "Navidrome library written" in capsys.readouterr().out


def test_run_reports_navity_error_and_exits() -> None:
    with (
        patch("navity.pipeline.resolve.phase_resolve", side_effect=InvalidInputError("bad url")),
        pytest.raises(SystemExit) as excinfo,
    ):
        run(["https://example.com/nope", "/tmp/lib"])
    assert excinfo.value.code == 1


def test_run_reports_unexpected_error_and_exits() -> None:
    with (
        patch("navity.pipeline.resolve.phase_resolve", side_effect=RuntimeError("boom")),
        pytest.raises(SystemExit) as excinfo,
    ):
        run(["https://example.com/nope", "/tmp/lib"])
    assert excinfo.value.code == 1


def test_run_requires_url_and_library() -> None:
    with pytest.raises(SystemExit) as excinfo:
        run([])
    assert excinfo.value.code == 2
