"""Install / control the systemd unit that runs ``navity worker``."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from navity.config import save_config
from navity.errors import ServiceError

SERVICE_NAME = "navity.service"


def _quote_exec_arg(value: str) -> str:
    if value and not any(ch.isspace() or ch in {'"', "'", "\\"} for ch in value):
        return value
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _environment_line(library_path: str | None) -> str:
    if not library_path:
        return ""
    value = library_path.replace("%", "%%")
    assignment = f"NAVITY_LIBRARY_PATH={value}"
    if any(ch.isspace() or ch in {'"', "'", "\\"} for ch in value):
        escaped = assignment.replace("\\", "\\\\").replace('"', '\\"')
        return f'Environment="{escaped}"\n'
    return f"Environment={assignment}\n"


def render_unit(
    *,
    python: str | None = None,
    system: bool = False,
    library_path: str | None = None,
) -> str:
    """Render a systemd unit running the queue worker with the current environment."""
    executable = _quote_exec_arg(python or sys.executable)
    wanted_by = "multi-user.target" if system else "default.target"
    library_env = _environment_line(library_path)
    return (
        "[Unit]\n"
        "Description=Navity YouTube Music download queue worker\n"
        "Wants=network-online.target\n"
        "After=network-online.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        f"ExecStart={executable} -m navity worker\n"
        "Restart=on-failure\n"
        "RestartSec=5\n"
        "Environment=PYTHONUNBUFFERED=1\n"
        f"{library_env}"
        "\n"
        "[Install]\n"
        f"WantedBy={wanted_by}\n"
    )


def unit_path(*, user: bool = True) -> Path:
    if user:
        config_home = os.environ.get("XDG_CONFIG_HOME")
        base = Path(config_home) if config_home else Path.home() / ".config"
        return base / "systemd" / "user" / SERVICE_NAME
    return Path("/etc/systemd/system") / SERVICE_NAME


def systemctl(
    args: list[str],
    *,
    user: bool = True,
    runner=subprocess.run,
    check: bool = True,
    capture_output: bool = True,
) -> subprocess.CompletedProcess:
    command = ["systemctl", *(["--user"] if user else []), *args]
    try:
        result = runner(command, capture_output=capture_output, text=True)
    except OSError as exc:
        raise ServiceError(f"Could not run systemctl: {exc}") from exc
    if check and result.returncode != 0:
        detail = (getattr(result, "stderr", "") or getattr(result, "stdout", "") or "").strip()
        raise ServiceError(
            f"systemctl {' '.join(args)} failed"
            + (f": {detail}" if detail else f" (exit {result.returncode})")
        )
    return result


def _write_unit(path: Path, content: str) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(content)
            os.replace(tmp_path, path)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise
    except OSError as exc:
        raise ServiceError(f"Could not write systemd unit {path}: {exc}") from exc


def install_service(
    *,
    library_path: str,
    user: bool = True,
    start: bool = True,
    python: str | None = None,
    runner=subprocess.run,
    config_path: Path | None = None,
) -> Path:
    """Write the service config + systemd unit, reload systemd and enable/start it."""
    config = save_config(library_path, config_path)
    path = unit_path(user=user)
    _write_unit(
        path,
        render_unit(python=python, system=not user, library_path=config.library_path),
    )
    systemctl(["daemon-reload"], user=user, runner=runner)
    args = ["enable", "--now", SERVICE_NAME] if start else ["enable", SERVICE_NAME]
    systemctl(args, user=user, runner=runner)
    return path


def uninstall_service(*, user: bool = True, runner=subprocess.run) -> Path:
    """Disable / stop the service and remove its unit file."""
    path = unit_path(user=user)
    if path.exists():
        systemctl(
            ["disable", "--now", SERVICE_NAME],
            user=user,
            runner=runner,
            check=False,
        )
        try:
            path.unlink()
        except OSError as exc:
            raise ServiceError(f"Could not remove systemd unit {path}: {exc}") from exc
        systemctl(
            ["daemon-reload"],
            user=user,
            runner=runner,
            check=False,
        )
    return path


def control_service(
    action: str,
    *,
    user: bool = True,
    runner=subprocess.run,
) -> subprocess.CompletedProcess:
    if action not in {"start", "stop", "restart", "status"}:
        raise ServiceError(f"Unknown service action: {action}")
    return systemctl(
        [action, SERVICE_NAME],
        user=user,
        runner=runner,
        check=action != "status",
        capture_output=True,
    )
