# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""The idling engine: decides what to idle and when to re-check drops."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Protocol

from .badges import BadgeSource
from .config import Config
from .console import Console
from .i18n import _
from .models import Badge


class IdleBackend(Protocol):
    def set_games(self, app_ids: Iterable[int]) -> None:
        """Tell Steam which games are being played."""

    def wait(self, seconds: float) -> None:
        """Sleep while keeping the Steam connection alive."""


@dataclass
class SessionStats:
    drops_at_start: int = 0
    games_at_start: int = 0
    cards_dropped: int = 0
    checks: int = 0
    elapsed: float = 0.0
    stopped: bool = False


class _IdleStopped(Exception):
    """Internal: the user asked the engine to stop."""


def select_badges(badges: Iterable[Badge], config: Config) -> list[Badge]:
    """Return the badges that should be idled next, capped at max_games."""
    if config.whitelist:
        return [
            Badge(app_id=app_id, name=f"App {app_id}")
            for app_id in config.whitelist[: config.max_games]
        ]

    eligible = [
        badge
        for badge in badges
        if badge.drops_remaining != 0
        and badge.app_id not in config.blacklist
        and (not config.idle_only_played or badge.hours_played > 0)
    ]

    if config.sort == "mostcards":
        eligible.sort(key=lambda badge: badge.drops_remaining, reverse=True)
    elif config.sort == "leastcards":
        eligible.sort(key=lambda badge: badge.drops_remaining)

    return eligible[: config.max_games]


def check_interval_for(config: Config, badges: Iterable[Badge]) -> int:
    """Check more often when a game is down to its last drop."""
    if any(0 <= badge.drops_remaining <= 1 for badge in badges):
        return min(config.check_interval, config.short_check_interval)
    return config.check_interval


class IdleEngine:
    def __init__(
        self,
        backend: IdleBackend,
        source: BadgeSource,
        config: Config,
        console: Console,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] | None = None,
        stop: Callable[[], bool] | None = None,
        countdown: Callable[[float], None] | None = None,
        check_now: Callable[[], bool] | None = None,
        single_target: Callable[[], int | None] | None = None,
        paused: Callable[[], bool] | None = None,
    ) -> None:
        self.backend = backend
        self.source = source
        self.config = config
        self.console = console
        self._clock = clock
        self._sleep = sleep if sleep is not None else backend.wait
        self._stop = stop
        self._countdown = countdown
        self._check_now = check_now
        self._single_target = single_target
        self._paused = paused
        self.stats = SessionStats()

    # -- public --------------------------------------------------------

    def run(self, badges: list[Badge] | None = None) -> SessionStats:
        started = self._clock()
        try:
            if self.config.whitelist:
                self._run_whitelist()
            else:
                if badges is None:
                    badges = self.source.list_badges()
                self.console.inventory(badges)
                self.stats.drops_at_start = sum(
                    max(badge.drops_remaining, 0) for badge in badges
                )
                self.stats.games_at_start = sum(
                    1 for badge in badges if badge.drops_remaining != 0
                )
                self._run_mode(badges)
        except _IdleStopped:
            self.stats.stopped = True
            self.console.warn(_("Idling stopped by user."))
        finally:
            self.backend.set_games([])
            self.stats.elapsed = self._clock() - started
        return self.stats

    # -- modes ---------------------------------------------------------

    def run_farmer(
        self, app_ids: list[int], duration: int | None = None
    ) -> SessionStats:
        """Farm the given games without any badge checks.
        
        Runs until stopped, or for ``duration`` seconds of un-paused time."""
        started = self._clock()
        remaining: float | None = float(duration) if duration else None
        wanted = [int(app_id) for app_id in app_ids]
        active = [
            app_id for app_id in wanted if app_id not in self.config.blacklist
        ]
        try:
            self.backend.set_games(active)
            self.console.info(
                _("Farming {count} game(s)...").format(count=len(active))
            )
            if remaining is not None and self._countdown is not None:
                self._countdown(remaining)
            while remaining is None or remaining > 0:
                if self._stop is not None and self._stop():
                    raise _IdleStopped
                if self._paused is not None and self._paused():
                    self._sleep(1.0)
                    continue
                self._sleep(1.0)
                # Blacklist changes during the run apply immediately.
                new_active = [
                    app_id
                    for app_id in wanted
                    if app_id not in self.config.blacklist
                ]
                if new_active != active:
                    active = new_active
                    self.backend.set_games(active)
                if remaining is not None:
                    remaining -= 1.0
                    if self._countdown is not None:
                        self._countdown(max(remaining, 0.0))
        except _IdleStopped:
            self.stats.stopped = True
            self.console.warn(_("Idling stopped by user."))
        finally:
            self.backend.set_games([])
            self.stats.elapsed = self._clock() - started
        return self.stats

    def _run_mode(self, badges: list[Badge]) -> None:
        if not select_badges(badges, self.config):
            self.console.success(_("Nothing to idle - all card drops collected."))
            return
        if self.config.mode == "single":
            self._run_single(badges)
        elif self.config.mode == "multi":
            self._run_multi(badges)
        else:
            self._run_fast(badges)

    def _run_single(self, badges: list[Badge]) -> None:
        target: int | None = None
        while True:
            batch = select_badges(badges, self.config)
            if not batch:
                return
            if target is None and self._single_target is not None:
                target = self._single_target()
            badge = next((item for item in batch if item.app_id == target), batch[0])
            target = None
            self.backend.set_games([badge.app_id])
            self.console.idling([badge])

            while True:
                self._wait(check_interval_for(self.config, [badge]))
                self._refresh([badge])
                self.console.checked([badge], self.stats.cards_dropped)
                if badge.drops_remaining == 0:
                    break
                if badge.app_id in self.config.blacklist:
                    break
                requested = (
                    self._single_target() if self._single_target is not None else None
                )
                if requested is not None and requested != badge.app_id:
                    target = requested
                    break

    def _run_multi(self, badges: list[Badge]) -> None:
        while True:
            batch = select_badges(badges, self.config)
            if not batch:
                return
            self.backend.set_games([badge.app_id for badge in batch])
            self.console.idling(batch)

            self._wait(check_interval_for(self.config, batch))
            self._refresh(batch)
            self.console.checked(batch, self.stats.cards_dropped)
            self._drop_blacklisted(batch)

    def _drop_blacklisted(self, batch: list[Badge]) -> None:
        """Stop reporting games that were blacklisted while idling."""
        remaining = [
            badge for badge in batch if badge.app_id not in self.config.blacklist
        ]
        if len(remaining) != len(batch):
            self.backend.set_games([badge.app_id for badge in remaining])

    def _run_fast(self, badges: list[Badge]) -> None:
        while True:
            batch = select_badges(badges, self.config)
            if not batch:
                return

            self.backend.set_games([badge.app_id for badge in batch])
            self.console.idling(batch)
            self._wait(self.config.fast_cycle)
            self._refresh(batch)
            self.console.checked(batch, self.stats.cards_dropped)
            self._drop_blacklisted(batch)

            # Short solo bursts trigger the drops that accumulated while
            # several games were idled at the same time.
            for badge in select_badges(badges, self.config):
                self.backend.set_games([badge.app_id])
                self.console.idling([badge])
                self._wait(self.config.fast_solo)
            self.backend.set_games([])

    def _run_whitelist(self) -> None:
        batch = select_badges([], self.config)
        self.backend.set_games([badge.app_id for badge in batch])
        self.console.idling(batch)
        self.console.info(_("Whitelist mode - press Ctrl+C to stop."))
        while True:
            self._wait(self.config.check_interval)

    # -- helpers -------------------------------------------------------

    def _wait(self, seconds: float) -> None:
        self.console.wait(seconds)
        remaining = float(seconds)
        if self._countdown is not None:
            self._countdown(remaining)
        while remaining > 0:
            if self._stop is not None and self._stop():
                raise _IdleStopped
            if self._paused is not None and self._paused():
                # Keep the session alive but do not count down: another Steam
                # client is playing a game, so we must not report games.
                self._sleep(1.0)
                if self._countdown is not None:
                    self._countdown(remaining)
                continue
            if (
                self._check_now is not None
                and remaining > 1.0
                and self._check_now()
            ):
                remaining = 1.0
                if self._countdown is not None:
                    self._countdown(remaining)
            chunk = min(remaining, 1.0)
            self._sleep(chunk)
            remaining -= chunk
            if self._countdown is not None:
                self._countdown(max(remaining, 0.0))

    def _refresh(self, badges: list[Badge]) -> None:
        badges = [
            badge for badge in badges if badge.app_id not in self.config.blacklist
        ]
        if not badges:
            return
        before = {badge.app_id: badge.drops_remaining for badge in badges}
        self.source.refresh(badges)
        for badge in badges:
            old = before.get(badge.app_id, -1)
            if old > 0 and 0 <= badge.drops_remaining < old:
                self.stats.cards_dropped += old - badge.drops_remaining
        self.stats.checks += 1
