# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Configuration loading (TOML) and validation."""

from __future__ import annotations

import os
import re
import sys
import tomllib
from dataclasses import dataclass, field, fields
from pathlib import Path
from typing import Any

from .errors import ConfigError

CONFIG_DIR_NAME = "steam-game-farmer"
CONFIG_FILE_NAME = "config.toml"

MODES = ("single", "multi", "fast")
SORTS = ("default", "mostcards", "leastcards")

_DURATION_KEYS = {
    "check_interval",
    "short_check_interval",
    "fast_cycle",
    "fast_solo",
    "resume_delay",
}
_APP_ID_KEYS = {"blacklist", "whitelist"}
_INT_KEYS = {"max_games"}
_BOOL_KEYS = {"idle_only_played", "invisible"}
_STR_KEYS = {"username", "mode", "sort", "update_url", "translation_url"}

_UNIT_SECONDS = {"h": 3600, "m": 60, "s": 1}
_DURATION_PART = re.compile(r"(\d+(?:\.\d+)?)\s*([hms])")


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME")
    if base:
        return Path(base) / CONFIG_DIR_NAME
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if appdata:
            return Path(appdata) / CONFIG_DIR_NAME
    return Path.home() / ".config" / CONFIG_DIR_NAME


def default_config_path() -> Path:
    return config_dir() / CONFIG_FILE_NAME


def parse_duration(value: Any, key: str = "duration") -> int:
    """Parse seconds (int) or strings like ``900``, ``15m``, ``1h30m``."""
    if isinstance(value, bool):
        raise ConfigError(f"{key} must be a duration, not a boolean")
    if isinstance(value, (int, float)):
        seconds = int(value)
    elif isinstance(value, str):
        text = value.strip().lower()
        if re.fullmatch(r"\d+", text):
            seconds = int(text)
        else:
            parts = _DURATION_PART.findall(text)
            if not parts or _DURATION_PART.sub("", text).strip():
                raise ConfigError(
                    f"{key}: cannot parse duration {value!r} "
                    "(use seconds or forms like 30s, 15m, 1h30m)"
                )
            seconds = int(sum(float(n) * _UNIT_SECONDS[unit] for n, unit in parts))
    else:
        raise ConfigError(f"{key} must be a duration, got {type(value).__name__}")

    if seconds <= 0:
        raise ConfigError(f"{key} must be greater than zero")
    return seconds


def parse_app_ids(value: Any, key: str = "app ids") -> list[int]:
    """Normalise app ids from TOML values or CLI strings to a sorted list."""
    if isinstance(value, (str, int)) and not isinstance(value, bool):
        value = [value]
    if not isinstance(value, list):
        raise ConfigError(f"{key} must be a list of app ids or a comma separated string")

    result: list[int] = []
    for item in value:
        if isinstance(item, bool):
            raise ConfigError(f"{key}: {item!r} is not an app id")
        if isinstance(item, int):
            result.append(item)
        elif isinstance(item, str):
            for chunk in item.split(","):
                chunk = chunk.strip()
                if not chunk:
                    continue
                try:
                    result.append(int(chunk))
                except ValueError as exc:
                    raise ConfigError(f"{key}: {chunk!r} is not a numeric app id") from exc
        else:
            raise ConfigError(f"{key}: {item!r} is not an app id")

    if any(app_id <= 0 for app_id in result):
        raise ConfigError(f"{key}: app ids must be positive")
    return sorted(set(result))


@dataclass
class Config:
    username: str = ""
    mode: str = "multi"
    max_games: int = 30
    check_interval: int = 900
    short_check_interval: int = 300
    fast_cycle: int = 300
    fast_solo: int = 5
    resume_delay: int = 20
    blacklist: list[int] = field(default_factory=list)
    whitelist: list[int] = field(default_factory=list)
    idle_only_played: bool = False
    invisible: bool = True
    update_url: str = (
        "https://raw.githubusercontent.com/ZsetKrisz/steam-game-farmer/main/latest.json"
    )
    translation_url: str = (
        "https://raw.githubusercontent.com/ZsetKrisz/steam-game-farmer"
        "/main/translations/index.json"
    )
    sort: str = "default"

    def validate(self) -> None:
        if self.mode not in MODES:
            raise ConfigError(f"mode must be one of {', '.join(MODES)}")
        if self.sort not in SORTS:
            raise ConfigError(f"sort must be one of {', '.join(SORTS)}")
        if not 1 <= self.max_games <= 32:
            raise ConfigError("max_games must be between 1 and 32 (Steam's limit)")
        for key in _DURATION_KEYS:
            if getattr(self, key) <= 0:
                raise ConfigError(f"{key} must be greater than zero")
        if self.blacklist and self.whitelist:
            raise ConfigError("blacklist and whitelist cannot be used at the same time")


def load_config(path: Path | None = None) -> tuple[Config, Path]:
    """Load the TOML config. Missing files yield defaults."""
    config_path = Path(path).expanduser() if path is not None else default_config_path()
    config = Config()

    if not config_path.exists():
        if path is not None:
            raise ConfigError(f"Config file not found: {config_path}")
        config.validate()
        return config, config_path

    try:
        with config_path.open("rb") as handle:
            data = tomllib.load(handle)
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"Could not parse {config_path}: {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"Could not read {config_path}: {exc}") from exc

    known = {item.name for item in fields(Config)}
    unknown = sorted(set(data) - known)
    if unknown:
        raise ConfigError(
            f"Unknown option(s) in {config_path}: {', '.join(unknown)}"
        )

    for key, value in data.items():
        if key in _DURATION_KEYS:
            value = parse_duration(value, key)
        elif key in _APP_ID_KEYS:
            value = parse_app_ids(value, key)
        elif key in _INT_KEYS:
            if isinstance(value, bool) or not isinstance(value, int):
                raise ConfigError(f"{key} must be an integer")
        elif key in _BOOL_KEYS:
            if not isinstance(value, bool):
                raise ConfigError(f"{key} must be true or false")
        elif key in _STR_KEYS and not isinstance(value, str):
            raise ConfigError(f"{key} must be a string")
        setattr(config, key, value)

    config.validate()
    return config, config_path


SAMPLE_CONFIG = """\
# ~/.config/steam-game-farmer/config.toml
username = "your_steam_account"

mode = "multi"              # single | multi | fast
max_games = 30              # Steam allows at most 32 games at once
check_interval = "15m"      # how long to idle before re-checking drops
short_check_interval = "5m" # re-check interval when only one drop is left
fast_cycle = "5m"           # fast mode: simultaneous idling period
fast_solo = 5               # fast mode: seconds per solo game burst
resume_delay = "20s"        # wait after your Steam client stops playing

blacklist = [730, 440]       # never idle these app ids
whitelist = []              # if set, only idle these app ids
idle_only_played = false    # only idle games that have been played before
invisible = true            # appear offline in chat while idling
update_url = "https://raw.githubusercontent.com/ZsetKrisz/steam-game-farmer/main/latest.json"
translation_url = "https://raw.githubusercontent.com/ZsetKrisz/steam-game-farmer/main/translations/index.json"
sort = "default"            # default | mostcards | leastcards
"""
