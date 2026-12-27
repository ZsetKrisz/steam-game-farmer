# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

import pytest

from steam_game_farmer.config import Config
from steam_game_farmer.console import Console
from steam_game_farmer.engine import IdleEngine, check_interval_for, select_badges
from steam_game_farmer.models import Badge


class FakeBackend:
    def __init__(self) -> None:
        self.calls: list[list[int]] = []

    def set_games(self, app_ids) -> None:
        self.calls.append([int(app_id) for app_id in app_ids])

    def wait(self, seconds: float) -> None:
        pass


class FakeSource:
    def __init__(self, badges: list[Badge], drops_per_refresh: int = 1) -> None:
        self.badges = badges
        self.drops_per_refresh = drops_per_refresh
        self.refresh_calls: list[list[int]] = []
        self.list_calls = 0

    def list_badges(self) -> list[Badge]:
        self.list_calls += 1
        return self.badges

    def refresh(self, badges) -> None:
        badges = list(badges)
        self.refresh_calls.append([badge.app_id for badge in badges])
        for badge in badges:
            if badge.drops_remaining > 0:
                badge.drops_remaining = max(
                    0, badge.drops_remaining - self.drops_per_refresh
                )


class InterruptingSleeper:
    def __call__(self, seconds: float) -> None:
        raise KeyboardInterrupt


def make_engine(
    badges: list[Badge],
    console: Console,
    mode: str = "multi",
    **config_overrides,
) -> tuple[IdleEngine, FakeBackend, FakeSource]:
    config = Config(
        mode=mode,
        check_interval=10,
        short_check_interval=5,
        fast_cycle=20,
        fast_solo=2,
        **config_overrides,
    )
    config.validate()
    backend = FakeBackend()
    source = FakeSource(badges)
    engine = IdleEngine(
        backend,
        source,
        config,
        console,
        clock=lambda: 0.0,
        sleep=lambda seconds: None,
    )
    return engine, backend, source


def badge(app_id: int, drops: int, hours: float = 0.0, name: str = "") -> Badge:
    return Badge(app_id=app_id, name=name or f"Game {app_id}", drops_remaining=drops, hours_played=hours)


def test_select_badges_filters_and_caps() -> None:
    config = Config(max_games=2, blacklist=[3])
    badges = [badge(1, 2), badge(2, 0), badge(3, 5), badge(4, 1)]

    selected = select_badges(badges, config)

    assert [item.app_id for item in selected] == [1, 4]


def test_select_badges_sorting() -> None:
    badges = [badge(1, 1), badge(2, 5), badge(3, 3)]

    most = select_badges(badges, Config(sort="mostcards"))
    least = select_badges(badges, Config(sort="leastcards"))

    assert [item.app_id for item in most] == [2, 3, 1]
    assert [item.app_id for item in least] == [1, 3, 2]


def test_select_badges_whitelist_wins() -> None:
    config = Config(whitelist=[10, 20], blacklist=[])
    selected = select_badges([badge(1, 5)], config)
    assert [item.app_id for item in selected] == [10, 20]
    assert all(item.drops_remaining == -1 for item in selected)


def test_select_badges_idle_only_played() -> None:
    config = Config(idle_only_played=True)
    selected = select_badges([badge(1, 2, hours=0), badge(2, 2, hours=1.5)], config)
    assert [item.app_id for item in selected] == [2]


def test_check_interval_uses_short_interval_for_last_drop() -> None:
    config = Config(check_interval=900, short_check_interval=300)
    assert check_interval_for(config, [badge(1, 3)]) == 900
    assert check_interval_for(config, [badge(1, 1)]) == 300
    assert check_interval_for(config, [badge(1, 3), badge(2, 1)]) == 300


def test_single_mode_idles_one_game_at_a_time(quiet_console: Console) -> None:
    engine, backend, _source = make_engine(
        [badge(100, 2), badge(200, 1)], quiet_console, mode="single"
    )

    stats = engine.run()

    assert backend.calls == [[100], [200], []]
    assert stats.cards_dropped == 3
    assert stats.checks == 3


def test_multi_mode_idles_everything_and_removes_completed(quiet_console: Console) -> None:
    engine, backend, _ = make_engine(
        [badge(100, 2), badge(200, 1)], quiet_console, mode="multi"
    )

    stats = engine.run()

    assert backend.calls == [[100, 200], [100], []]
    assert stats.cards_dropped == 3


def test_multi_mode_respects_max_games(quiet_console: Console) -> None:
    engine, backend, _ = make_engine(
        [badge(1, 1), badge(2, 1), badge(3, 1)], quiet_console, mode="multi", max_games=2
    )

    engine.run()

    assert backend.calls[0] == [1, 2]


def test_fast_mode_alternates_multi_and_solo(quiet_console: Console) -> None:
    engine, backend, _ = make_engine(
        [badge(100, 2), badge(200, 1)], quiet_console, mode="fast"
    )

    stats = engine.run()

    assert backend.calls[0] == [100, 200]
    assert [100] in backend.calls
    assert backend.calls[-1] == []
    assert stats.cards_dropped == 3


def test_interrupt_clears_games_played(quiet_console: Console) -> None:
    config = Config(mode="single", check_interval=10)
    backend = FakeBackend()
    engine = IdleEngine(
        backend,
        FakeSource([badge(100, 2)]),
        config,
        quiet_console,
        clock=lambda: 0.0,
        sleep=InterruptingSleeper(),
    )

    with pytest.raises(KeyboardInterrupt):
        engine.run()

    assert backend.calls == [[100], []]


def test_whitelist_mode_keeps_idling_until_interrupted(quiet_console: Console) -> None:
    config = Config(whitelist=[10, 20], check_interval=10)
    backend = FakeBackend()
    engine = IdleEngine(
        backend,
        FakeSource([]),
        config,
        quiet_console,
        clock=lambda: 0.0,
        sleep=InterruptingSleeper(),
    )

    with pytest.raises(KeyboardInterrupt):
        engine.run()

    assert backend.calls == [[10, 20], []]


def test_run_accepts_preloaded_badges(quiet_console: Console) -> None:
    engine, backend, source = make_engine([], quiet_console, mode="multi")

    stats = engine.run([badge(100, 1)])

    assert source.list_calls == 0
    assert backend.calls == [[100], []]
    assert stats.cards_dropped == 1


def test_stop_callback_stops_the_engine(quiet_console: Console) -> None:
    sleeps: list[float] = []

    def sleeper(seconds: float) -> None:
        sleeps.append(seconds)

    backend = FakeBackend()
    engine = IdleEngine(
        backend,
        FakeSource([badge(100, 5)]),
        Config(mode="single", check_interval=10),
        quiet_console,
        clock=lambda: 0.0,
        sleep=sleeper,
        stop=lambda: len(sleeps) >= 2,
    )

    stats = engine.run()

    assert stats.stopped is True
    assert backend.calls == [[100], []]


def test_countdown_callback_reports_remaining_seconds(quiet_console: Console) -> None:
    seen: list[float] = []
    engine = IdleEngine(
        FakeBackend(),
        FakeSource([badge(100, 1)]),
        Config(mode="single", check_interval=3),
        quiet_console,
        clock=lambda: 0.0,
        sleep=lambda seconds: None,
        countdown=seen.append,
    )

    engine.run()

    assert seen == [3.0, 2.0, 1.0, 0.0]


def test_check_now_shortens_the_wait(quiet_console: Console) -> None:
    requests = iter([True])
    sleeps: list[float] = []
    countdowns: list[float] = []
    engine = IdleEngine(
        FakeBackend(),
        FakeSource([badge(100, 1)]),
        Config(mode="single", check_interval=10),
        quiet_console,
        clock=lambda: 0.0,
        sleep=sleeps.append,
        check_now=lambda: next(requests, False),
        countdown=countdowns.append,
    )

    engine.run()

    assert sleeps == [1.0]
    assert countdowns == [10.0, 1.0, 0.0]


def test_wait_pauses_without_counting_down(quiet_console: Console) -> None:
    paused_checks = iter([True, True, False])
    sleeps: list[float] = []
    countdowns: list[float] = []
    engine = IdleEngine(
        FakeBackend(),
        FakeSource([badge(100, 1)]),
        Config(mode="single", check_interval=2),
        quiet_console,
        clock=lambda: 0.0,
        sleep=sleeps.append,
        paused=lambda: next(paused_checks, False),
        countdown=countdowns.append,
    )

    engine.run()

    # Two paused seconds keep the countdown at 2, then it counts down normally.
    assert sleeps == [1.0, 1.0, 1.0, 1.0]
    assert countdowns == [2.0, 2.0, 2.0, 1.0, 0.0]


def test_farmer_runs_until_stopped(quiet_console: Console) -> None:
    sleeps: list[float] = []
    backend = FakeBackend()
    engine = IdleEngine(
        backend,
        FakeSource([]),
        Config(),
        quiet_console,
        clock=lambda: 0.0,
        sleep=sleeps.append,
        stop=lambda: len(sleeps) >= 2,
    )

    stats = engine.run_farmer([440, 570])

    assert stats.stopped is True
    assert backend.calls == [[440, 570], []]


def test_farmer_stops_after_duration(quiet_console: Console) -> None:
    countdowns: list[float] = []
    backend = FakeBackend()
    engine = IdleEngine(
        backend,
        FakeSource([]),
        Config(),
        quiet_console,
        clock=lambda: 0.0,
        sleep=lambda seconds: None,
        countdown=countdowns.append,
    )

    stats = engine.run_farmer([440], duration=3)

    assert stats.stopped is False
    assert backend.calls == [[440], []]
    assert countdowns == [3.0, 2.0, 1.0, 0.0]


def test_farmer_does_not_count_paused_time(quiet_console: Console) -> None:
    paused = iter([True, False, False])
    countdowns: list[float] = []
    engine = IdleEngine(
        FakeBackend(),
        FakeSource([]),
        Config(),
        quiet_console,
        clock=lambda: 0.0,
        sleep=lambda seconds: None,
        paused=lambda: next(paused, False),
        countdown=countdowns.append,
    )

    engine.run_farmer([440], duration=2)

    assert countdowns == [2.0, 1.0, 0.0]


def test_blacklisting_mid_run_stops_idling_the_game(quiet_console: Console) -> None:
    backend = FakeBackend()
    config = Config(mode="multi", check_interval=1)
    sleeps: list[float] = []

    def sleeper(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 1:
            config.blacklist = [100]

    source = FakeSource([badge(100, 5), badge(200, 5)])
    engine = IdleEngine(
        backend,
        source,
        config,
        quiet_console,
        clock=lambda: 0.0,
        sleep=sleeper,
        stop=lambda: len(backend.calls) >= 2,
    )

    stats = engine.run()

    assert backend.calls[0] == [100, 200]
    assert [200] in backend.calls
    # After the drop the blacklisted game is never reported again.
    assert all(100 not in call for call in backend.calls[1:])
    # The blacklisted game is no longer refreshed.
    assert source.refresh_calls == [[200]]
    assert stats.stopped is True


def test_single_mode_skips_game_blacklisted_mid_run(quiet_console: Console) -> None:
    backend = FakeBackend()
    config = Config(mode="single", check_interval=1)
    sleeps: list[float] = []

    def sleeper(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 1:
            config.blacklist = [100]

    engine = IdleEngine(
        backend,
        FakeSource([badge(100, 5), badge(200, 5)]),
        config,
        quiet_console,
        clock=lambda: 0.0,
        sleep=sleeper,
        stop=lambda: len(backend.calls) >= 2,
    )

    engine.run()

    assert backend.calls[:2] == [[100], [200]]


def test_unblacklisting_mid_run_resumes_idling(quiet_console: Console) -> None:
    backend = FakeBackend()
    config = Config(mode="multi", check_interval=1, blacklist=[100])
    sleeps: list[float] = []

    def sleeper(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 1:
            config.blacklist = []

    engine = IdleEngine(
        backend,
        FakeSource([badge(100, 5), badge(200, 5)]),
        config,
        quiet_console,
        clock=lambda: 0.0,
        sleep=sleeper,
        stop=lambda: len(backend.calls) >= 2,
    )

    engine.run()

    assert backend.calls[0] == [200]
    assert backend.calls[1] == [100, 200]


def test_farmer_drops_blacklisted_games(quiet_console: Console) -> None:
    backend = FakeBackend()
    config = Config()
    sleeps: list[float] = []

    def sleeper(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 1:
            config.blacklist = [100]

    engine = IdleEngine(
        backend,
        FakeSource([]),
        config,
        quiet_console,
        clock=lambda: 0.0,
        sleep=sleeper,
        stop=lambda: len(backend.calls) >= 2,
    )

    engine.run_farmer([100, 200])

    assert backend.calls[0] == [100, 200]
    assert backend.calls[1] == [200]


def test_fast_mode_includes_unblacklisted_game(quiet_console: Console) -> None:
    backend = FakeBackend()
    config = Config(mode="fast", fast_cycle=5, fast_solo=1, blacklist=[100])
    sleeps: list[float] = []

    def sleeper(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 1:
            config.blacklist = []

    engine = IdleEngine(
        backend,
        FakeSource([badge(100, 5), badge(200, 5)]),
        config,
        quiet_console,
        clock=lambda: 0.0,
        sleep=sleeper,
        stop=lambda: any(100 in call for call in backend.calls),
    )

    engine.run()

    assert backend.calls[0] == [200]
    assert backend.calls[1] == [100]


def test_single_mode_switches_to_requested_game(quiet_console: Console) -> None:
    targets = iter([None, 200])
    backend = FakeBackend()
    engine = IdleEngine(
        backend,
        FakeSource([badge(100, 5), badge(200, 5)]),
        Config(mode="single", check_interval=1),
        quiet_console,
        clock=lambda: 0.0,
        sleep=lambda seconds: None,
        stop=lambda: [200] in backend.calls,
        single_target=lambda: next(targets, None),
    )

    engine.run()

    assert backend.calls == [[100], [200], []]
