import random
from dataclasses import replace

import pytest

from rogue_ball.sim.events import GameOver, PeriodEnded, PossessionStarted
from rogue_ball.sim.periods import (
    OVERTIME_SECONDS,
    PERIOD_SECONDS,
    game_seconds_left,
    start_game,
)
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallDead, BallShot, Score, Team
from rogue_ball.sim.step import TICK_HZ, step


def at_buzzer(period, home=0, away=0):
    """A game in `period` whose clock runs out on the next tick."""
    state = start_game(five_out_vs_man(), TICK_HZ)
    game = replace(state.game, period=period, left=1, running=True)
    return replace(state, game=game, score=Score(home, away))


def test_a_game_starts_with_two_minutes_in_the_first():
    state = start_game(five_out_vs_man(), TICK_HZ)
    assert state.game.period == 1 and game_seconds_left(state, TICK_HZ) == PERIOD_SECONDS
    assert state.game.opening is Team.HOME


def test_a_state_without_a_game_clock_plays_on():
    state = five_out_vs_man()
    assert state.game is None and game_seconds_left(state, TICK_HZ) is None


def test_the_buzzer_ends_the_quarter_and_the_next_starts_with_a_throw_in():
    events = step(at_buzzer(1), [], random.Random(0))
    state = events.state
    assert any(isinstance(e, PeriodEnded) and e.period == 1 for e in events.events)
    assert any(isinstance(e, PossessionStarted) for e in events.events)
    assert state.game.period == 2 and game_seconds_left(state, TICK_HZ) == PERIOD_SECONDS
    assert isinstance(state.ball, BallDead) and state.offense is Team.AWAY  # 2nd: not the opener


def test_the_ball_goes_to_the_opener_in_the_fourth():
    assert step(at_buzzer(3), [], random.Random(0)).state.offense is Team.HOME


def test_the_game_ends_after_the_fourth_with_a_leader_and_then_stands_still():
    result = step(at_buzzer(4, home=10, away=8), [], random.Random(0))
    assert any(isinstance(e, GameOver) for e in result.events)
    assert result.state.game.final
    after = step(result.state, [], random.Random(0))
    assert after.state == result.state and after.events == ()


def test_a_tie_goes_to_overtime():
    state = step(at_buzzer(4, home=9, away=9), [], random.Random(0)).state
    assert state.game.period == 5 and not state.game.final
    assert game_seconds_left(state, TICK_HZ) == OVERTIME_SECONDS


def test_a_shot_in_the_air_at_the_buzzer_plays_out():
    state = at_buzzer(1)
    shot = BallShot("home-1", state.player("home-1").position, state.basket, state.tick,
                    state.tick + 10, made=True, points=2)
    state = replace(state, ball=shot)
    after = step(state, [], random.Random(0))
    assert not any(isinstance(e, PeriodEnded) for e in after.events)
    assert after.state.game.period == 1


def test_the_game_clock_reads_like_an_arena():
    from rogue_ball.render.clock_hud import game_clock_text
    from rogue_ball.sim.state import GameClock

    assert game_clock_text(GameClock(1, 0, Team.HOME), 120.0) == "Q1 2:00"
    assert game_clock_text(GameClock(3, 0, Team.HOME), 64.2) == "Q3 1:05"
    assert game_clock_text(GameClock(4, 0, Team.HOME), 7.36) == "Q4 7.3"
    assert game_clock_text(GameClock(6, 0, Team.HOME), 30.0) == "OT2 30.0"
    assert game_clock_text(GameClock(4, 0, Team.HOME, final=True), 0.0) == "FINAL"


def test_the_play_by_play_calls_the_buzzer_and_the_final():
    from rogue_ball.playbyplay import describe

    assert describe(PeriodEnded(10, 2, 30, 28)).endswith("end of period 2: home 30, away 28")
    assert describe(GameOver(10, 50, 48)).endswith("final: home 50, away 48")


def _running(state, period=2, seconds=60.0):
    game = replace(state.game, period=period, left=int(seconds * TICK_HZ), running=True)
    return replace(state, game=game)


def test_a_whistle_stops_the_clock_and_a_touch_in_bounds_starts_it():
    """NBA rule 5-V.1 (the whistle stops it) and 5-VIII.1 (a touch in bounds starts it)."""
    from rogue_ball.sim.events import OutOfBounds
    from rogue_ball.sim.periods import tick_clock
    from rogue_ball.sim.state import BallOut

    state = _running(start_game(five_out_vs_man(), TICK_HZ))
    left = state.game.left
    stopped = tick_clock(state, [OutOfBounds(state.tick, "home", "home-1")], TICK_HZ)
    assert not stopped.running and stopped.left == left
    out = replace(state, game=stopped, ball=BallOut("away-1", "away-2", state.basket, 0))
    assert tick_clock(out, [], TICK_HZ) == stopped  # the throw-in is not yet touched
    caught = tick_clock(replace(state, game=stopped), [], TICK_HZ)  # held: touched in bounds
    assert caught.running and caught.left == left - 1


def test_a_period_starts_with_the_clock_stopped_until_the_throw_in_is_caught():
    state = step(at_buzzer(1), [], random.Random(0)).state
    assert isinstance(state.ball, BallDead) and not state.game.running
    left = state.game.left
    state = step(state, [], random.Random(0)).state
    assert state.game.left == left


def test_a_make_runs_the_clock_until_late_in_the_fourth():
    """NBA rule 5-V.2.b: the clock stops on a make in the last 2:00 of the 4th and of
    overtime; before that it runs through the inbound. Spec change (2026-12-28): the 2:00
    scales to the quarter's length, so two-minute quarters stop it in the last 20 s."""
    from rogue_ball.sim.events import ShotMade
    from rogue_ball.sim.periods import late_seconds, tick_clock

    assert late_seconds(120.0) == pytest.approx(20.0)
    state = start_game(five_out_vs_man(), TICK_HZ)
    made = [ShotMade(state.tick, "home-1", 2, 2, 0)]
    for period, seconds, runs in ((2, 10.0, True), (3, 10.0, True), (4, 30.0, True),
                                  (4, 20.0, False), (5, 10.0, False)):
        game = tick_clock(_running(state, period, seconds), made, TICK_HZ)
        assert game.running is runs, (period, seconds)


def test_the_late_window_is_the_nbas_in_a_twelve_minute_game(monkeypatch):
    from rogue_ball.sim import periods

    monkeypatch.setattr(periods, "PERIOD_SECONDS", 720.0)
    assert periods.late_seconds(120.0) == 120.0


def test_free_throws_stop_the_clock_and_a_missed_last_one_restarts_it_when_secured():
    from rogue_ball.sim.events import ShootingFoul
    from rogue_ball.sim.periods import tick_clock
    from rogue_ball.sim.state import BallAtLine, BallLoose

    state = _running(start_game(five_out_vs_man(), TICK_HZ))
    game = tick_clock(state, [ShootingFoul(state.tick, "home-1", "away-1")], TICK_HZ)
    at_line = replace(state, game=game, ball=BallAtLine("home-1", 2, state.tick + 60))
    assert not tick_clock(at_line, [], TICK_HZ).running
    loose = replace(at_line, ball=BallLoose(state.basket, state.basket, 0, 1, free_throw=True))
    assert not tick_clock(loose, [], TICK_HZ).running  # off the rim, nobody has it yet
    assert tick_clock(replace(at_line, ball=state.ball), [], TICK_HZ).running  # secured


def test_free_throws_at_the_buzzer_are_shot_before_the_period_ends():
    from rogue_ball.sim.state import BallAtLine

    state = replace(at_buzzer(1), ball=BallAtLine("home-1", 2, 10**6))
    state = replace(state, game=replace(state.game, left=0))
    after = step(state, [], random.Random(0))
    assert not any(isinstance(e, PeriodEnded) for e in after.events)
