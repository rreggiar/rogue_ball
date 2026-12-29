import os
import random
import statistics
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from functools import partial

import pytest
from conftest import computed_once

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.autopilot import DefensiveCoach, OffensiveCoach, run_offense
from rogue_ball.sim.carrying import Carry
from rogue_ball.sim.commands import Drive, Shoot
from rogue_ball.sim.defense import update_defense_targets, zone_2_3_targets
from rogue_ball.sim.inbound import autopilot_throw
from rogue_ball.sim.pickup import PICKUP_DEPTH
from rogue_ball.sim.possession import change_possession
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import (
    BallHeld,
    BallInFlight,
    BallOut,
    DefenseCalls,
    GameState,
    Pickup,
    Scheme,
    Team,
)
from rogue_ball.sim.step import TICK_HZ, step
from rogue_ball.sim.transition import get_back, protect_spot

RIM = court.RIGHT_RIM  # away attacks it after the change; home defends it
BALL = Point(30.0, 25.0)


def turned_over(at: dict[str, Point]):
    """Away has just rebounded at BALL, attacking RIM; home players placed per `at`,
    the rest of home trailing the ball near the other rim."""
    state = change_possession(five_out_vs_man(), Team.AWAY, "away-1")
    trailing = {f"home-{i}": Point(15.0, 10.0 + 7 * i) for i in range(1, 6)}
    spots = {"away-1": BALL, **trailing, **at}
    players = tuple(replace(p, position=spots.get(p.id, p.position)) for p in state.players)
    return replace(state, players=players)


def test_the_first_defender_back_protects_the_rim_and_the_rest_sprint_to_it():
    """The rest sprint to the rim unless a man is still in front of them to pick up (a
    trailer behind the play): those they take and keep."""
    state = get_back(turned_over({"home-3": Point(80.0, 25.0)}))
    home = protect_spot(RIM, BALL)
    assert state.player("home-3").target == home
    assert state.player("home-3").assignment is None
    for i in (1, 2, 4, 5):
        d = state.player(f"home-{i}")
        if d.assignment is None:
            assert d.target == home
        else:
            man = state.player(d.assignment)
            assert man.position.distance_to(RIM) > d.position.distance_to(RIM)
    assert sum(state.player(f"home-{i}").assignment is None for i in (1, 2, 4, 5)) >= 3


def test_the_next_defender_back_stops_the_ball():
    state = get_back(turned_over({"home-3": Point(80.0, 25.0), "home-4": Point(40.0, 25.0)}))
    assert state.player("home-3").assignment is None
    assert state.player("home-4").assignment == "away-1"
    assert state.player("home-4").target.distance_to(RIM) < BALL.distance_to(RIM)


def test_back_in_time_everyone_takes_his_own_size():
    back = {f"home-{i}": Point(60.0, 10.0 + 7 * i) for i in range(1, 5)}
    back["home-5"] = Point(35.0, 25.0)  # the big is nearest the ball, but all are in time
    state = get_back(turned_over(back))
    men = [state.player(f"home-{i}").assignment for i in range(1, 6)]
    assert men == [f"away-{i}" for i in range(1, 6)]


def test_late_getting_back_the_nearest_takes_the_ball_and_they_cross_match():
    back = {f"home-{i}": Point(85.0, 10.0 + 7 * i) for i in range(1, 5)}  # back, but deep
    back["home-5"] = Point(35.0, 25.0)  # only the big can stop the ball in time
    # spec change: the ball is met at the arc by default (sim/pickup.py), where the deep
    # men are in time for it; this ball is called picked up at half court, as all were
    state = turned_over(back)
    state = replace(state, pickups=state.pickups.set(Team.HOME, (Pickup.HALF,) * 5))
    state = get_back(state)
    men = [state.player(f"home-{i}").assignment for i in range(1, 6)]
    assert None not in men and len(set(men)) == 5
    assert state.player("home-5").assignment == "away-1"


def test_a_cross_match_made_in_the_break_holds_while_both_are_back():
    """Matchups made in the break stick: re-dealing them every tick handed a shooter from
    one defender to another mid-pass and left him open. Crossed pairs trade back in the
    half court (sim/swaps.py)."""
    back = {f"home-{i}": Point(60.0, 10.0 + 7 * i) for i in range(1, 5)}
    back["home-5"] = Point(35.0, 25.0)
    state = get_back(turned_over(back))
    crossed = {"home-1": "away-4", "home-4": "away-1"}  # the guard on the 4, the 4 on the guard
    state = replace(state, players=tuple(replace(p, assignment=crossed.get(p.id, p.assignment))
                                         for p in state.players))
    state = get_back(state)
    assert {d: state.player(d).assignment for d in crossed} == crossed


def test_transition_ends_once_the_offense_settles_with_everyone_back():
    behind = turned_over({"away-1": Point(70.0, 25.0)})  # the defense is all behind the ball
    assert behind.transition and get_back(behind).transition
    back = {f"home-{i}": Point(86.0, 13.0 + 4 * i) for i in range(1, 6)}
    assert not get_back(turned_over({"away-1": Point(70.0, 25.0), **back})).transition


def test_transition_ends_with_the_ball_deeper_than_a_defender_once_all_are_in_their_half():
    """Brought up into the corner: a defender out on the far wing is farther from the rim
    than the ball, but he is back in his own half, so the half court has begun."""
    corner = Point(RIM.x - 2.0, 3.0)  # 22 ft from the rim, settled
    back = {f"home-{i}": Point(80.0, 13.0 + 4 * i) for i in range(1, 5)}
    back["home-5"] = Point(60.0, 40.0)  # 31 ft out on the weak side
    state = turned_over({"away-1": corner, **back})
    assert state.player("home-5").position.distance_to(RIM) > corner.distance_to(RIM)
    assert not get_back(state).transition


def _matched_up(handler: Point) -> GameState:
    """Away set up five out in the frontcourt, the ball with away-1 at `handler`; each home
    defender on his own man, between him and the rim."""
    men = {"away-1": handler, "away-2": Point(68.0, 8.0), "away-3": Point(68.0, 42.0),
           "away-4": Point(86.0, 3.0), "away-5": Point(86.0, 47.0)}
    at = dict(men)
    for i in range(1, 6):
        m = men[f"away-{i}"]
        at[f"home-{i}"] = Point(m.x + (RIM.x - m.x) * 0.15, m.y + (RIM.y - m.y) * 0.15)
    state = turned_over(at)
    return replace(state, players=tuple(
        replace(p, assignment=f"away-{p.id[-1]}") if p.id.startswith("home") else p
        for p in state.players))


def test_transition_ends_once_the_defense_is_back_and_matched_up_however_deep_the_ball():
    """A five-out offense running its set from 40 ft has not 'brought the ball up' by depth,
    but the defense is back with a man each: the break is over and the half court begins
    (a low man left at the rim would leave his shooter for the kick-out)."""
    handler = Point(RIM.x - 40.0, 25.0)
    assert not get_back(_matched_up(handler)).transition
    one_short = _matched_up(handler)
    one_short = replace(one_short, players=tuple(
        replace(p, assignment=None) if p.id == "home-3" else p for p in one_short.players))
    assert get_back(one_short).transition  # a man unguarded: still the break
    beaten = _matched_up(handler)
    beaten = replace(beaten, players=tuple(
        replace(p, position=Point(60.0, 42.0)) if p.id == "home-3" else p
        for p in beaten.players))
    assert get_back(beaten).transition  # his man is past him: still the break


def test_after_a_make_the_defense_waits_for_its_men_instead_of_running_out_to_them():
    back = {f"home-{i}": Point(50.0, 10.0 + 7 * i) for i in range(1, 6)}
    state = turned_over(back)  # the ball and every away player are deep at the other end
    state = get_back(state)
    for i in range(1, 6):
        d = state.player(f"home-{i}")
        assert d.assignment is not None
        if d.assignment != "away-1":
            # spec change: the break waits at each man's pickup point (sim/pickup.py), at
            # the arc by default, no longer a fixed 30 ft
            assert d.target.distance_to(RIM) <= PICKUP_DEPTH[Pickup.ARC] + 1e-9


def test_when_the_offense_settles_a_defender_without_a_man_picks_up_the_open_one():
    state = get_back(turned_over({"home-3": Point(80.0, 25.0), "home-4": Point(40.0, 25.0)}))
    assert state.player("home-3").assignment is None
    caught_up = {"away-1": Point(70.0, 25.0), "home-1": Point(85.0, 15.0),
                 "home-2": Point(85.0, 35.0), "home-4": Point(75.0, 25.0),
                 "home-5": Point(88.0, 25.0)}
    settled_state = replace(state, players=tuple(
        replace(p, position=caught_up.get(p.id, p.position)) for p in state.players))
    done = get_back(settled_state)
    men = [done.player(f"home-{i}").assignment for i in range(1, 6)]
    assert not done.transition and None not in men and len(set(men)) == 5


def test_a_zone_sprints_back_and_keeps_its_spots():
    state = turned_over({"home-3": Point(85.0, 20.0)})
    state = replace(state, calls=DefenseCalls(home=Scheme.ZONE_2_3))
    zone = zone_2_3_targets(state, state.team(Team.HOME))
    state = get_back(update_defense_targets(state))
    assert state.player("home-3").target == zone["home-3"]
    assert state.player("home-1").target == protect_spot(RIM, BALL)


def _rush_contests(seed: int) -> list[float]:
    """Home's holder drives the length of the floor on every possession (the exploit),
    pulling up if he is made to pick up his dribble: the contest on each of home's shots
    over five minutes, on possessions home got off a make or a defensive rebound (the
    get-back the transition defense is for; a live-ball turnover is a run-out)."""
    contests = []
    rng, state = random.Random(seed), five_out_vs_man()
    coaches = [DefensiveCoach(Team.AWAY), OffensiveCoach(Team.AWAY), DefensiveCoach(Team.HOME)]
    driving, got_back, carry = None, False, Carry(Team.AWAY)
    for _ in range(5 * 60 * 20):
        cmds = [c for co in coaches for c in co.call(state, rng)]
        on_ball = run_offense(state, rng, Team.AWAY)
        steer = carry.command(state, on_ball)  # away brings it up as the computer does
        cmds += on_ball + ([] if steer is None else [steer])
        if state.offense is Team.HOME and isinstance(state.ball, BallOut):
            throw = autopilot_throw(state, TICK_HZ)  # the scripted user throws it in
            cmds += [throw] if throw else []
        if state.offense is Team.HOME and isinstance(state.ball, BallHeld):
            holder = state.player(state.ball.holder)
            if holder.position.distance_to(state.basket) < 5 or state.ball.picked_up:
                cmds.append(Shoot(holder.id))  # at the rim, or pulling up off a dead dribble
            elif driving != holder.id:
                cmds.append(Drive(holder.id))
                driving = holder.id
        result = step(state, cmds, rng)
        state = result.state
        for e in result.events:
            if e.kind in ("ShotMade", "Rebound", "BallStripped", "PassStolen"):
                got_back = e.kind == "ShotMade" or (e.kind == "Rebound" and not e.offensive)
            if e.kind == "PossessionStarted":
                driving = None
            if e.kind == "ShotTaken" and state.player(e.shooter).team is Team.HOME and got_back:
                contests.append(e.contest)
    return contests


RUSH_SEEDS = range(144)
RUSH_CHUNK = 6  # seeds per chunk: about 12 s of play
RUSH_CHUNKS = range(len(RUSH_SEEDS) // RUSH_CHUNK)


def _rush_chunk(shared_dir, chunk: int) -> list[float]:
    """The contests of one chunk of RUSH_SEEDS, played once per test run (conftest)."""
    seeds = RUSH_SEEDS[chunk * RUSH_CHUNK:(chunk + 1) * RUSH_CHUNK]
    return computed_once(shared_dir, f"rush-contests-{chunk}",
                         lambda: [c for seed in seeds for c in _rush_contests(seed)])


@pytest.mark.slow
@pytest.mark.parametrize("chunk", RUSH_CHUNKS)
def test_rush_seeds_are_played_for_the_pooled_contest(shared_dir, chunk):
    """No check of its own: it plays one chunk of the seeds the next test pools, so xdist
    spreads the 144 games over its workers. The next test plays any chunk not yet played
    and waits for one being played."""
    _rush_chunk(shared_dir, chunk)


@pytest.mark.slow
def test_a_rush_after_a_change_of_possession_meets_a_contest(shared_dir):
    if not os.environ.get("PYTEST_XDIST_WORKER"):  # run alone: a pool plays the chunks
        with ProcessPoolExecutor(6) as pool:
            list(pool.map(partial(_rush_chunk, shared_dir), RUSH_CHUNKS))
    contests = [c for chunk in RUSH_CHUNKS for c in _rush_chunk(shared_dir, chunk)]
    # 12 seeds (about 80 shots, se 0.25 ft) failed on noise alone. 36 seeds (about 270
    # shots, se 0.21 ft) failed too on fix/zone-depth: seeds 0-35 gave 4.0-4.29 there
    # against 3.82-3.97 on main, though over 1296 seeds the two are 3.66 and 3.62 (se
    # 0.035). Spec change: 144 seeds (about 1050 shots, se 0.11 ft), the same limit.
    assert len(contests) > 900
    assert statistics.mean(contests) < 4.2  # about 5.8 before transition defense; 3.6 now


def test_a_denied_man_running_ahead_is_picked_up_not_left_for_the_rim():
    """Every home defender trails the ball. Away's 2 runs ahead to the corner: by the
    break's rule nobody has him and everyone sprints to the rim; denied, the cheapest
    defender takes him at once and heads for him, not the rim."""
    corner = Point(RIM.x - 2.0, 3.0)
    state = turned_over({"away-2": corner})
    plain = get_back(state)
    assert all(d.assignment != "away-2" for d in plain.team(Team.HOME))
    denied = get_back(replace(state, calls=state.calls.set_deny(Team.HOME, 2)))
    (shadow,) = [d for d in denied.team(Team.HOME) if d.assignment == "away-2"]
    assert shadow.target.distance_to(corner) < 5.0
    assert all(d.target == protect_spot(RIM, BALL) for d in denied.team(Team.HOME)
               if d.id != shadow.id and d.assignment is None)


def test_of_two_back_in_time_the_big_protects_the_rim():
    """Outnumbered, the low man is the big when he is as near as the guard: his reach and
    contest are worth more at the rim (`rim_value`), though the guard is faster there."""
    state = get_back(turned_over({"home-1": Point(82.0, 21.0), "home-5": Point(82.0, 29.0)}))
    home = protect_spot(RIM, BALL)
    assert state.player("home-1").body.height_in < state.player("home-5").body.height_in
    assert state.player("home-5").target == home
    assert state.player("home-1").assignment is not None  # the guard takes a man instead


def test_a_pass_ahead_to_a_man_spotting_up_past_his_defender_stays_his():
    """The ball is thrown ahead to away-2, already in the corner past his defender home-2.
    He is not attacking the rim, so home-2 keeps him and chases; the far corner's defender
    is not pulled 44 ft across to stop him, leaving his own man (user log threat02.jsonl
    tick 8306)."""
    corner, far = Point(RIM.x - 2.0, 3.0), Point(RIM.x - 3.0, 47.0)
    state = turned_over({"away-2": corner, "away-5": far, "home-2": Point(64.0, 4.0),
                         "home-4": Point(RIM.x - 8.0, 45.0)})
    state = replace(state, players=tuple(
        replace(p, target=p.position, assignment={"home-2": "away-2", "home-4": "away-5"}
                .get(p.id, p.assignment)) for p in state.players),
        ball=BallInFlight("away-1", "away-2", BALL, corner, state.tick, state.tick + 30))
    after = get_back(state)
    assert after.player("home-2").assignment == "away-2"
    assert after.player("home-4").assignment == "away-5"


def test_a_ball_past_its_defender_and_at_the_rim_goes_to_a_stopper():
    """Running at the rim past his defender, the ball goes to the man back to stop it."""
    state = turned_over({"home-1": Point(25.0, 25.0), "home-3": Point(80.0, 25.0)})
    state = replace(state, players=tuple(
        replace(p, assignment="away-1") if p.id == "home-1"
        else replace(p, target=RIM) if p.id == "away-1" else p for p in state.players))
    after = get_back(state)
    assert after.player("home-1").assignment != "away-1"


def test_a_denied_man_ahead_of_the_ball_is_played_goal_side_not_from_the_lane():
    """Off an inbound from deep, the denied man leaks out ahead of the ball: his denier runs
    with him goal side, not back in the lane toward the ball, where he trailed him by 20 ft
    (user log threat02.jsonl tick 8250)."""
    runner = Point(40.0, 9.0)
    state = turned_over({"away-2": runner, "home-2": Point(37.0, 10.0)})
    state = replace(state, calls=state.calls.set_deny(Team.HOME, 2), players=tuple(
        replace(p, assignment="away-2") if p.id == "home-2"
        else replace(p, velocity=Point(16.0, -1.0), target=Point(89.0, 3.0))
        if p.id == "away-2" else p for p in state.players))
    spot = get_back(state).player("home-2").target
    assert spot.distance_to(RIM) < runner.distance_to(RIM)  # goal side of him
