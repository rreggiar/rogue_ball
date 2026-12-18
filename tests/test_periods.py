import random
from dataclasses import replace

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
    game = replace(state.game, period=period, ends=state.tick + 1)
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
