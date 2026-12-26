"""Tests for the persistent service configuration."""

import json

import pytest

from navity import config
from navity.errors import ConfigError


def test_save_and_load_config_roundtrip(tmp_path) -> None:
    path = tmp_path / "config.json"
    assert config.load_config(path) is None
    saved = config.save_config("/srv/music", path)
    assert saved.library_path == "/srv/music"
    loaded = config.load_config(path)
    assert loaded is not None
    assert loaded.library_path == "/srv/music"
    assert loaded.version == config.CONFIG_SCHEMA_VERSION
    assert config.configured_library_path(path) == "/srv/music"


def test_save_config_requires_non_empty_path(tmp_path) -> None:
    with pytest.raises(ConfigError):
        config.save_config("  ", tmp_path / "config.json")


def test_load_config_rejects_corrupt_and_newer_files(tmp_path) -> None:
    path = tmp_path / "config.json"
    path.write_text("{bad", encoding="utf-8")
    with pytest.raises(ConfigError, match="Could not read service config"):
        config.load_config(path)

    path.write_text(
        json.dumps({"version": 99, "library_path": "/srv/music"}),
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="newer version"):
        config.load_config(path)


def test_configured_library_path_falls_back_to_environment(tmp_path) -> None:
    path = tmp_path / "missing.json"
    assert (
        config.configured_library_path(path, environ={"NAVITY_LIBRARY_PATH": "/env/music"})
        == "/env/music"
    )
    with pytest.raises(ConfigError, match="No library path configured"):
        config.configured_library_path(path, environ={})


def test_configured_library_path_prefers_config_over_environment(tmp_path) -> None:
    path = tmp_path / "config.json"
    config.save_config("/srv/config-music", path)
    assert (
        config.configured_library_path(path, environ={"NAVITY_LIBRARY_PATH": "/env/music"})
        == "/srv/config-music"
    )
