"""The referees as drawn (render/referees.py): which ref signals what, for how long, and
the poses of his arms."""

import math

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.render.figure import figure
from rogue_ball.render.referees import (
    REF_HEIGHT,
    SIGNAL_SECONDS,
    WHISTLE_SECONDS,
    Signal,
    call_for,
    call_seconds,
    ref_floor,
    signal_arms,
    signal_at,
)
from rogue_ball.sim.events import CallMissed, OutOfBounds, ShootingFoul, ThreeSeconds
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Role


def _ref(state, role):
    return next(r for r in state.crew.refs if r.role is role)


def test_a_foul_is_whistled_then_a_fist_then_the_chop_and_then_it_is_over():
    state = five_out_vs_man()
    call = call_for(ShootingFoul(5, "home-1", "away-1"), state, start=4.0)
    assert call.signals == (Signal.WHISTLE, Signal.FIST, Signal.CHOP)
    assert signal_at(call, 0.0) is Signal.WHISTLE
    assert signal_at(call, WHISTLE_SECONDS + 0.01) is Signal.FIST
    assert signal_at(call, WHISTLE_SECONDS + SIGNAL_SECONDS + 0.01) is Signal.CHOP
    assert signal_at(call, call_seconds(call)) is None
    assert signal_at(call, -0.1) is None
    assert call_seconds(call) < 3.0  # short: play goes on under it
    assert "SHOOTING FOUL" in call.label and "AWAY 1" in call.label


def test_the_ref_the_sim_names_makes_the_call_at_the_spot_he_saw():
    state = five_out_vs_man()
    slot = _ref(state, Role.SLOT)
    call = call_for(ThreeSeconds(5, "home", "home-5", slot.id, 6.0, 22.0), state, 4.0)
    assert call.ref == slot.id and call.toward == Point(6.0, 22.0)
    assert call.signals == (Signal.WHISTLE, Signal.LEVEL)


def test_without_a_named_ref_the_nearest_one_calls_it():
    state = five_out_vs_man()
    shooter = state.player("home-1").position
    call = call_for(ShootingFoul(5, "home-1", "home-1"), state, 4.0)
    nearest = min(state.crew.refs, key=lambda r: r.position.distance_to(shooter))
    assert call.ref == nearest.id


def test_out_of_bounds_points_toward_the_basket_of_the_team_that_gets_the_ball():
    state = five_out_vs_man()  # home attacks the left rim; a home turnover goes to away
    call = call_for(OutOfBounds(5, "home", "home-1"), state, 4.0)
    ref = next(r for r in state.crew.refs if r.id == call.ref)
    assert call.toward.x == court.RIGHT_RIM.x and call.toward.y == ref.position.y


def test_a_missed_call_and_a_game_without_a_crew_show_nothing():
    state = five_out_vs_man()
    assert call_for(CallMissed(5, "three seconds", "home-5", "ref-1", 6.0, 22.0), state, 4.0) is None
    no_crew = replace(state, crew=None)
    assert call_for(ShootingFoul(5, "home-1", "away-1"), no_crew, 4.0) is None


def _standing():
    return figure(Point(10.0, 10.0), 0.0, 0.0, REF_HEIGHT, 0.0, 0.0)


def test_a_fist_goes_straight_up_over_his_head():
    fig = signal_arms(_standing(), Signal.FIST, Point(0.0, 0.0), REF_HEIGHT)
    assert fig.hands[1].z > fig.head.z
    assert fig.hands[1].at == fig.shoulders[1].at
    assert fig.hands[0] == _standing().hands[0]  # the other arm stays down


def test_the_whistle_is_at_his_mouth_with_the_other_arm_up():
    fig = signal_arms(_standing(), Signal.WHISTLE, Point(0.0, 0.0), REF_HEIGHT)
    assert abs(fig.hands[1].z - fig.head.z) < 0.1 * REF_HEIGHT
    assert fig.hands[0].z > fig.head.z


def test_a_level_arm_points_at_its_target_and_a_chop_points_down_at_it():
    toward = Point(10.0, 30.0)  # straight along +y from him
    level = signal_arms(_standing(), Signal.LEVEL, toward, REF_HEIGHT)
    shoulder, hand = level.shoulders[1], level.hands[1]
    assert math.isclose(hand.z, shoulder.z)
    assert math.isclose(math.atan2(hand.at.y - shoulder.at.y, hand.at.x - shoulder.at.x),
                        math.atan2(toward.y - shoulder.at.y, toward.x - shoulder.at.x))
    chop = signal_arms(_standing(), Signal.CHOP, toward, REF_HEIGHT)
    assert chop.hands[1].z < chop.shoulders[1].z
    assert signal_arms(_standing(), None, toward, REF_HEIGHT) == _standing()


def test_a_ref_is_drawn_between_where_he_was_and_where_he_is():
    state = five_out_vs_man()
    lead = _ref(state, Role.LEAD)
    moved = replace(state.crew, refs=tuple(
        replace(r, position=Point(r.position.x + 2.0, r.position.y)) if r is lead else r
        for r in state.crew.refs))
    now = next(r for r in moved.refs if r.id == lead.id)
    assert ref_floor(state.crew, moved, now, 0.5) == Point(lead.position.x + 1.0, lead.position.y)
    assert ref_floor(None, moved, now, 0.5) == now.position
