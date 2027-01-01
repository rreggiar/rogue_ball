import math
import random
from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.sim.autopilot import around_stolen, kept
from rogue_ball.sim.commands import Pass
from rogue_ball.sim.lanes import (
    IN_THE_WAY,
    LOW_HANDS,
    around,
    in_his_reach,
    lane_risk,
    leap,
    read_lane,
    throw,
)
from rogue_ball.sim.pass_types import (
    BOUNCE_AT,
    STYLES,
    G,
    PassType,
    flight_seconds,
    height,
    lift,
    reach,
)
from rogue_ball.sim.passing import (
    PASS_SPEED,
    TOSS_FROM,
    TOSS_SKILL,
    launch_pass,
    pass_seconds,
    pass_speed,
    throwable,
    thrown_as,
    thrown_sd,
    toss_from,
)
from rogue_ball.sim.profile import sample_profile
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallInFlight, Body
from rogue_ball.sim.step import TICK_HZ


def test_a_chest_pass_flies_flat_and_a_touch_slower_than_its_release_over_the_floor():
    seconds = flight_seconds(PassType.CHEST, 20.0, PASS_SPEED)
    angle = 0.5 * math.asin(G * 20.0 / PASS_SPEED ** 2)
    assert seconds == pytest.approx(20.0 / (PASS_SPEED * math.cos(angle)))
    assert 0.5 < seconds < 0.52  # 12 degrees up: 2% slower over the floor than 40 ft/s


def test_a_pass_beyond_a_chest_passs_reach_is_thrown_overhead_from_higher():
    passer = replace(five_out_vs_man().player("home-1"), body=Body())  # an average body
    far = reach(PassType.CHEST, PASS_SPEED)
    assert 25.0 < far < 40.0
    assert thrown_as(passer, far - 1.0) is PassType.CHEST
    assert thrown_as(passer, far + 1.0) is PassType.OVERHEAD
    assert reach(PassType.OVERHEAD, PASS_SPEED) > far
    assert STYLES[PassType.OVERHEAD].release > STYLES[PassType.CHEST].release
    assert pass_seconds(passer, 45.0) == flight_seconds(PassType.OVERHEAD, 45.0, PASS_SPEED)


def test_a_pass_beyond_any_reach_is_forced_at_the_steepest_angle():
    top = math.radians(STYLES[PassType.OVERHEAD].max_angle)
    d = reach(PassType.OVERHEAD, PASS_SPEED) + 20.0
    v = math.sqrt(G * d / math.sin(2 * top))
    expected = d / (v * math.cos(top))
    assert flight_seconds(PassType.OVERHEAD, d, PASS_SPEED) == pytest.approx(expected)


def test_the_ball_leaves_at_the_release_height_and_is_caught_at_his_hands():
    for kind in PassType:
        assert height(kind, 0.0, 1.0) == pytest.approx(STYLES[kind].release)
        assert height(kind, 1.0, 1.0) == pytest.approx(STYLES[kind].catch)
        assert lift(kind, 0.0, 1.0) == pytest.approx(0.0)
        assert lift(kind, 1.0, 1.0) == pytest.approx(0.0)
    assert lift(PassType.OVERHEAD, 0.5, 1.2) == pytest.approx(G * 1.2 ** 2 / 8)


def test_a_defender_can_only_get_a_hand_to_a_ball_within_his_reach_off_the_floor():
    d = five_out_vs_man().player("away-2")
    beside = Point(d.position.x + IN_THE_WAY + 1.0, d.position.y)
    assert in_his_reach(d, beside, 4.0)
    assert not in_his_reach(d, beside, LOW_HANDS - 0.1)
    assert in_his_reach(d, d.position, LOW_HANDS - 0.1)  # at his feet: it runs into him
    assert not in_his_reach(d, d.position, d.body.reach + leap(d) + 0.1)


def test_a_high_pass_sails_over_a_defender_standing_under_its_middle():
    """The same line, the ball 0.8 s in the air, is read near him; hanging 1.6 s it is
    over his reach in the middle, so he can only get to it near either end."""
    state = five_out_vs_man()
    start, end = Point(0.0, 40.0), Point(40.0, 40.0)
    mid = Point(20.0, 40.0)
    moved = {"home-1": replace(state.player("home-1"), position=start),
             "away-2": replace(state.player("away-2"), position=mid, heading=mid.angle_to(start))}
    players = tuple(moved.get(p.id, p) for p in state.players)
    state = replace(state, players=players)
    flat = BallInFlight("home-1", "home-4", start, end, 0, 16)
    high = replace(flat, arrival_tick=32)
    read = read_lane(state, flat, TICK_HZ)
    assert read is not None and read.defender == "away-2"
    assert read.point.distance_to(mid) < 5.0
    d = state.player("away-2")
    assert height(PassType.CHEST, 0.5, 1.6) > d.body.reach + leap(d)
    high_read = read_lane(state, high, TICK_HZ)
    assert high_read is None or high_read.point.distance_to(mid) > 5.0


def test_a_bounce_pass_is_slower_and_under_his_hands_through_the_middle():
    assert flight_seconds(PassType.BOUNCE, 20.0, PASS_SPEED) > 20.0 / PASS_SPEED * 1.2
    assert height(PassType.BOUNCE, BOUNCE_AT, 0.7) == 0.0
    assert height(PassType.BOUNCE, 0.5, 0.7) < LOW_HANDS
    assert height(PassType.BOUNCE, 1.0, 0.7) == pytest.approx(STYLES[PassType.BOUNCE].catch)


def test_a_lob_hangs_far_longer_than_a_chest_pass_over_the_same_distance():
    lob = flight_seconds(PassType.LOB, 20.0, PASS_SPEED)
    assert lob > 2 * flight_seconds(PassType.CHEST, 20.0, PASS_SPEED)
    assert height(PassType.LOB, 0.5, lob) > 12.0


def guarded_pass(fraction, length=24.0, off=2.0):
    """home-1 passes `length` ft to home-2, a defender standing `fraction` of the way
    along the line `off` ft off it, facing the ball; everyone else far away."""
    state = five_out_vs_man()
    start, end = Point(0.0, 40.0), Point(length, 40.0)
    at = Point(length * fraction, 40.0 + off)
    far = Point(-40.0, 80.0)
    moved = {"home-1": start, "home-2": end, "away-2": at}
    players = tuple(replace(p, position=moved[p.id], target=moved[p.id],
                            heading=moved[p.id].angle_to(start))
                    if p.id in moved else
                    replace(p, position=far, target=far) if p.team is not state.player(
                        "home-1").team else p
                    for p in state.players)
    return replace(state, players=players)


def test_a_passer_who_sees_the_read_bounces_it_by_a_defender_beside_the_lane():
    state = guarded_pass(0.5)
    cmd = Pass("home-1", "home-2")
    usual, _ = launch_pass(state, cmd, TICK_HZ)
    assert usual.ball.pass_type is PassType.CHEST
    assert read_lane(usual, usual.ball, TICK_HZ) is not None
    assert around(state, cmd, TICK_HZ) is PassType.BOUNCE
    thrown, started = throw(state, cmd, TICK_HZ)  # a forecast: he sees it
    assert thrown.ball.pass_type is PassType.BOUNCE and started.pass_type == "bounce"
    assert lane_risk(state, "home-1", "home-2", TICK_HZ) is None


def test_a_passer_lobs_over_a_defender_in_the_middle_of_a_long_lane():
    """36 ft, too far to bounce it: he gets a hand to the overhead pass; a lob goes over
    him and comes down before he can get back under it."""
    state = guarded_pass(0.5, length=36.0, off=0.0)
    cmd = Pass("home-1", "home-2")
    usual, _ = launch_pass(state, cmd, TICK_HZ)
    assert usual.ball.pass_type is PassType.OVERHEAD
    assert read_lane(usual, usual.ball, TICK_HZ) is not None
    assert around(state, cmd, TICK_HZ) is PassType.LOB


def test_a_safe_pass_is_thrown_as_usual():
    state = guarded_pass(0.5)
    cleared = replace(state, players=tuple(replace(p, position=Point(12.0, 70.0))
                                           if p.id == "away-2" else p for p in state.players))
    assert around(cleared, Pass("home-1", "home-2"), TICK_HZ) is None


def test_only_a_toss_specialist_throws_the_long_baseball_pass():
    passer = replace(five_out_vs_man().player("home-5"), body=Body())
    tosser = replace(passer, profile=replace(passer.profile, toss=TOSS_SKILL))
    assert thrown_as(passer, TOSS_FROM + 10.0) is PassType.OVERHEAD
    assert thrown_as(tosser, TOSS_FROM + 10.0) is PassType.TOSS
    assert thrown_as(tosser, TOSS_FROM - 1.0) is PassType.OVERHEAD
    assert PassType.TOSS in throwable(tosser, 60.0)
    assert PassType.TOSS not in throwable(passer, 60.0)
    assert PassType.TOSS not in throwable(tosser, TOSS_FROM - 1.0)
    assert PassType.CHEST not in throwable(passer, 60.0)  # beyond his chest pass's reach
    assert pass_seconds(tosser, 60.0) < pass_seconds(passer, 60.0)


def test_the_toss_rating_is_continuous_nearer_and_truer_the_better_it_is():
    """User, 2027-01-01: no threshold; the better his toss, the nearer he throws it from and
    the truer it goes, the same for the pass he throws and the pass the autopilot prices."""
    passer = replace(five_out_vs_man().player("home-5"), body=Body())
    def rated(toss):
        return replace(passer, profile=replace(passer.profile, toss=toss))
    ladder = [rated(t) for t in (0.7, 0.75, 0.8, 0.85, 0.9)]
    froms = [toss_from(p) for p in ladder]
    assert froms == sorted(froms, reverse=True) and froms[2] == TOSS_FROM
    sds = [thrown_sd(p, 60.0, PassType.TOSS) for p in ladder]
    assert sds == sorted(sds, reverse=True)
    assert toss_from(rated(0.5)) > 94.0  # an average man never throws it on a court's length
    near = rated(0.9)
    assert thrown_as(near, toss_from(near) + 1.0) is PassType.TOSS
    assert thrown_as(rated(0.8), toss_from(near) + 1.0) is PassType.OVERHEAD


def test_the_toss_is_rare_in_a_sampled_league():
    rng = random.Random(0)
    profiles = [sample_profile(rng, slot) for _ in range(400) for slot in range(1, 6)]
    share = sum(p.toss >= TOSS_SKILL for p in profiles) / len(profiles)
    assert 0.01 < share < 0.1
    bigs = sum(p.toss >= TOSS_SKILL for p in profiles[4::5]) / (len(profiles) / 5)
    assert bigs > share  # bigs lean to it, guards away


def test_strength_adds_only_a_little_a_sharp_small_guard_outthrows_a_strong_big():
    state = five_out_vs_man()
    guard, big = state.player("home-1"), state.player("home-5")
    assert big.body.weight_lb > guard.body.weight_lb
    assert 1.0 < pass_speed(big) / pass_speed(guard) < 1.06  # same passing, 60 lb heavier
    sharp = replace(guard, profile=replace(guard.profile, passing=0.7))
    assert pass_speed(sharp) > pass_speed(big)


def passing_at(state, passing):
    """home-1 with `passing`."""
    return replace(state, players=tuple(
        replace(p, profile=replace(p.profile, passing=passing)) if p.id == "home-1" else p
        for p in state.players))


def test_a_weak_passer_lacks_the_touch_to_bounce_or_lob_around_a_read():
    cmd = Pass("home-1", "home-2")
    assert around(passing_at(guarded_pass(0.5), STYLES[PassType.BOUNCE].skill), cmd,
                  TICK_HZ) is PassType.BOUNCE
    weak = passing_at(guarded_pass(0.5), STYLES[PassType.BOUNCE].skill - 0.05)
    assert around(weak, cmd, TICK_HZ) is None
    assert lane_risk(weak, "home-1", "home-2", TICK_HZ) is not None  # so he won't throw it
    long_lane = guarded_pass(0.5, length=36.0, off=0.0)
    assert around(passing_at(long_lane, STYLES[PassType.LOB].skill), cmd,
                  TICK_HZ) is PassType.LOB
    assert around(passing_at(long_lane, STYLES[PassType.LOB].skill - 0.05), cmd,
                  TICK_HZ) is None


def test_a_touch_pass_lands_closer_to_its_aim_for_a_better_passer():
    def spread(passing, kind):
        state = passing_at(guarded_pass(0.5), passing)
        aim, _ = launch_pass(state, Pass("home-1", "home-2"), TICK_HZ, kind=kind)
        rng = random.Random(0)
        misses = [launch_pass(state, Pass("home-1", "home-2"), TICK_HZ, rng, kind)[0]
                  .ball.end.distance_to(aim.ball.end) for _ in range(400)]
        return sum(misses) / len(misses)
    bounce = {p: spread(p, PassType.BOUNCE) for p in (0.4, 0.8)}
    chest = {p: spread(p, PassType.CHEST) for p in (0.4, 0.8)}
    assert bounce[0.4] / bounce[0.8] > chest[0.4] / chest[0.8] * 1.5  # touch on top of aim


def test_a_misread_pass_is_thrown_as_his_usual_pass_into_the_read():
    state = guarded_pass(0.5)
    thrown, _ = throw(state, Pass("home-1", "home-2", misread=True), TICK_HZ)
    assert thrown.ball.pass_type is PassType.CHEST
    assert read_lane(thrown, thrown.ball, TICK_HZ) is not None


def test_a_pass_around_a_read_is_priced_at_the_hands_its_error_carries_it_to():
    """A bounce by a defender beside the lane goes by him on its aim, but thrown off it by
    the passer's placement error it can come into his hands: `around_stolen` charges that,
    where a pass with no defender near its line pays nothing."""
    state = guarded_pass(0.5)
    passer, mate = state.player("home-1"), state.player("home-2")
    stolen = around_stolen(state, passer, mate, PassType.BOUNCE)
    assert 0.0 < stolen <= 0.5
    at = launch_pass(state, Pass("home-1", "home-2"), TICK_HZ, kind=PassType.BOUNCE)[0].ball.end
    assert kept(state, passer, mate, at, kind=PassType.BOUNCE) <= 1.0 - stolen
    cleared = replace(state, players=tuple(replace(p, position=Point(12.0, 70.0))
                                           if p.id == "away-2" else p for p in state.players))
    assert around_stolen(cleared, passer, mate, PassType.BOUNCE) == 0.0
