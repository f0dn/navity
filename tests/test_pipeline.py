"""CLI tests for the queue-aware pipeline CLI."""

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from navity import paths
from navity import queue as queue_store
from navity.config import save_config
from navity.errors import InvalidInputError
from navity.pipeline import build_parser, run
from navity.progress import ProgressTracker


def test_parser_accepts_add_url_without_library_path() -> None:
    parser = build_parser()
    args = parser.parse_args(["add", "https://www.youtube.com/watch?v=PLabc"])
    assert args.command == "add"
    assert args.url == "https://www.youtube.com/watch?v=PLabc"
    assert not hasattr(args, "library_path")


def test_run_resolves_downloads_and_writes_library(isolated_state, capsys) -> None:
    save_config("/tmp/navidrome-library", paths.SERVICE_CONFIG_FILE)
    resolution = MagicMock()
    with (
        patch("navity.pipeline.resolve.phase_resolve", return_value=resolution) as mock_resolve,
        patch("navity.pipeline.download.phase_download") as mock_download,
        patch(
            "navity.pipeline.library.phase_library", return_value=Path("/tmp/lib")
        ) as mock_library,
    ):
        run(["run", "https://www.youtube.com/playlist?list=PLabc"])

    mock_resolve.assert_called_once()
    assert mock_resolve.call_args.args == ("https://www.youtube.com/playlist?list=PLabc",)
    tracker = mock_resolve.call_args.kwargs["progress"]
    assert isinstance(tracker, ProgressTracker)
    mock_download.assert_called_once_with(resolution, progress=tracker)
    mock_library.assert_called_once_with(resolution, "/tmp/navidrome-library", progress=tracker)
    assert "Navidrome library written" in capsys.readouterr().out


def test_run_requires_configured_library(isolated_state) -> None:
    with pytest.raises(SystemExit) as excinfo:
        run(["run", "https://example.com/nope"])
    assert excinfo.value.code == 1


def test_run_reports_navity_error_and_exits(isolated_state) -> None:
    save_config("/tmp/lib", paths.SERVICE_CONFIG_FILE)
    with (
        patch("navity.pipeline.resolve.phase_resolve", side_effect=InvalidInputError("bad url")),
        pytest.raises(SystemExit) as excinfo,
    ):
        run(["run", "https://example.com/nope"])
    assert excinfo.value.code == 1


def test_run_reports_unexpected_error_and_exits(isolated_state) -> None:
    save_config("/tmp/lib", paths.SERVICE_CONFIG_FILE)
    with (
        patch("navity.pipeline.resolve.phase_resolve", side_effect=RuntimeError("boom")),
        pytest.raises(SystemExit) as excinfo,
    ):
        run(["run", "https://example.com/nope"])
    assert excinfo.value.code == 1


def test_run_requires_a_command() -> None:
    with pytest.raises(SystemExit) as excinfo:
        run([])
    assert excinfo.value.code == 2


def test_cli_add_enqueues_job(isolated_state, capsys) -> None:
    run(["add", "https://www.youtube.com/watch?v=s1"])
    out = capsys.readouterr().out
    assert "Queued job" in out
    store = queue_store.default_store()
    jobs = store.list_jobs()
    assert len(jobs) == 1
    assert jobs[0].url == "https://www.youtube.com/watch?v=s1"
    assert jobs[0].status == "queued"


def test_cli_list_and_status_json(isolated_state, capsys) -> None:
    store = queue_store.default_store()
    job = store.add_job("https://www.youtube.com/watch?v=s1")
    capsys.readouterr()

    run(["list"])
    listed = capsys.readouterr().out
    assert job.id in listed
    assert "queued" in listed

    run(["list", "--json"])
    assert job.id in capsys.readouterr().out

    run(["status", job.id])
    detail = capsys.readouterr().out
    assert job.id in detail
    assert "Status: queued" in detail

    run(["status", "--json"])
    summary = capsys.readouterr().out
    assert '"queued": 1' in summary


def test_cli_retry_and_remove(isolated_state, capsys) -> None:
    store = queue_store.default_store()
    job = store.add_job("https://www.youtube.com/watch?v=s1")
    store.claim_next_job()
    store.fail_job(job.id, "network down")
    capsys.readouterr()

    run(["retry", job.id])
    assert "Requeued job" in capsys.readouterr().out
    assert store.get_job(job.id).status == "queued"

    run(["remove", job.id])
    assert "Removed job" in capsys.readouterr().out
    assert store.get_job(job.id) is None


def test_cli_unknown_job_exits_nonzero(isolated_state) -> None:
    with pytest.raises(SystemExit) as excinfo:
        run(["status", "missing"])
    assert excinfo.value.code == 1


def test_cli_worker_invokes_queue_worker(isolated_state) -> None:
    with patch("navity.pipeline.worker.run_worker") as mock_worker:
        run(["worker", "--once", "--poll-interval", "0.25"])
    mock_worker.assert_called_once_with(once=True, poll_interval=0.25, show_progress=False)


def test_cli_service_unit_prints_systemd_unit(isolated_state, capsys) -> None:
    run(["service", "unit"])
    out = capsys.readouterr().out
    assert "[Unit]" in out
    assert "-m navity worker" in out


def test_cli_service_unit_includes_library_path(capsys) -> None:
    run(["service", "unit", "/srv/music"])
    out = capsys.readouterr().out
    assert "Environment=NAVITY_LIBRARY_PATH=/srv/music" in out


def test_cli_service_install_uses_systemd_module(isolated_state, capsys) -> None:
    with patch("navity.pipeline.systemd.install_service", return_value=Path("/u")) as mock:
        run(["service", "install", "/srv/music", "--system", "--no-start"])
    mock.assert_called_once_with(library_path="/srv/music", user=False, start=False)
    assert "Installed systemd unit" in capsys.readouterr().out


def test_cli_service_install_accepts_library_option(isolated_state) -> None:
    with patch("navity.pipeline.systemd.install_service", return_value=Path("/u")) as mock:
        run(["service", "install", "--library", "/srv/music"])
    mock.assert_called_once_with(library_path="/srv/music", user=True, start=True)


def test_cli_service_install_requires_library_path(isolated_state) -> None:
    with pytest.raises(SystemExit) as excinfo:
        run(["service", "install"])
    assert excinfo.value.code == 1


def test_cli_service_control_forwards_action() -> None:
    result = MagicMock(stdout="active\n", stderr="", returncode=0)
    with patch("navity.pipeline.systemd.control_service", return_value=result) as mock:
        run(["service", "status"])
    mock.assert_called_once_with("status", user=True)


def test_cli_discover_toggles_setting(isolated_state, capsys) -> None:
    save_config("/tmp/lib", paths.SERVICE_CONFIG_FILE)

    run(["discover", "on"])
    assert "Discovery: on" in capsys.readouterr().out
    assert queue_store.default_store().config_path.exists()
    from navity.config import load_config

    assert load_config(paths.SERVICE_CONFIG_FILE).discover is True

    run(["discover"])
    assert "Discovery: on" in capsys.readouterr().out

    run(["discover", "off"])
    assert "Discovery: off" in capsys.readouterr().out
    assert load_config(paths.SERVICE_CONFIG_FILE).discover is False


def test_cli_discover_requires_configured_library(isolated_state) -> None:
    with pytest.raises(SystemExit) as excinfo:
        run(["discover", "on"])
    assert excinfo.value.code == 1
