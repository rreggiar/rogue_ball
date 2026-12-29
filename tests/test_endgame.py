"""Constructed late-game scenarios: home has the ball, away defends."""
import random
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim import endgame, periods
from rogue_ball.sim.autopilot import NUMBERS_EVERY, Computer, _hold_out, run_offense
from rogue_ball.sim.commands import Drive, Pass, PostUp, PullBack, SetFoul, Shoot
from rogue_ball.sim.defense import goal_side
from rogue_ball.sim.periods import start_game
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.stall import STALL_FULL
from rogue_ball.sim.state import BallHeld, FoulCall, GameClock, Score, Team
from rogue_ball.sim.step import TICK_HZ


def _move(state, pid, pos):
    return replace(state, players=tuple(replace(p, position=pos, target=pos) if p.id == pid
                                        else p for p in state.players))


def _late(home=0, away=0, game=60.0, shot=24.0, period=4, feet=26.0, ratings=None):
    """home-1 holds `feet` from the rim; `game` and `shot` seconds left (shot None: off)."""
    s = start_game(five_out_vs_man(), TICK_HZ)
    rim = s.basket
    toward = 1.0 if rim.x < court.HALF_LENGTH else -1.0
    s = _move(s, "home-1", Point(rim.x + toward * feet, rim.y))
    ends = None if shot is None else s.tick + int(shot * TICK_HZ)
    s = replace(s, ball=BallHeld("home-1"), score=Score(home, away), shot_clock_ends=ends,
                game=GameClock(period, int(game * TICK_HZ), Team.HOME, running=True))
    for pid, ft in (ratings or {}).items():
        s = replace(s, players=tuple(replace(p, profile=replace(p.profile, mid=ft))
                                     if p.id == pid else p for p in s.players))
    return s


OPTIONS = {None: 1.0, Shoot("home-1"): 1.2, Drive("home-1"): 1.1, Pass("home-1", "home-2"): 1.05}


def test_ahead_with_the_game_clock_under_the_shot_clock_he_runs_it_out():
    s = _late(home=2, game=20.0, shot=None)
    assert endgame.mode(s, Team.HOME, TICK_HZ) == "run out"
    options = endgame.adjust(s, s.player("home-1"), OPTIONS, TICK_HZ)
    assert set(options) == {None, Pass("home-1", "home-2")}
    assert max(options, key=options.__getitem__) is None
    assert endgame.running_out(s, Team.HOME, TICK_HZ)


def test_ahead_late_he_milks_the_clock_no_early_three(monkeypatch):
    """In a 12-minute game the NBA's last 2:00. Spec change (2026-12-28): the window scales
    to the quarter, so in two-minute quarters 90 s left is not yet late (and the last 20 s
    are all under the 24 s shot-clock cutoff, where he runs it out instead)."""
    assert endgame.mode(_late(home=4, game=90.0, shot=20.0), Team.HOME, TICK_HZ) is None
    monkeypatch.setattr(periods, "PERIOD_SECONDS", 720.0)
    s = _late(home=4, game=90.0, shot=20.0)
    assert endgame.mode(s, Team.HOME, TICK_HZ) == "milk"
    early = endgame.adjust(s, s.player("home-1"), OPTIONS, TICK_HZ)
    assert Shoot("home-1") not in early  # a three, early in the clock
    inside = _late(home=4, game=90.0, shot=20.0, feet=4.0)
    layup = {**OPTIONS, Shoot("home-1"): 1.5}
    assert Shoot("home-1") in endgame.adjust(inside, inside.player("home-1"), layup, TICK_HZ)
    late = _late(home=4, game=90.0, shot=6.0)
    assert endgame.adjust(late, late.player("home-1"), OPTIONS, TICK_HZ) == OPTIONS


def test_tied_with_the_last_possession_he_holds_for_the_last_shot():
    s = _late(game=15.0, shot=None)
    assert endgame.mode(s, Team.HOME, TICK_HZ) == "last shot"
    assert endgame.running_out(s, Team.HOME, TICK_HZ)
    go = _late(game=5.0, shot=None)
    assert not endgame.running_out(go, Team.HOME, TICK_HZ)
    assert Shoot("home-1") in endgame.adjust(go, go.player("home-1"), OPTIONS, TICK_HZ)


def test_down_three_at_the_end_only_a_three_will_do():
    inside = _late(away=3, game=5.0, shot=None, feet=10.0)
    options = endgame.adjust(inside, inside.player("home-1"), OPTIONS, TICK_HZ)
    assert Shoot("home-1") not in options and Drive("home-1") not in options
    outside = _late(away=3, game=5.0, shot=None, feet=26.0)
    assert Shoot("home-1") in endgame.adjust(outside, outside.player("home-1"), OPTIONS,
                                             TICK_HZ)


def test_down_three_no_post_up_and_a_pass_inside_only_keeps_it_going():
    s = _move(_late(away=3, game=5.0, shot=None, feet=10.0), "home-5",
              Point(_late().basket.x + 8.0, 25.0))
    wing = Pass("home-1", "home-2")
    options = {**OPTIONS, PostUp("home-1"): 1.1, Pass("home-1", "home-5"): 1.3}
    adjusted = endgame.adjust(s, s.player("home-1"), options, TICK_HZ)
    assert PostUp("home-1") not in adjusted
    assert adjusted[Pass("home-1", "home-5")] == endgame.HURRY_REST  # his look is a two
    assert adjusted[wing] == OPTIONS[wing]


def _heave(state, seeds=20):
    """What the computer's holder does on his next quick read, over `seeds` rngs."""
    state = replace(state, tick=state.tick + (-state.tick) % NUMBERS_EVERY)
    return {type(c) for seed in range(seeds)
            for c in run_offense(state, random.Random(seed), Team.HOME)}


def test_down_three_at_the_horn_he_hunts_a_three_instead_of_heaving_a_two():
    """User log (passing.jsonl, 2026-12-28, Q4): down three with 3.2 s left the
    end-of-clock heave went up from 13 ft, a two, and the game was lost by one. Inside the
    arc he passes to a three or steps back to one; behind it he still lets it fly."""
    inside = _late(away=3, game=2.5, shot=None, feet=14.0)
    assert Shoot not in _heave(inside) and _heave(inside) & {Pass, PullBack}
    assert _heave(_late(away=3, game=2.5, shot=None, feet=26.0)) == {Shoot}
    assert _heave(_late(away=2, game=2.5, shot=None, feet=14.0)) == {Shoot}  # a two ties


def test_down_three_with_no_three_left_he_takes_the_two_at_the_buzzer():
    """No pass can be caught and got off, nor a step-back made, in half a second."""
    assert _heave(_late(away=3, game=0.5, shot=None, feet=14.0)) == {Shoot}


def test_down_two_scores_late_he_hurries():
    s = _late(away=6, game=20.0, shot=None)
    assert endgame.mode(s, Team.HOME, TICK_HZ) == "hurry"
    assert endgame.adjust(s, s.player("home-1"), OPTIONS, TICK_HZ)[None] == endgame.HURRY_REST


def test_two_for_one_at_the_end_of_a_period():
    s = _late(period=2, game=32.0, shot=24.0)
    assert endgame.mode(s, Team.HOME, TICK_HZ) == "two for one"
    assert endgame.mode(_late(period=2, game=50.0), Team.HOME, TICK_HZ) is None


def test_trailing_defense_fouls_once_the_leader_can_run_it_out():
    s = _late(home=2, game=20.0, shot=None)
    assert endgame.foul_call(s, Team.AWAY, TICK_HZ) == FoulCall(True)
    early = _late(home=2, game=50.0, shot=24.0)
    assert endgame.foul_call(early, Team.AWAY, TICK_HZ) == FoulCall()
    hopeless = _late(home=15, game=8.0, shot=None)
    assert endgame.foul_call(hopeless, Team.AWAY, TICK_HZ) == FoulCall()
    third = _late(home=2, game=20.0, shot=None, period=3)
    assert endgame.foul_call(third, Team.AWAY, TICK_HZ) == FoulCall()


def test_with_time_to_spare_they_wait_for_the_worst_free_throw_shooter():
    s = _late(home=2, game=20.0, shot=None, ratings={"home-4": 0.05, "home-1": 0.9})
    assert endgame.foul_call(s, Team.AWAY, TICK_HZ) == FoulCall(True, 4)
    short = _late(home=2, game=8.0, shot=None, ratings={"home-4": 0.05, "home-1": 0.9})
    assert endgame.foul_call(short, Team.AWAY, TICK_HZ) == FoulCall(True)


def test_up_three_they_foul_before_the_shot_up_four_never():
    up3 = _late(away=3, game=4.0, shot=None)
    assert endgame.foul_call(up3, Team.AWAY, TICK_HZ) == FoulCall(True)
    up4 = _late(away=4, game=4.0, shot=None)
    assert endgame.foul_call(up4, Team.AWAY, TICK_HZ) == FoulCall()
    early = _late(away=3, game=12.0, shot=None)
    assert endgame.foul_call(early, Team.AWAY, TICK_HZ) == FoulCall()


def test_the_computer_calls_the_foul_with_the_users_lever():
    s = _late(home=2, game=20.0, shot=None)
    assert Computer(Team.AWAY).foul_call(s) == [SetFoul(Team.AWAY, True, None)]
    assert Computer(Team.HOME).foul_call(s) == []  # on offense


def test_holding_for_runs_to_the_horn_or_to_the_last_shot():
    """Run out: the whole game clock. Last shot: down to LAST_SHOT_SECONDS. A 14 reset
    with 20 s left still runs (NBA 7-II.9): he cannot hold it out, so he does not."""
    assert endgame.holding_for(_late(home=2, game=20.0, shot=None), Team.HOME,
                               TICK_HZ) == pytest.approx(20.0)
    assert endgame.holding_for(_late(game=15.0, shot=None), Team.HOME,
                               TICK_HZ) == pytest.approx(15.0 - endgame.LAST_SHOT_SECONDS)
    assert endgame.holding_for(_late(game=5.0, shot=None), Team.HOME, TICK_HZ) is None
    assert endgame.holding_for(_late(home=2, game=20.0, shot=14.0), Team.HOME, TICK_HZ) is None


def _pressed(seconds, dribbled=False):
    """Waiting on the last shot, 14 s to hold, his man up on him after `seconds` stood."""
    s = _late(game=20.0, shot=None)
    at = goal_side(s.player("home-1").position, s.basket, 1.5)
    s = replace(s, players=tuple(replace(p, position=at, target=at) if p.id == "away-1"
                                 else p for p in s.players),
                stand=("home-1", s.tick - round(seconds * TICK_HZ)),
                ball=replace(s.ball, dribbled=dribbled))
    options = {None: endgame.HOLD, Pass("home-1", "home-2"): 1.0}
    return _hold_out(s, s.player("home-1"), options, 14.0)


def test_holding_it_out_a_fresh_stand_holds_and_a_stalled_one_costs_him():
    """Priced as the chance he keeps it, on the game's stake: fresh, holding is the
    whole stake and above a swing; stood past the stall, his man's reach-ins cost him,
    more on a used dribble (a pickup)."""
    fresh = _pressed(0.0)
    assert fresh[None] == pytest.approx(endgame.HOLD)
    assert fresh[None] > fresh[Pass("home-1", "home-2")]
    stalled = _pressed(STALL_FULL)
    assert stalled[None] < fresh[None]
    assert _pressed(STALL_FULL, dribbled=True)[None] < stalled[None]
