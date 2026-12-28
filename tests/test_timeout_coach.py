"""The computer coach's timeouts (sim/timeout_coach.py)."""

import random
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.autopilot import Computer
from rogue_ball.sim.commands import CallTimeout
from rogue_ball.sim.inbound import dead_ball
from rogue_ball.sim.periods import start_game
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Score, Team, Trapping
from rogue_ball.sim.step import TICK_HZ, step
from rogue_ball.sim.timeout_coach import RUN_POINTS, TimeoutCoach


def game(period=1, seconds=100.0):
    """Home holds the ball (home-1), attacking the left rim, the clock running."""
    state = start_game(five_out_vs_man(), TICK_HZ)
    clock = replace(state.game, period=period, left=round(seconds * TICK_HZ), running=True)
    return step(replace(state, game=clock), [], random.Random(0)).state


def after_their_make(period=1, seconds=100.0, home=0, away=0):
    """Away to throw it in after a home basket, the score `home`-`away`."""
    return replace(dead_ball(game(period, seconds), TICK_HZ), score=Score(home, away))


def test_he_stops_their_run_with_the_ball_dead_after_their_basket():
    assert TimeoutCoach(Team.AWAY).call(after_their_make(home=RUN_POINTS), TICK_HZ) \
        == CallTimeout(Team.AWAY)
    assert TimeoutCoach(Team.AWAY).call(after_their_make(home=RUN_POINTS - 2), TICK_HZ) is None


def test_a_basket_ends_the_run_and_a_timeout_spent_on_it_resets_it():
    coach = TimeoutCoach(Team.AWAY)
    assert coach.call(after_their_make(home=RUN_POINTS), TICK_HZ) is not None
    assert coach.call(after_their_make(home=RUN_POINTS + 2), TICK_HZ) is None  # spent on it
    coach = TimeoutCoach(Team.AWAY, run_from=(0, 0))
    coach.call(after_their_make(home=4, away=2), TICK_HZ)  # we scored: a new run from 4-2
    assert coach.call(after_their_make(home=4 + RUN_POINTS - 1, away=2), TICK_HZ) is None


def test_no_timeout_on_a_run_in_the_fourth_he_keeps_them_for_the_end():
    assert TimeoutCoach(Team.AWAY).call(after_their_make(4, 100.0, home=12), TICK_HZ) is None


def trapped():
    """home-1 trapped with his dribble dead in his backcourt."""
    state = game()
    state = replace(state, players=tuple(replace(p, position=Point(60.0, 8.0))
                                         if p.id == "home-1" else p for p in state.players),
                    ball=replace(state.ball, holder="home-1", picked_up=True), frontcourt=None,
                    trapping=Trapping("home-1", state.tick, "away-1", state.tick))
    return state


def test_trapped_with_his_dribble_dead_he_calls_one_once_a_possession():
    coach = TimeoutCoach(Team.HOME)
    assert coach.call(trapped(), TICK_HZ) == CallTimeout(Team.HOME)
    assert coach.call(trapped(), TICK_HZ) is None
    still_dribbling = replace(trapped(), ball=replace(trapped().ball, picked_up=False))
    assert TimeoutCoach(Team.HOME).call(still_dribbling, TICK_HZ) is None


def test_late_and_behind_he_advances_the_ball_after_their_make():
    assert TimeoutCoach(Team.AWAY).call(after_their_make(4, 15.0, home=2), TICK_HZ) \
        == CallTimeout(Team.AWAY, advance=True)
    assert TimeoutCoach(Team.AWAY).call(after_their_make(4, 15.0, away=2), TICK_HZ) is None
    assert TimeoutCoach(Team.AWAY).call(after_their_make(4, 25.0, home=2), TICK_HZ) is None
    # the rules' window: the NBA's last 2:00, 0:20 of a two-minute quarter


def test_the_computer_calls_it_with_the_user_s_lever_and_logs_why():
    computer = Computer(Team.AWAY)
    commands = computer.commands(after_their_make(4, 15.0, home=2), random.Random(0))
    assert commands[-1] == CallTimeout(Team.AWAY, advance=True)
    assert [r.reason for r in computer.take_reads() if r.calls == ["timeout advance"]] \
        == ["advance"]
