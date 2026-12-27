# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Command line entry point."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from . import __version__
from .badges import CommunityBadgeSource
from .blacklist import blacklist_file, load_blacklist
from .config import (
    MODES,
    SAMPLE_CONFIG,
    SORTS,
    Config,
    config_dir,
    load_config,
    parse_app_ids,
    parse_duration,
)
from .console import Console
from .engine import IdleEngine, select_badges
from .errors import BadgeSourceError, ConfigError, SteamLoginError
from .i18n import current_language, setup
from .logging_setup import setup_logging
from .manual import load_manual
from .state import append_history, load_history
from .steam_client import SteamBackend
from .updater import (
    UpdateError,
    check_for_update,
    install_hint,
    install_type,
)


def _enable_utf8_output() -> None:
    """Keep non-ASCII text intact on Windows code pages."""
    if sys.platform != "win32":
        return
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="steam-game-farmer",
        description=(
            "Idle your Steam games to collect trading card drops on Linux."
        ),
    )
    parser.add_argument("--config", type=Path, help="path to config.toml")
    parser.add_argument("--username", help="Steam account name")
    credentials = parser.add_mutually_exclusive_group()
    credentials.add_argument(
        "--password-stdin",
        action="store_true",
        help="read the Steam password from stdin (default: prompt or $STEAM_PASSWORD)",
    )
    credentials.add_argument(
        "--cookies",
        metavar="COOKIE",
        help=(
            "log in with browser cookies, e.g. "
            "'sessionid=...; steamLoginSecure=...' (prefer --cookies-stdin)"
        ),
    )
    credentials.add_argument(
        "--cookies-stdin",
        action="store_true",
        help="read browser cookies from stdin",
    )
    parser.add_argument("--mode", choices=MODES, help="idling mode")
    parser.add_argument("--max-games", type=int, metavar="N", help="max games idled at once (1-32)")
    parser.add_argument("--check-interval", metavar="DURATION", help="e.g. 15m or 900")
    parser.add_argument("--short-check-interval", metavar="DURATION", help="check interval for the last drop")
    parser.add_argument("--fast-cycle", metavar="DURATION", help="fast mode: simultaneous idle period")
    parser.add_argument("--fast-solo", metavar="DURATION", help="fast mode: seconds per solo burst")
    parser.add_argument(
        "--resume-delay",
        metavar="DURATION",
        help="wait after your Steam client stops playing before resuming",
    )
    parser.add_argument(
        "--blacklist",
        action="append",
        metavar="APPID[,APPID...]",
        help="never idle these app ids (overrides config)",
    )
    parser.add_argument(
        "--whitelist",
        action="append",
        metavar="APPID[,APPID...]",
        help="only idle these app ids (overrides config)",
    )
    parser.add_argument("--sort", choices=SORTS, help="order in which games are idled")
    parser.add_argument(
        "--farm",
        action="append",
        metavar="APPID[,APPID...]",
        help="farm these app ids without badge checks (game time boost)",
    )
    parser.add_argument(
        "--minutes",
        type=int,
        metavar="N",
        help="stop boosting after N minutes (default: until stopped)",
    )
    parser.add_argument(
        "--stats",
        action="store_true",
        help="show the session statistics and exit",
    )
    parser.add_argument(
        "--check-updates",
        action="store_true",
        help="check for a new version (needs update_url) and exit",
    )
    parser.add_argument(
        "--manual", action="store_true", help="print the manual and exit"
    )
    parser.add_argument(
        "--no-save-login",
        action="store_true",
        help="do not save the login session token",
    )
    parser.add_argument(
        "--idle-only-played",
        action="store_true",
        default=None,
        help="only idle games that already have playtime",
    )
    visibility = parser.add_mutually_exclusive_group()
    visibility.add_argument(
        "--invisible",
        dest="invisible",
        action="store_true",
        default=None,
        help="appear offline in chat while idling (default)",
    )
    visibility.add_argument(
        "--no-invisible",
        dest="invisible",
        action="store_false",
        help="keep your normal chat status while idling",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="log in, list what would be idled and exit",
    )
    parser.add_argument(
        "--example-config",
        action="store_true",
        help="print a sample config.toml and exit",
    )
    parser.add_argument("--no-color", action="store_true", help="disable ANSI colours")
    parser.add_argument("--lang", help="UI language, e.g. hu or en (default: system locale)")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def apply_overrides(config: Config, args: argparse.Namespace) -> None:
    if args.username:
        config.username = args.username
    if args.mode:
        config.mode = args.mode
    if args.max_games is not None:
        config.max_games = args.max_games
    if args.check_interval is not None:
        config.check_interval = parse_duration(args.check_interval, "check_interval")
    if args.short_check_interval is not None:
        config.short_check_interval = parse_duration(
            args.short_check_interval, "short_check_interval"
        )
    if args.fast_cycle is not None:
        config.fast_cycle = parse_duration(args.fast_cycle, "fast_cycle")
    if args.fast_solo is not None:
        config.fast_solo = parse_duration(args.fast_solo, "fast_solo")
    if args.resume_delay is not None:
        config.resume_delay = parse_duration(args.resume_delay, "resume_delay")
    if args.blacklist is not None:
        config.blacklist = parse_app_ids(args.blacklist, "blacklist")
    if args.whitelist is not None:
        config.whitelist = parse_app_ids(args.whitelist, "whitelist")
    if args.sort:
        config.sort = args.sort
    if args.idle_only_played:
        config.idle_only_played = True
    if args.invisible is not None:
        config.invisible = args.invisible
    config.validate()


def _record_history(console: Console, mode: str, stats) -> None:
    if stats.elapsed <= 0:
        return
    try:
        append_history(
            {
                "when": time.strftime("%Y-%m-%d %H:%M"),
                "mode": mode,
                "cards": stats.cards_dropped,
                "seconds": round(stats.elapsed),
            }
        )
    except OSError as exc:
        console.warn(
            f"Could not save the session history: {exc}"
        )


def _resolve_username(config: Config) -> str:
    if config.username:
        return config.username
    try:
        username = input("Steam username: ").strip()
    except EOFError as exc:
        raise ConfigError(
            "No Steam username given. Use --username or set username in config.toml."
        ) from exc
    if not username:
        raise ConfigError("A Steam username is required.")
    return username


def run(config: Config, config_path: Path, args: argparse.Namespace, console: Console) -> int:
    console.banner(__version__)
    if config_path.exists():
        console.info(f"Using config: {config_path}")

    cookie_text = None
    if args.cookies:
        cookie_text = args.cookies
    elif args.cookies_stdin:
        cookie_text = sys.stdin.readline().strip()
        if not cookie_text:
            raise ConfigError("No cookies received on stdin.")

    username = "" if cookie_text else _resolve_username(config)

    password = None
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\n")
        if not password:
            raise ConfigError("No password received on stdin.")

    # The GUI keeps its blacklist in a file - share it.
    config.blacklist = sorted(set(config.blacklist) | load_blacklist(blacklist_file()))

    backend = SteamBackend(
        config_dir(),
        console,
        resume_delay=config.resume_delay,
        save_token=not args.no_save_login,
    )
    try:
        if cookie_text:
            backend.login_with_cookies(cookie_text)
        else:
            backend.login(username, password)
        if config.invisible:
            backend.set_invisible()

        if args.farm is not None:
            app_ids = parse_app_ids(args.farm, "farm")
            duration = args.minutes * 60 if args.minutes else None
            engine = IdleEngine(
                backend,
                None,
                config,
                console,
                sleep=backend.wait,
                paused=backend.idle_paused,
            )
            stats = engine.run_farmer(app_ids, duration)
            _record_history(console, "boost", stats)
            return 0

        source = CommunityBadgeSource(backend.web_session())

        if args.dry_run:
            badges = source.list_badges()
            console.inventory(badges)
            eligible = select_badges(badges, config)
            console.header("Would idle")
            for badge in eligible:
                console.line(
                    f"  {badge.app_id:>8}  {badge.display_name} "
                    f"({badge.drops_remaining} drops, {badge.hours_played:g} h)"
                )
            if not eligible:
                console.success("Nothing to idle.")
            return 0

        engine = IdleEngine(
            backend, source, config, console, sleep=backend.wait, paused=backend.idle_paused
        )
        stats = engine.run()
        console.finished(stats.cards_dropped, stats.elapsed)
        _record_history(console, config.mode, stats)
        return 0
    finally:
        backend.close()


def main(argv: list[str] | None = None) -> int:
    _enable_utf8_output()
    args = build_parser().parse_args(argv)
    setup(args.lang)
    setup_logging()
    console = Console(color=False if args.no_color else None)

    if args.example_config:
        console.line(SAMPLE_CONFIG)
        return 0
    if args.manual:
        console.line(load_manual(language=current_language()))
        return 0
    if args.stats:
        console.statistics(load_history())
        return 0

    try:
        config, config_path = load_config(args.config)
        apply_overrides(config, args)
        if args.check_updates:
            if not config.update_url:
                console.error(
                    "No update URL is configured (update_url in config.toml)."
                )
                return 2
            try:
                info = check_for_update(config.update_url)
            except UpdateError as exc:
                console.error(str(exc))
                return 1
            if info is None:
                console.success("Steam Game Farmer is up to date.")
            else:
                console.info(f"Update available: {info.version}")
                console.info(info.url)
                console.info(install_hint(install_type()))
            return 0
        return run(config, config_path, args, console)
    except ConfigError as exc:
        console.error(str(exc))
        return 2
    except (SteamLoginError, BadgeSourceError) as exc:
        console.error(str(exc))
        return 1
    except KeyboardInterrupt:
        console.line()
        console.warn("Interrupted - stopped idling.")
        return 130
    except BrokenPipeError:
        # The reader went away (for example `... | head`).
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
