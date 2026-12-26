"""Tests for systemd unit rendering and service management."""

from types import SimpleNamespace

import pytest

from navity import systemd
from navity.errors import ServiceError


class FakeRunner:
    def __init__(self, returncode: int = 0, stderr: str = "") -> None:
        self.calls: list[list[str]] = []
        self.returncode = returncode
        self.stderr = stderr

    def __call__(self, command, capture_output=True, text=True):
        self.calls.append(command)
        return SimpleNamespace(
            returncode=self.returncode,
            stdout="",
            stderr=self.stderr,
        )


def test_render_unit_contains_worker_command_and_restart() -> None:
    unit = systemd.render_unit(python="/usr/bin/python3", system=False)
    assert "ExecStart=/usr/bin/python3 -m navity worker" in unit
    assert "Restart=on-failure" in unit
    assert "WantedBy=default.target" in unit
    assert "NAVITY_LIBRARY_PATH" not in unit


def test_render_unit_includes_library_path_environment() -> None:
    unit = systemd.render_unit(python="/usr/bin/python3", library_path="/srv/music")
    assert "Environment=NAVITY_LIBRARY_PATH=/srv/music" in unit
    spaced = systemd.render_unit(library_path="/srv/my music")
    assert 'Environment="NAVITY_LIBRARY_PATH=/srv/my music"' in spaced
    percent = systemd.render_unit(library_path="/srv/100%")
    assert "Environment=NAVITY_LIBRARY_PATH=/srv/100%%" in percent


def test_render_unit_quotes_python_path_and_uses_system_target() -> None:
    unit = systemd.render_unit(python="/opt/my venv/bin/python", system=True)
    assert 'ExecStart="/opt/my venv/bin/python" -m navity worker' in unit
    assert "WantedBy=multi-user.target" in unit


def test_unit_path_user_respects_xdg_config_home(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert systemd.unit_path(user=True) == tmp_path / "systemd" / "user" / "navity.service"
    assert systemd.unit_path(user=False) == systemd.Path("/etc/systemd/system/navity.service")


def test_install_service_writes_config_and_unit_and_enables_now(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    runner = FakeRunner()
    config_path = tmp_path / "state" / "config.json"
    path = systemd.install_service(
        library_path="/srv/music",
        user=True,
        start=True,
        python="/bin/python",
        runner=runner,
        config_path=config_path,
    )
    assert path == tmp_path / "systemd" / "user" / "navity.service"
    unit = path.read_text(encoding="utf-8")
    assert "ExecStart=/bin/python -m navity worker" in unit
    assert "Environment=NAVITY_LIBRARY_PATH=/srv/music" in unit
    assert config_path.exists()
    assert '"/srv/music"' in config_path.read_text(encoding="utf-8")
    assert runner.calls == [
        ["systemctl", "--user", "daemon-reload"],
        ["systemctl", "--user", "enable", "--now", "navity.service"],
    ]


def test_install_service_no_start_only_enables(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(systemd, "unit_path", lambda *, user=True: tmp_path / "navity.service")
    runner = FakeRunner()
    path = systemd.install_service(
        library_path="/srv/music",
        user=False,
        start=False,
        runner=runner,
        config_path=tmp_path / "config.json",
    )
    assert path == tmp_path / "navity.service"
    assert "WantedBy=multi-user.target" in path.read_text(encoding="utf-8")
    assert runner.calls == [
        ["systemctl", "daemon-reload"],
        ["systemctl", "enable", "navity.service"],
    ]


def test_install_service_reports_systemctl_failure(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    runner = FakeRunner(returncode=1, stderr="no user bus")
    with pytest.raises(ServiceError, match="no user bus"):
        systemd.install_service(
            library_path="/srv/music",
            user=True,
            runner=runner,
            config_path=tmp_path / "config.json",
        )


def test_uninstall_service_removes_unit_even_if_disable_fails(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    path = systemd.unit_path(user=True)
    path.parent.mkdir(parents=True)
    path.write_text("unit", encoding="utf-8")
    runner = FakeRunner(returncode=1, stderr="inactive")
    result = systemd.uninstall_service(user=True, runner=runner)
    assert result == path
    assert not path.exists()
    assert runner.calls == [
        ["systemctl", "--user", "disable", "--now", "navity.service"],
        ["systemctl", "--user", "daemon-reload"],
    ]


def test_control_service_actions_and_errors() -> None:
    runner = FakeRunner(returncode=3, stderr="inactive")
    result = systemd.control_service("status", user=True, runner=runner)
    assert result.returncode == 3
    assert runner.calls == [["systemctl", "--user", "status", "navity.service"]]

    with pytest.raises(ServiceError):
        systemd.control_service("start", user=True, runner=FakeRunner(returncode=1))
    with pytest.raises(ServiceError):
        systemd.control_service("bogus", user=True, runner=runner)


def test_systemctl_missing_binary_raises_service_error() -> None:
    def missing(*args, **kwargs):
        raise FileNotFoundError("systemctl")

    with pytest.raises(ServiceError, match="Could not run systemctl"):
        systemd.systemctl(["daemon-reload"], runner=missing)
