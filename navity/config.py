"""Persistent service configuration (library path and automatic discovery)."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from pydantic import BaseModel, Field, ValidationError

from navity import paths
from navity.errors import ConfigError

CONFIG_SCHEMA_VERSION = 1


class ServiceConfig(BaseModel):
    version: int = CONFIG_SCHEMA_VERSION
    library_path: str = Field(min_length=1)
    discover: bool = False


def _atomic_write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def load_config(config_path: Path | None = None) -> ServiceConfig | None:
    """Load the service config, returning ``None`` when it has not been written yet."""
    path = Path(config_path) if config_path is not None else paths.SERVICE_CONFIG_FILE
    if not path.exists():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        config = ServiceConfig.model_validate(raw)
    except (OSError, ValueError, ValidationError) as exc:
        raise ConfigError(f"Could not read service config {path}: {exc}") from exc
    if config.version > CONFIG_SCHEMA_VERSION:
        raise ConfigError(
            f"Service config at {path} has newer version v{config.version} "
            f"(this Navity supports v{CONFIG_SCHEMA_VERSION})"
        )
    config.version = CONFIG_SCHEMA_VERSION
    return config


def _save_config_model(config: ServiceConfig, path: Path) -> ServiceConfig:
    try:
        _atomic_write_json(path, config.model_dump(mode="json"))
    except OSError as exc:
        raise ConfigError(f"Could not write service config {path}: {exc}") from exc
    return config


def save_config(
    library_path: str | Path,
    config_path: Path | None = None,
    *,
    discover: bool | None = None,
) -> ServiceConfig:
    """Persist the library path used by the worker and foreground ``run`` command.

    When ``discover`` is omitted an existing discovery preference is preserved.
    """
    library = str(library_path).strip()
    if not library:
        raise ConfigError("A library path is required")
    path = Path(config_path) if config_path is not None else paths.SERVICE_CONFIG_FILE
    if discover is None:
        existing = None
        try:
            existing = load_config(path)
        except ConfigError:
            existing = None
        discover = existing.discover if existing is not None else False
    config = ServiceConfig(library_path=library, discover=bool(discover))
    return _save_config_model(config, path)


def set_discover(enabled: bool, config_path: Path | None = None) -> ServiceConfig:
    """Turn automatic related-album discovery on/off, preserving the library path."""
    path = Path(config_path) if config_path is not None else paths.SERVICE_CONFIG_FILE
    config = load_config(path)
    if config is None:
        raise ConfigError(
            "No library path configured; run `navity service install <library_path>` first"
        )
    updated = config.model_copy(update={"discover": bool(enabled)})
    return _save_config_model(updated, path)


def configured_library_path(
    config_path: Path | None = None,
    *,
    environ: dict[str, str] | None = None,
) -> str:
    """Return the configured library path.

    The persisted service config is authoritative; ``NAVITY_LIBRARY_PATH`` is accepted
    as a fallback for manual/unit-file deployments.
    """
    path = Path(config_path) if config_path is not None else paths.SERVICE_CONFIG_FILE
    config = load_config(path)
    if config is not None and config.library_path.strip():
        return config.library_path
    env = os.environ if environ is None else environ
    env_library = (env.get("NAVITY_LIBRARY_PATH") or "").strip()
    if env_library:
        return env_library
    raise ConfigError(
        "No library path configured; run `navity service install <library_path>` first"
    )
