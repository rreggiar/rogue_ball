import json
import random

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import Shoot
from rogue_ball.sim.events import CallMissed, DefensiveThreeSeconds, ShootingFoul
from rogue_ball.sim.referees import (
    DEFENSIVE_THREE_SECONDS,
    SHOOTING_FOUL,
    miss_odds,
    move_crew,
    seat_crew,
)
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.shooting import launch_shot
from rogue_ball.sim.state import BallHeld, Role
from rogue_ball.sim.step import TICK_HZ
from rogue_ball.sim.three_seconds import THREE_SECONDS, run_defensive_three_seconds
from rogue_ball.snapshot import snapshot


def _ref(state, role):
    return next(r for r in state.crew.refs if r.role is role)


def test_the_crew_takes_the_three_spots_off_the_floor():
    state = five_out_vs_man()
    lead, trail, slot = (_ref(state, r) for r in (Role.LEAD, Role.TRAIL, Role.SLOT))
    assert lead.position.x < 0.0  # behind the baseline the offense attacks
    assert trail.position.y > court.WIDTH and slot.position.y < 0.0  # opposite sidelines
    assert trail.position.x > slot.position.x  # the trail stays behind the ball


def test_refs_run_toward_their_spots_and_watch_the_ball():
    state = five_out_vs_man()
    lead = _ref(state, Role.LEAD)
    moved = replace(state, crew=replace(state.crew, refs=tuple(
        replace(r, position=Point(30.0, 25.0)) if r.role is Role.LEAD else r
        for r in state.crew.refs)))
    after = _ref(move_crew(moved, TICK_HZ), Role.LEAD)
    assert after.position.distance_to(lead.position) < Point(30.0, 25.0).distance_to(lead.position)
    ball = state.player(state.ball.holder).position
    assert abs(after.heading - after.position.angle_to(ball)) < 1e-9


def test_a_change_of_ends_swaps_the_lead_and_the_trail():
    state = five_out_vs_man()
    other_end = replace(state, basket=court.RIGHT_RIM)
    after = move_crew(other_end, TICK_HZ)
    roles = {r.id: r.role for r in after.crew.refs}
    before = {r.id: r.role for r in state.crew.refs}
    assert roles["ref-1"] is Role.TRAIL and before["ref-1"] is Role.LEAD
    assert roles["ref-2"] is Role.LEAD and roles["ref-3"] is Role.SLOT


def test_the_snapshot_carries_the_crew_and_skips_it_without_one():
    state = five_out_vs_man()
    record = json.loads(json.dumps(snapshot(state)))
    assert [row[0] for row in record["refs"]] == ["ref-1", "ref-2", "ref-3"]
    assert "refs" not in snapshot(replace(state, crew=None))


def _at(state, pid, at):
    return replace(state, players=tuple(replace(p, position=at, target=at, velocity=Point(0, 0))
                                        if p.id == pid else p for p in state.players))


def _refs_at(state, where):
    """Every ref of the crew moved to `where` (role: point)."""
    return replace(state, crew=replace(state.crew, refs=tuple(
        replace(r, position=where.get(r.role, r.position)) for r in state.crew.refs)))


def _free_in_the_lane(state):
    """away-5 in the lane, out of arm's length of every man (all out on the perimeter)."""
    rim = state.basket
    return _at(state, "away-5", Point(rim.x + 6.0, rim.y + 3.0))


def _counts(state, ticks, rng):
    events = []
    for _ in range(ticks):
        state, called = run_defensive_three_seconds(replace(state, tick=state.tick + 1), rng,
                                                    TICK_HZ)
        events.extend(called)
    return state, events


def _odds(state):
    p = state.player("away-5")
    return miss_odds(state, DEFENSIVE_THREE_SECONDS, p.position, (p.id,))


def test_a_ref_misses_more_far_off_out_of_his_area_or_screened():
    state = _free_in_the_lane(five_out_vs_man())
    near = _odds(state)
    far = _odds(_refs_at(state, {Role.LEAD: Point(-2.0, -2.0)}))
    at = state.player("away-5").position
    lead = _ref(state, Role.LEAD).position
    body = Point((at.x + lead.x) / 2, (at.y + lead.y) / 2)
    screened = _odds(_at(state, "home-5", body))
    assert near < far and near < screened
    worse = _odds(replace(state, crew=replace(state.crew, accuracy=0.1)))
    better = _odds(replace(state, crew=replace(state.crew, accuracy=0.9)))
    assert better < near < worse


def test_with_no_crew_the_count_is_called_at_three_seconds():
    state = replace(_free_in_the_lane(five_out_vs_man()), crew=None)
    state, events = _counts(state, round(THREE_SECONDS * TICK_HZ) + 1, random.Random(0))
    assert isinstance(events[0], DefensiveThreeSeconds) and events[0].ref is None


def test_a_count_nobody_sees_is_missed_once_and_runs_on():
    state = _free_in_the_lane(five_out_vs_man())
    far = Point(court.LENGTH, court.WIDTH)  # the whole crew at the far corner: no look at all
    blind = _refs_at(state, {r: far for r in Role})
    assert _odds(blind) == 1.0
    rng = random.Random(0)
    blind, events = _counts(blind, round(THREE_SECONDS * TICK_HZ) + 2 * TICK_HZ, rng)
    (missed,) = events
    assert isinstance(missed, CallMissed) and missed.call == DEFENSIVE_THREE_SECONDS
    assert missed.player == "away-5" and missed.ref in {"ref-1", "ref-2", "ref-3"}
    assert blind.player("away-5").in_lane_since is not None  # the count runs on


def test_a_missed_count_still_running_is_caught_late():
    state = _free_in_the_lane(five_out_vs_man())
    far = Point(court.LENGTH, court.WIDTH)
    blind = _refs_at(state, {r: far for r in Role})
    rng = random.Random(0)
    blind, _ = _counts(blind, round(THREE_SECONDS * TICK_HZ) + 1, rng)
    looking = replace(blind, crew=seat_crew(blind).crew)  # the crew back on its spots
    _, events = _counts(looking, 20 * TICK_HZ, rng)
    called = [e for e in events if isinstance(e, DefensiveThreeSeconds)]
    assert len(called) == 1 and called[0].ref is not None
    assert not any(isinstance(e, CallMissed) for e in events)


def _fouled_layup(state):
    """home-1 3 ft in front of the rim, away-1 on top of him running into him, nobody else
    near. (2026-12-31, feature/contact-fouls: a still man on top of him is vertical, no foul;
    the foul is his run into the shooter, sim/contact_fouls.py.)"""
    rim = state.basket
    state = _at(state, "home-1", Point(rim.x + 3.0, rim.y))
    for i in range(1, 6):
        state = _at(state, f"away-{i}", Point(court.HALF_LENGTH, 5.0 + 8 * i))
    state = _at(state, "away-1", Point(rim.x + 2.0, rim.y))
    state = replace(state, players=tuple(replace(p, velocity=Point(10.0, 0.0))
                                         if p.id == "away-1" else p for p in state.players))
    return replace(state, ball=BallHeld("home-1"))


def _shots(state, seeds):
    out = []
    for seed in seeds:
        shot, events = launch_shot(state, Shoot("home-1"), random.Random(seed), TICK_HZ)
        out.append((shot.ball, events))
    return out


def test_a_shooting_foul_the_crew_misses_plays_on_with_no_free_throws():
    state = _fouled_layup(five_out_vs_man())
    far = Point(court.LENGTH, court.WIDTH)  # a far-off crew misses some it would have seen
    shots = _shots(_refs_at(state, {r: far for r in Role}), range(100))
    missed = [(ball, events) for ball, events in shots
              if any(isinstance(e, CallMissed) for e in events)]
    assert missed
    for ball, events in missed:
        (miss,) = [e for e in events if isinstance(e, CallMissed)]
        assert miss.call == SHOOTING_FOUL and miss.player == "away-1"
        assert ball.fouled_by is None and not any(isinstance(e, ShootingFoul) for e in events)


def test_the_crew_on_its_spots_calls_most_shooting_fouls():
    shots = _shots(_fouled_layup(five_out_vs_man()), range(200))
    called = sum(isinstance(e, ShootingFoul) for _, events in shots for e in events)
    missed = sum(isinstance(e, CallMissed) for _, events in shots for e in events)
    assert called > 4 * missed > 0 or (called > 0 and missed == 0)
