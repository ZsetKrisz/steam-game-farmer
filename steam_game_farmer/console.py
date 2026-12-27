# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Terminal output helpers."""

from __future__ import annotations

import sys
from collections.abc import Iterable
from typing import TextIO

from .i18n import _
from .models import Badge


def enable_windows_ansi() -> bool:
    """Turn on ANSI escape handling for the Windows console."""
    try:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.GetStdHandle(-11)  # STD_OUTPUT_HANDLE
        mode = ctypes.c_uint32()
        if not kernel32.GetConsoleMode(handle, ctypes.byref(mode)):
            return False
        return bool(kernel32.SetConsoleMode(handle, mode.value | 0x0004))
    except (AttributeError, OSError):
        return False


def format_duration(seconds: float) -> str:
    seconds = round(seconds)
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def format_clock(seconds: float) -> str:
    """Format a countdown like a clock: 05:09 or 1:05:09."""
    seconds = max(0, round(seconds))
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


class Console:
    """Plain-text output with optional ANSI colours."""

    def __init__(self, color: bool | None = None, stream: TextIO | None = None) -> None:
        self.stream = stream if stream is not None else sys.stdout
        if color is None:
            color = bool(getattr(self.stream, "isatty", lambda: False)())
        if color and sys.platform == "win32":
            color = enable_windows_ansi()
        self.color = color

    def _style(self, text: str, code: str) -> str:
        return f"\033[{code}m{text}\033[0m" if self.color else text

    def line(self, text: str = "") -> None:
        print(text, file=self.stream, flush=True)

    def header(self, text: str) -> None:
        self.line(self._style(f"== {text} ==", "1;36"))

    def info(self, text: str) -> None:
        self.line(text)

    def success(self, text: str) -> None:
        self.line(self._style(text, "32"))

    def warn(self, text: str) -> None:
        self.line(self._style(_("warning: {message}").format(message=text), "33"))

    def error(self, text: str) -> None:
        self.line(self._style(_("error: {message}").format(message=text), "31"))

    def banner(self, version: str) -> None:
        self.header(f"Steam Game Farmer {version}")

    @staticmethod
    def _names(badges: Iterable[Badge], limit: int = 4) -> str:
        badges = list(badges)
        names = [badge.display_name for badge in badges[:limit]]
        if len(badges) > limit:
            names.append(f"+{len(badges) - limit} more")
        return ", ".join(names)

    def inventory(self, badges: list[Badge]) -> None:
        with_drops = [badge for badge in badges if badge.drops_remaining != 0]
        total = sum(max(badge.drops_remaining, 0) for badge in badges)
        self.info(
            _(
                "Found {games} game(s) with card drops left "
                "({drops} cards total)."
            ).format(games=len(with_drops), drops=total)
        )

    def idling(self, badges: list[Badge]) -> None:
        if not badges:
            self.warn(_("Nothing to idle."))
            return
        self.info(
            _("Now idling ({count}): {names}").format(
                count=len(badges), names=self._names(badges)
            )
        )

    def wait(self, seconds: float) -> None:
        self.info(
            _("Next drop check in {duration}...").format(
                duration=format_duration(seconds)
            )
        )

    def checked(self, idled: list[Badge], cards_dropped: int) -> None:
        remaining_games = sum(1 for badge in idled if badge.drops_remaining != 0)
        remaining_cards = sum(max(badge.drops_remaining, 0) for badge in idled)
        self.info(
            _(
                "Checked badges: {dropped} card(s) collected in this session, "
                "{games} game(s) / {cards} drop(s) left in the current batch."
            ).format(
                dropped=cards_dropped,
                games=remaining_games,
                cards=remaining_cards,
            )
        )

    def statistics(self, sessions: list[dict]) -> None:
        total_cards = sum(int(item.get("cards") or 0) for item in sessions)
        total_seconds = sum(int(item.get("seconds") or 0) for item in sessions)
        self.header(_("Statistics"))
        if not sessions:
            self.info(_("No finished sessions yet."))
            return
        self.info(
            _(
                "{sessions} session(s), {cards} card(s), {duration} idled in total."
            ).format(
                sessions=len(sessions),
                cards=total_cards,
                duration=format_duration(total_seconds),
            )
        )
        for item in reversed(sessions):
            seconds = int(item.get("seconds") or 0)
            cards = int(item.get("cards") or 0)
            rate = (cards * 3600 / seconds) if seconds else 0
            self.line(
                _("{cards} card(s), {duration}, {rate} cards/h").format(
                    cards=cards,
                    duration=format_duration(seconds),
                    rate=f"{rate:.1f}",
                )
                + f"  {item.get('when', '?')}  {item.get('mode', '')}"
            )

    def finished(self, cards_dropped: int, elapsed: float) -> None:
        self.success(
            _(
                "All card drops collected - {dropped} card(s) this session "
                "in {duration}."
            ).format(
                dropped=cards_dropped, duration=format_duration(elapsed)
            )
        )
