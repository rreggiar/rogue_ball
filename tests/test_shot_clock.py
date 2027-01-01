import random
from dataclasses import replace

import pytest

from rogue_ball.sim.events import ShotClockViolation
from rogue_ball.sim.inbound import autopilot_throw
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.shot_clock import OREB_SECONDS, SHOT_CLOCK_SECONDS, remaining, run_shot_clock
from rogue_ball.sim.state import BallDead, BallHeld, BallLoose, BallOut, BallShot, Team
from rogue_ball.sim.step import TICK_HZ, step


def held_by_the_1(state, ticks):
    """Step `ticks` with the home 1 just holding the ball where he stands. (Spec change,
    2026-12-28: a man standing on it is pressed and reached in on, sim/stall.py, and 33 of
    200 such 24-s stands are stripped; seed 0 was one. Seed 2 is a stand his man never
    takes it from, so the clock runs out. Spec change 2026-12-31, feature/hand-fouls: the
    press's swipe can meet the man, a reach-in, on 59 of 200 stands, 18 stripped; seed 2
    was a reach-in. Seed 4 runs the clock out, the holder where he stood.)"""
    rng = random.Random(4)
    events = []
    for _ in range(ticks):
        result = step(state, [], rng)
        state = result.state
        events.extend(result.events)
    return state, events


def test_the_clock_starts_full_once_the_ball_is_live():
    state = step(five_out_vs_man(), [], random.Random(0)).state
    assert remaining(state, TICK_HZ) == pytest.approx(SHOT_CLOCK_SECONDS)


def test_holding_it_out_is_a_violation_and_the_other_team_takes_it_out():
    start = five_out_vs_man()
    state, events = held_by_the_1(start, int(SHOT_CLOCK_SECONDS * TICK_HZ) + 2)
    (violation,) = [e for e in events if isinstance(e, ShotClockViolation)]
    assert violation.team == "home"
    assert state.offense is Team.AWAY
    assert isinstance(state.ball, BallDead)
    # dead where he held it: his pressing man has bodied him a few inches (sim/stall.py)
    assert state.ball.end.distance_to(start.player("home-1").position) < 0.25
    assert state.ball.inbounder.startswith("away-")
    assert remaining(state, TICK_HZ) is None  # off until the ball is live again


def test_the_other_team_gets_a_full_clock_once_it_throws_it_in():
    state, _ = held_by_the_1(five_out_vs_man(), int(SHOT_CLOCK_SECONDS * TICK_HZ) + 2)
    rng = random.Random(0)
    for _ in range(15 * TICK_HZ):
        throw = autopilot_throw(state, TICK_HZ) if isinstance(state.ball, BallOut) else None
        state = step(state, [] if throw is None else [throw], rng).state
        if isinstance(state.ball, BallHeld):
            break
    assert state.offense is Team.AWAY and isinstance(state.ball, BallHeld)
    assert remaining(state, TICK_HZ) > SHOT_CLOCK_SECONDS - 3.0  # started at the throw


def test_an_offensive_rebound_resets_a_low_clock_to_the_oreb_seconds():
    state = five_out_vs_man()
    loose = BallLoose(state.basket, state.basket, 0, 1)
    before = replace(state, ball=loose, shot_clock_ends=None)
    after = replace(state, tick=500, ball=BallHeld("home-4"), shot_clock_ends=None)
    clocked, events = run_shot_clock(before, after, TICK_HZ)
    assert events == []
    assert remaining(clocked, TICK_HZ) == pytest.approx(OREB_SECONDS)


def test_a_shot_in_the_air_when_time_runs_out_is_no_violation():
    state = five_out_vs_man()
    shot = BallShot("home-1", state.player("home-1").position, state.basket, 490, 510, False, 3)
    before = replace(state, tick=499, ball=shot, shot_clock_ends=500)
    after = replace(before, tick=500)
    clocked, events = run_shot_clock(before, after, TICK_HZ)
    assert events == [] and clocked.offense is Team.HOME


def test_a_miss_turns_the_clock_off():
    state = five_out_vs_man()
    loose = BallLoose(state.basket, state.basket, 499, 510)
    before = replace(state, tick=499, shot_clock_ends=700)
    after = replace(before, tick=500, ball=loose)
    clocked, _ = run_shot_clock(before, after, TICK_HZ)
    assert remaining(clocked, TICK_HZ) is None


def test_a_loose_pass_the_offense_comes_up_with_keeps_its_clock():
    """NBA rule 7-IV.4.a resets to 14 only off the rim: a pass nobody caught runs on."""
    state = five_out_vs_man()
    loose = BallLoose(state.basket, state.basket, 499, 510, passed_by="home-2")
    before = replace(state, tick=499, shot_clock_ends=600)
    after = replace(before, tick=500, ball=loose)
    clocked, _ = run_shot_clock(before, after, TICK_HZ)
    assert clocked.shot_clock_ends == 600
    held = replace(clocked, tick=501, ball=BallHeld("home-3"))
    assert run_shot_clock(clocked, held, TICK_HZ)[0].shot_clock_ends == 600


def test_a_blocked_shot_the_offense_recovers_after_the_horn_is_a_violation():
    state = five_out_vs_man()
    blocked = BallLoose(state.basket, state.basket, 495, 505, blocked_by="away-1")
    before = replace(state, tick=499, ball=blocked, shot_clock_ends=500)
    after = replace(before, tick=505, ball=BallHeld("home-1"))
    _, events = run_shot_clock(before, after, TICK_HZ)
    assert any(isinstance(e, ShotClockViolation) for e in events)


def test_a_held_over_clock_keeps_what_was_left_but_at_least_fourteen():
    """NBA rule 7-IV.5: a defensive whistle in the frontcourt leaves the offense its clock
    or 14, whichever is greater."""
    from rogue_ball.sim.shot_clock import held_over

    state = replace(five_out_vs_man(), tick=100)
    assert held_over(replace(state, shot_clock_ends=100 + 5 * TICK_HZ), TICK_HZ) == OREB_SECONDS
    assert held_over(replace(state, shot_clock_ends=100 + 20 * TICK_HZ), TICK_HZ) == 20.0
    out = replace(state, ball=BallOut("home-1", "home-2", state.basket, 0), shot_clock_next=20.0)
    caught = replace(out, tick=101, ball=BallHeld("home-2"))
    clocked, _ = run_shot_clock(out, caught, TICK_HZ)
    assert remaining(clocked, TICK_HZ) == pytest.approx(20.0)
    assert clocked.shot_clock_next is None


def test_the_shot_clock_is_off_only_when_the_game_clock_is_shorter():
    """NBA 7-II.9 (user, 2026-12-28, spec change: replaces off-under-24): with 20 s on the
    game clock a full 24 after a throw-in does not start, but 14 after an offensive rebound
    does; a running clock shorter than the game clock keeps running, and goes off once the
    game clock is the shorter."""
    from rogue_ball.sim.periods import start_game

    state = start_game(five_out_vs_man(), TICK_HZ)
    late = replace(state, game=replace(state.game, left=20 * TICK_HZ),
                   ball=BallOut("home-1", "home-2", state.basket, 0))
    caught = replace(late, tick=late.tick + 1, ball=BallHeld("home-2"))
    assert run_shot_clock(late, caught, TICK_HZ)[0].shot_clock_ends is None
    loose = replace(late, ball=BallLoose(state.basket, state.basket, 0, 1))
    oreb = replace(loose, tick=late.tick + 1, ball=BallHeld("home-4"))
    assert remaining(run_shot_clock(loose, oreb, TICK_HZ)[0], TICK_HZ) == OREB_SECONDS
    running = replace(caught, shot_clock_ends=caught.tick + 10 * TICK_HZ)
    assert run_shot_clock(caught, running, TICK_HZ)[0].shot_clock_ends == running.shot_clock_ends
    short_game = replace(running, game=replace(state.game, left=8 * TICK_HZ))
    assert run_shot_clock(caught, short_game, TICK_HZ)[0].shot_clock_ends is None


def test_a_violation_is_thrown_in_from_the_sideline_nearest_where_play_stopped():
    """Rule 7-III: the sideline nearest the spot, no nearer the baseline than the
    free-throw line extended (sim/inbound.py, `sideline_spot`)."""
    start = five_out_vs_man()
    state, _ = held_by_the_1(start, int(SHOT_CLOCK_SECONDS * TICK_HZ) + 2)
    at, spot = start.player("home-1").position, state.ball.spot
    assert (spot.y < 0.0) == (at.y < 25.0) and (spot.y < 0.0 or spot.y > 50.0)
    assert spot.x == pytest.approx(max(at.x, 19.0), abs=0.25)  # bodied a few inches


def test_a_strip_the_offense_gets_back_keeps_what_was_left_on_the_clock():
    """Knocked loose by the defense, it is not a new possession (NBA rule 7): the clock
    runs on through the scramble and after the offense gets it back."""
    state = five_out_vs_man()
    loose = BallLoose(state.basket, state.basket, 495, 496, stripped_by="away-1",
                      stripped_from="home-1")
    before = replace(state, tick=499, ball=BallHeld("home-1"), shot_clock_ends=700)
    during = replace(before, tick=500, ball=loose)
    clocked, _ = run_shot_clock(before, during, TICK_HZ)
    assert clocked.shot_clock_ends == 700
    got_back = replace(clocked, tick=510, ball=BallHeld("home-3"))
    clocked, _ = run_shot_clock(clocked, got_back, TICK_HZ)
    assert clocked.shot_clock_ends == 700
