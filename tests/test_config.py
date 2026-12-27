# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

from pathlib import Path

import pytest

from steam_game_farmer.config import load_config, parse_app_ids, parse_duration
from steam_game_farmer.errors import ConfigError


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (900, 900),
        ("900", 900),
        ("15m", 900),
        ("1h30m", 5400),
        ("1.5h", 5400),
        ("30s", 30),
        ("1h 2m 3s", 3723),
    ],
)
def test_parse_duration(value, expected) -> None:
    assert parse_duration(value) == expected


@pytest.mark.parametrize("value", ["", "abc", "15 minutes", 0, -5, True, None])
def test_parse_duration_rejects_invalid(value) -> None:
    with pytest.raises(ConfigError):
        parse_duration(value)


def test_parse_app_ids() -> None:
    assert parse_app_ids([730, "440, 570", 730]) == [440, 570, 730]
    assert parse_app_ids("10,20") == [10, 20]


@pytest.mark.parametrize("value", [["abc"], [0], [-1], [True], [object()]])
def test_parse_app_ids_rejects_invalid(value) -> None:
    with pytest.raises(ConfigError):
        parse_app_ids(value)


def test_load_config_reads_toml(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text(
        """
        username = "alice"
        mode = "single"
        max_games = 5
        check_interval = "10m"
        fast_solo = "7s"
        blacklist = [730, "440"]
        idle_only_played = true
        invisible = false
        sort = "mostcards"
        """,
        encoding="utf-8",
    )

    config, loaded_path = load_config(path)

    assert loaded_path == path
    assert config.username == "alice"
    assert config.mode == "single"
    assert config.max_games == 5
    assert config.check_interval == 600
    assert config.fast_solo == 7
    assert config.blacklist == [440, 730]
    assert config.idle_only_played is True
    assert config.invisible is False
    assert config.sort == "mostcards"


def test_load_config_missing_default_file_is_fine(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    config, path = load_config()
    assert path == tmp_path / "steam-game-farmer" / "config.toml"
    assert config.mode == "multi"


def test_load_config_missing_explicit_file_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.toml")


def test_load_config_rejects_unknown_keys(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('mdoe = "fast"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="Unknown option"):
        load_config(path)


def test_load_config_rejects_bad_values(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text('mode = "warp"\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="mode"):
        load_config(path)


def test_load_config_rejects_blacklist_and_whitelist(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("blacklist = [1]\nwhitelist = [2]\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="same time"):
        load_config(path)


def test_load_config_rejects_more_than_steam_limit(tmp_path: Path) -> None:
    path = tmp_path / "config.toml"
    path.write_text("max_games = 33\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="32"):
        load_config(path)


def test_config_dir_on_windows(monkeypatch, tmp_path: Path) -> None:
    from steam_game_farmer.config import config_dir

    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr("sys.platform", "win32")

    assert config_dir() == tmp_path / "steam-game-farmer"


def test_config_dir_on_linux(monkeypatch, tmp_path: Path) -> None:
    from steam_game_farmer.config import config_dir

    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setattr("sys.platform", "linux")
    monkeypatch.setattr("pathlib.Path.home", classmethod(lambda cls: tmp_path))

    assert config_dir() == tmp_path / ".config" / "steam-game-farmer"
