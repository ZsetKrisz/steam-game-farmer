# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

from pathlib import Path

import pytest

from steam_game_farmer.cli import apply_overrides, build_parser, main
from steam_game_farmer.config import Config
from steam_game_farmer.errors import ConfigError


def test_apply_overrides() -> None:
    args = build_parser().parse_args(
        [
            "--username",
            "alice",
            "--mode",
            "fast",
            "--max-games",
            "5",
            "--check-interval",
            "10m",
            "--blacklist",
            "10,20",
            "--sort",
            "mostcards",
            "--idle-only-played",
        ]
    )
    config = Config()

    apply_overrides(config, args)

    assert config.username == "alice"
    assert config.mode == "fast"
    assert config.max_games == 5
    assert config.check_interval == 600
    assert config.blacklist == [10, 20]
    assert config.sort == "mostcards"
    assert config.idle_only_played is True


def test_apply_overrides_rejects_blacklist_and_whitelist() -> None:
    args = build_parser().parse_args(["--whitelist", "1"])
    config = Config(blacklist=[2])

    with pytest.raises(ConfigError, match="same time"):
        apply_overrides(config, args)


def test_main_prints_example_config(capsys) -> None:
    assert main(["--example-config"]) == 0
    output = capsys.readouterr().out
    assert 'mode = "multi"' in output
    assert "blacklist" in output


def test_main_missing_config_returns_error(capsys, tmp_path: Path) -> None:
    assert main(["--config", str(tmp_path / "nope.toml"), "--no-color"]) == 2
    assert "not found" in capsys.readouterr().out
