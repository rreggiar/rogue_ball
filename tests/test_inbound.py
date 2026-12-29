import math
import random
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.autopilot import run_offense
from rogue_ball.sim.commands import Drive, Pass, SetInbounder, Shoot, Steer
from rogue_ball.sim.events import CommandRejected, FiveSeconds, Inbounded, PassCaught
from rogue_ball.sim.inbound import (
    COUNT_SECONDS,
    FORCE_SECONDS,
    REACH_SECONDS,
    SET_SECONDS,
    autopilot_throw,
    dead_ball,
    hash_spot,
    inbound_targets,
    meet_spot,
    resolve_inbound,
)
from rogue_ball.sim.lanes import lane_risk
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallDead, BallInFlight, BallOut, BreakDefense, Team
from rogue_ball.sim.step import TICK_HZ, step
from rogue_ball.sim.transition import DENY_GAP, PRESS_GAP, press_break

RIM = court.LEFT_RIM  # home scores here; away throws it in from behind this baseline


def made_basket():
    """Home has just scored; away-4 is nearest the rim (away-1, the point guard, is not
    a candidate to inbound)."""
    state = five_out_vs_man()
    spots = {"away-4": Point(8.0, 22.0), "away-1": Point(7.0, 27.0)}
    players = tuple(replace(p, position=spots.get(p.id, p.position)) for p in state.players)
    return dead_ball(replace(state, players=players), TICK_HZ)


def test_a_make_goes_dead_under_the_rim_for_the_other_team():
    state = made_basket()
    ball = state.ball
    assert state.offense is Team.AWAY and state.transition
    assert isinstance(ball, BallDead) and ball.start == ball.end == RIM
    assert (ball.inbounder, ball.receiver) == ("away-4", "away-1")
    assert ball.spot.x < 0.0  # out of bounds, behind the baseline


def test_a_dead_ball_cannot_be_shot_passed_or_driven():
    state = made_basket()
    cmds = [Shoot("away-4"), Pass("away-4", "away-1"), Drive("away-4")]
    events = step(state, cmds, random.Random(0)).events
    assert sum(isinstance(e, CommandRejected) for e in events) == 3


def test_the_inbounder_takes_it_out_of_the_net_once_it_is_in_reach():
    state = made_basket()
    state = replace(state, players=tuple(replace(p, position=RIM) if p.id == "away-4" else p
                                         for p in state.players))
    reach = state.ball.launch_tick + math.ceil(REACH_SECONDS * TICK_HZ)
    early, _ = resolve_inbound(replace(state, tick=reach - 1), TICK_HZ)
    caught, _ = resolve_inbound(replace(state, tick=reach), TICK_HZ)
    assert isinstance(early.ball, BallDead) and isinstance(caught.ball, BallOut)
    assert reach < state.ball.arrival_tick  # before it reaches the floor


def test_the_point_guard_comes_back_to_meet_the_ball():
    state = inbound_targets(made_basket())
    assert state.player("away-1").target == meet_spot(state.ball.spot, state.basket)
    assert state.player("away-4").target == state.ball.end


def test_the_sim_never_throws_it_in_for_him():
    """Nobody decides for the inbounder (the user's case): he goes out, holds it, and the
    count runs out."""
    state, rng, events = made_basket(), random.Random(0), []
    for _ in range(8 * TICK_HZ):
        result = step(state, [], rng)
        state, events = result.state, [*events, *result.events]
        if any(isinstance(e, FiveSeconds) for e in result.events):
            break
    assert not any(isinstance(e, Inbounded) for e in events)
    assert any(isinstance(e, FiveSeconds) and e.inbounder == "away-4" for e in events)


def test_the_autopilot_inbounder_steps_out_and_throws_it_in_to_the_point_guard():
    state, rng, thrown_from = made_basket(), random.Random(0), None
    for _ in range(8 * TICK_HZ):
        prev = state
        result = step(state, run_offense(state, rng, Team.AWAY), rng)
        state = result.state
        if any(isinstance(e, Inbounded) for e in result.events):
            thrown_from = prev.player("away-4").position
        if any(isinstance(e, PassCaught) for e in result.events):
            break
    assert thrown_from is not None and thrown_from.x < 0.0
    assert state.ball.holder == "away-1"
    # He pulls up on the catch, his handler to take him on (spec, 2026-12-23), and never
    # steps back against his run (user, steering_fixes.jsonl: "a weird back step").
    caught = state.player("away-1")
    run = math.atan2(caught.velocity.y, caught.velocity.x)
    back = 0.0  # feet he gives back against his run: 3.4 before the fix, a 0.4 settle now
    for _ in range(TICK_HZ):
        before = state.player("away-1").position
        state = step(state, [], rng).state
        after = state.player("away-1").position
        along = (after.x - before.x) * math.cos(run) + (after.y - before.y) * math.sin(run)
        back += max(0.0, -along)
    assert back < 0.5
    assert state.player("away-1").velocity.distance_to(Point(0.0, 0.0)) < 0.5


def chosen(slot):
    """Away sets its inbounder to `slot`, then home scores."""
    state = step(five_out_vs_man(), [SetInbounder(Team.AWAY, slot)], random.Random(0)).state
    return dead_ball(state, TICK_HZ).ball


def test_a_team_can_choose_its_inbounder_and_the_1_receives():
    ball = chosen(5)
    assert (ball.inbounder, ball.receiver) == ("away-5", "away-1")


def test_when_the_1_inbounds_the_2_receives():
    ball = chosen(1)
    assert (ball.inbounder, ball.receiver) == ("away-1", "away-2")


def test_no_choice_means_the_player_nearest_the_rim():
    state = step(made_basket(), [SetInbounder(Team.AWAY, None)], random.Random(0)).state
    assert state.inbound[Team.AWAY] is None
    assert (state.ball.inbounder, state.ball.receiver) == ("away-4", "away-1")


def test_an_inbounder_outside_slots_1_to_5_is_rejected():
    events = step(five_out_vs_man(), [SetInbounder(Team.AWAY, 6)], random.Random(0)).events
    assert any(isinstance(e, CommandRejected) for e in events)


def out_of_bounds(receiver_at=None, extra=None):
    """Away-4 holds the ball out of bounds at his spot, set (there SET_SECONDS), away-1 at
    `receiver_at` (default: still near the rim, not yet at the meet spot)."""
    state = made_basket()
    dead = state.ball
    out = BallOut(dead.inbounder, dead.receiver, dead.spot, state.tick,
                  out=state.tick - round(SET_SECONDS * TICK_HZ))
    spots = {"away-4": dead.spot, "away-1": receiver_at or Point(7.0, 27.0), **(extra or {})}
    players = tuple(replace(p, position=spots.get(p.id, p.position)) for p in state.players)
    return replace(state, ball=out, players=players)


def test_a_throw_in_called_before_he_is_out_waits_for_him():
    state = out_of_bounds()
    state = replace(state, players=tuple(replace(p, position=RIM) if p.id == "away-4" else p
                                         for p in state.players))
    result = step(state, [Pass("away-4", "away-3")], random.Random(0))
    assert not any(isinstance(e, (Inbounded, CommandRejected)) for e in result.events)
    assert isinstance(result.state.ball, BallOut) and result.state.ball.called == "away-3"
    state = result.state
    for _ in range(200):
        result = step(state, [], random.Random(0))
        if any(isinstance(e, Inbounded) for e in result.events):
            break
        state = result.state
    assert Inbounded(result.state.tick, "away-4", "away-3") in result.events


def test_out_at_his_spot_he_sets_his_feet_before_the_throw():
    """Spec (user, 2026-12-16: the inbound takes a little longer): a throw-in called the
    moment he reaches his spot waits SET_SECONDS."""
    state = out_of_bounds()
    state = replace(state, ball=replace(state.ball, out=None))
    result = step(state, [Pass("away-4", "away-3")], random.Random(0))
    assert not any(isinstance(e, Inbounded) for e in result.events)
    ticks = 1
    while not any(isinstance(e, Inbounded) for e in result.events):
        result = step(result.state, [], random.Random(0))
        ticks += 1
    assert ticks >= SET_SECONDS * TICK_HZ


def test_once_out_the_inbounder_can_throw_it_to_anyone():
    result = step(out_of_bounds(), [Pass("away-4", "away-3")], random.Random(0))
    assert Inbounded(result.state.tick, "away-4", "away-3") in result.events
    assert isinstance(result.state.ball, BallInFlight) and result.state.ball.receiver == "away-3"


def test_the_autopilot_waits_for_the_receiver_to_reach_his_spot():
    assert autopilot_throw(out_of_bounds(), TICK_HZ) is None
    state = out_of_bounds(receiver_at=meet_spot(made_basket().ball.spot, made_basket().basket))
    assert autopilot_throw(state, TICK_HZ) == Pass("away-4", "away-1")


def test_the_autopilot_throws_away_from_a_defender_in_the_receivers_lane():
    """Spec change (was: halfway along the lane): the inbounder lobs over a man halfway
    (sim/lanes.py `throw`); three quarters of the way, he is under where it comes down."""
    meet = meet_spot(made_basket().ball.spot, made_basket().basket)
    spot = made_basket().ball.spot
    in_lane = Point(spot.x + (meet.x - spot.x) * 0.75, spot.y + (meet.y - spot.y) * 0.75)
    state = out_of_bounds(receiver_at=meet, extra={"home-1": in_lane})
    assert lane_risk(state, "away-4", "away-1", TICK_HZ) is not None
    throw = autopilot_throw(state, TICK_HZ)
    assert throw is not None and throw.receiver != "away-1"
    assert lane_risk(state, "away-4", throw.receiver, TICK_HZ) is None


def covered(after_seconds):
    """Away-4 out at his spot, away-1 at the meet spot, every pass read: each away
    receiver has a home defender standing three quarters of the way along his lane, facing
    the ball. The count is at `after_seconds`. (Spec change, was halfway: the inbounder
    lobs a 31-ft pass over a man halfway, sim/lanes.py `throw`.)"""
    spot = made_basket().ball.spot
    state = out_of_bounds(receiver_at=meet_spot(spot, made_basket().basket))
    mates = [p for p in state.team(Team.AWAY) if p.id != "away-4"]
    in_lane = {f"home-{i}": Point(spot.x + (m.position.x - spot.x) * 0.75,
                                  spot.y + (m.position.y - spot.y) * 0.75)
               for i, m in enumerate(mates, start=1)}
    players = tuple(replace(p, position=in_lane[p.id],
                            heading=in_lane[p.id].angle_to(spot)) if p.id in in_lane else p
                    for p in state.players)
    since = state.tick - round(after_seconds * TICK_HZ)
    return replace(state, players=players, ball=replace(state.ball, since=since))


def test_with_everyone_covered_the_autopilot_holds_the_ball():
    state = covered(after_seconds=1.0)
    assert all(lane_risk(state, "away-4", m.id, TICK_HZ) is not None
               for m in state.team(Team.AWAY) if m.id != "away-4")
    assert autopilot_throw(state, TICK_HZ) is None


def test_at_the_force_count_the_autopilot_throws_to_the_receiver_anyway():
    throw = autopilot_throw(covered(after_seconds=FORCE_SECONDS), TICK_HZ)
    assert throw == Pass("away-4", "away-1")


def test_five_seconds_turns_it_over_at_the_same_spot():
    state = covered(after_seconds=COUNT_SECONDS)
    spot = state.ball.spot
    after, events = resolve_inbound(state, TICK_HZ)
    assert FiveSeconds(state.tick, "away-4") in events
    assert after.offense is Team.HOME and after.basket == RIM
    ball = after.ball
    nearest = min(state.team(Team.HOME), key=lambda p: p.position.distance_to(spot))
    assert isinstance(ball, BallOut) and ball.spot == spot and ball.since == state.tick
    assert ball.inbounder == nearest.id
    assert ball.receiver == ("home-2" if nearest.id == "home-1" else "home-1")


def pressing(call):
    """Away is out of bounds to throw it in; home's break call is `call`."""
    state = out_of_bounds()
    return replace(state, calls=state.calls.set_break_defense(Team.HOME, call))


def test_the_press_guards_the_inbounder_and_fronts_the_receiver():
    state = pressing(BreakDefense.PRESS)
    spot, receiver = state.ball.spot, state.player("away-1").position
    pressed = press_break(state)
    by_spot = min(state.team(Team.HOME), key=lambda d: d.position.distance_to(spot))
    guard = pressed.player(by_spot.id)
    assert guard.target.distance_to(spot) == pytest.approx(PRESS_GAP)
    assert 0.0 < guard.target.x < court.LENGTH  # in bounds, in front of him
    fronting = [d for d in pressed.team(Team.HOME) if d.id != by_spot.id
                and d.target.distance_to(receiver) == pytest.approx(DENY_GAP)]
    assert len(fronting) == 1
    assert fronting[0].target.distance_to(spot) < receiver.distance_to(spot)


def test_without_the_press_the_throw_in_is_left_alone():
    state = pressing(BreakDefense.NORMAL)
    assert press_break(state) == state


def _out(state, rng, limit=8 * TICK_HZ):
    """Step until the dead ball is out with its inbounder."""
    for _ in range(limit):
        if isinstance(state.ball, BallOut):
            return state
        state = step(state, [], rng).state
    raise AssertionError("never out")


def test_a_steered_receiver_gets_open_where_pointed_and_catches_it_there():
    """User, 2026-12-23: steering on inbounds to the designated receiver. (Spec change,
    2026-12-28, feature/pace-and-sprint: at his run, slower than his old pace, he is
    still on his way when it is thrown, so it leads him on along his run, past where he
    was pointed, not to that spot itself; either way it is never pulled back.)"""
    rng = random.Random(0)
    state = _out(made_basket(), rng)
    receiver = state.ball.receiver
    start = state.player(receiver).position
    for _ in range(TICK_HZ):  # a second up the sideline, away from the meet spot
        state = step(state, [Steer(receiver, 1.0, 1.0)], rng).state
    assert state.ball.steered
    moved = state.player(receiver).position
    assert moved.x > start.x + 3.0 and moved.y > start.y
    meet = meet_spot(state.ball.spot, state.basket)
    assert state.player(receiver).target != meet  # not pulled back
    run_to = state.player(receiver).target
    for _ in range(8 * TICK_HZ):
        result = step(state, [Pass(state.ball.inbounder, receiver)]
                      if isinstance(state.ball, BallOut) else [], rng)
        state = result.state
        if isinstance(state.ball, BallInFlight):
            to = state.player(receiver).target
            assert to == state.ball.end  # he goes to meet it ...
            assert to.distance_to(meet) >= run_to.distance_to(meet)  # ... on his run
        if any(isinstance(e, PassCaught) for e in result.events):
            break
    assert state.ball.holder == receiver


def test_a_sideline_receiver_comes_up_the_floor_from_the_backcourt():
    """Home attacks the left rim: a spot at x 70 is its backcourt; the receiver meets it
    MEET_UP nearer half court, MEET_OFF in from the line."""
    meet = meet_spot(Point(70.0, -2.0), court.LEFT_RIM)
    assert meet.x == pytest.approx(64.0) and meet.y == pytest.approx(12.0)


def test_a_midcourt_receiver_meets_it_in_the_frontcourt():
    meet = meet_spot(Point(court.HALF_LENGTH, 52.0), court.LEFT_RIM)
    assert meet.x < court.HALF_LENGTH and meet.y == pytest.approx(38.0)


def test_a_frontcourt_receiver_comes_back_toward_half_court_but_stays_in_it():
    assert meet_spot(Point(28.0, -2.0), court.LEFT_RIM).x == pytest.approx(34.0)
    assert meet_spot(Point(44.0, -2.0), court.LEFT_RIM).x < court.HALF_LENGTH


def test_the_hash_is_28_feet_from_the_baseline_the_team_attacks():
    assert hash_spot(court.LEFT_RIM, Point(60.0, 10.0)).x == pytest.approx(28.0)
    assert hash_spot(court.RIGHT_RIM, Point(30.0, 40.0)).x == pytest.approx(court.LENGTH - 28.0)
