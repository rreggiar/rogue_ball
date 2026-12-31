import math
from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.sim.contact import separate
from rogue_ball.sim.facing import wrap_angle
from rogue_ball.sim.hips import (
    BACKPEDAL,
    HIP_TURN,
    SLIDE,
    STANCE_BACK,
    hip_past,
    hips_target,
    in_gait,
    in_stance,
    update_hips,
)
from rogue_ball.sim.movement import update_movement
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, BoxingOut
from rogue_ball.sim.step import DT


def test_ahead_of_his_hips_he_runs_at_full_pace():
    assert in_gait(0.0, Point(10.0, 0.0), 10.0) == Point(10.0, 0.0)


def test_across_his_hips_he_slides_and_back_over_his_heels_he_backpedals():
    assert in_gait(0.0, Point(0.0, 10.0), 10.0).y == pytest.approx(SLIDE * 10.0)
    assert in_gait(0.0, Point(-10.0, 0.0), 10.0).x == pytest.approx(-BACKPEDAL * 10.0)


def test_giving_ground_he_still_slides_across_at_his_full_slide():
    v = in_gait(0.0, Point(-10.0, 10.0), 10.0)
    assert v.x == pytest.approx(-BACKPEDAL * 10.0)
    assert v.y == pytest.approx(SLIDE * 10.0)


def test_the_gait_turns_with_his_hips():
    v = in_gait(math.pi / 2, Point(0.0, -10.0), 10.0)  # hips up the floor, run down it
    assert v.x == pytest.approx(0.0, abs=1e-9) and v.y == pytest.approx(-BACKPEDAL * 10.0)


def facing_off(gap=3.0):
    """home-1 holding the ball 25 ft from the rim, away-1 `gap` feet in front of him on
    the line to the rim, hips square to it."""
    state = five_out_vs_man()
    rim = state.basket
    toward = -1.0 if rim.x < 47.0 else 1.0
    one = replace(state.player("home-1"), position=Point(rim.x - toward * 25.0, rim.y))
    guard = replace(state.player("away-1"), assignment=one.id,
                    position=Point(one.position.x + toward * gap, rim.y),
                    hips=rim.angle_to(one.position))
    players = tuple({one.id: one, guard.id: guard}.get(p.id, p) for p in state.players)
    return replace(state, players=players, ball=BallHeld(one.id)), toward


def test_square_in_front_of_his_man_the_ball_defender_is_in_stance():
    state, _ = facing_off()
    guard = state.player("away-1")
    assert in_stance(state, guard) == state.player("home-1")
    assert not hip_past(guard, state.player("home-1"))


def test_once_the_handler_is_past_his_hip_he_is_out_of_stance():
    state, toward = facing_off()
    guard = state.player("away-1")
    one = replace(state.player("home-1"),
                  position=Point(guard.position.x + toward * 1.0, guard.position.y + 2.0))
    state = replace(state, players=tuple(one if p.id == one.id else p for p in state.players))
    assert hip_past(guard, one) and in_stance(state, guard) is None


def test_hips_turn_at_their_share_of_his_turn_rate():
    state = five_out_vs_man()
    p = state.player("home-2")
    p = replace(p, hips=0.0, target=Point(p.position.x, p.position.y + 30.0))  # a quarter turn
    state = replace(state, players=tuple(p if o.id == p.id else o for o in state.players))
    turned = update_hips(state, DT).player(p.id)
    assert turned.hips == pytest.approx(HIP_TURN * p.turn_rate * DT)
    assert turned.heading == p.heading  # his eyes are another matter


def test_a_defender_square_in_front_holds_a_driver_to_his_backpedal():
    """The contain from bodies alone: home-1 drives straight at the rim into away-1, who
    stays 3 ft goal side of him. Once they meet, the driver gains ground at about the
    guard's backpedal in stance (contact pushes him a little past it), not at his own pace.
    (2026-12-31, fix/hips-follow-eyes: the stance's retreat is STANCE_BACK, split from an
    upright man's BACKPEDAL; same spec, renamed share.)"""
    state, toward = facing_off()
    rim = state.basket
    one, guard = state.player("home-1"), state.player("away-1")
    players = tuple(replace(p, target=rim) if p.id == one.id
                    else replace(p, target=p.position) for p in state.players)
    state = replace(state, players=players)
    to_rim = []
    for _ in range(30):
        driver = state.player(one.id)
        stay = Point(driver.position.x + toward * 3.0, driver.position.y)
        state = replace(state, tick=state.tick + 1, players=tuple(
            replace(p, target=stay) if p.id == guard.id else p for p in state.players))
        state = separate(update_movement(update_hips(state, DT), DT))
        to_rim.append(state.player(one.id).position.distance_to(rim))
    met = 10  # ticks: they are in contact by then
    pace = (to_rim[met] - to_rim[-1]) / ((len(to_rim) - 1 - met) * DT)
    assert in_stance(state, state.player(guard.id)) is not None
    assert pace <= 1.5 * STANCE_BACK * guard.max_speed < 0.5 * one.max_speed



def opening_up(lead):
    """away-1 (lead foot `lead`) beaten by his right side: home-1 past his right hip,
    away-1 running for a spot 20 ft behind him, to his right. His hips after one tick."""
    state, _ = facing_off()
    guard = state.player("away-1")
    h = guard.squared
    right = Point(math.sin(h), -math.cos(h))
    one = replace(state.player("home-1"), position=Point(
        guard.position.x + 2.0 * right.x - 1.0 * math.cos(h),
        guard.position.y + 2.0 * right.y - 1.0 * math.sin(h)))
    spot = Point(guard.position.x + 5.0 * right.x - 20.0 * math.cos(h),
                 guard.position.y + 5.0 * right.y - 20.0 * math.sin(h))
    guard = replace(guard, lead=lead, target=spot)
    state = replace(state, players=tuple(
        {one.id: one, guard.id: guard}.get(p.id, p) for p in state.players))
    assert hip_past(guard, one) and in_stance(state, guard) is None
    return h, update_hips(state, DT).player(guard.id).squared


def test_beaten_over_his_lead_foot_he_opens_up_slower_than_to_his_back_foot():
    """Beaten to his right, he opens his hips to his right: with his right foot up a drop
    step (slower), with his left foot up the quick open (faster) (sim/stance.py
    `hip_turn_rate`)."""
    h, at_lead = opening_up(1.0)
    _, square = opening_up(0.0)
    _, at_back = opening_up(-1.0)
    turned = [wrap_angle(h - hips) for hips in (at_lead, square, at_back)]  # + : to his right
    assert 0.0 < turned[0] < turned[1] < turned[2]
    rate = five_out_vs_man().player("away-1").turn_rate
    assert turned[1] == pytest.approx(HIP_TURN * rate * DT)


def waiting_for_the_kick(three, awareness):
    """home-2 standing on his spot behind the arc, eyes on home-1 with the ball, hips with
    his eyes; his three and awareness as given. His hips after two seconds."""
    state = five_out_vs_man()
    one, p = state.player("home-1"), state.player("home-2")
    eyes = p.position.angle_to(one.position)
    p = replace(p, heading=eyes, hips=eyes, target=p.position, velocity=Point(0.0, 0.0),
                profile=replace(p.profile, three=three, awareness=awareness))
    state = replace(state, ball=BallHeld(one.id),
                    players=tuple(p if o.id == p.id else o for o in state.players))
    for _ in range(round(2.0 / DT)):
        state = replace(update_hips(state, DT), tick=state.tick + 1)
    p = state.player(p.id)
    return abs(wrap_angle(p.position.angle_to(state.basket) - p.squared)), p.heading == eyes


def test_a_shooter_waiting_for_the_ball_sets_his_feet_to_the_rim_by_his_skill():
    """Spot-up feet (feature/spot-up-feet): eyes stay on the ball, hips turn toward the rim,
    the better and more aware shooter all the way, the poor and unaware one hardly."""
    good, eyes_kept = waiting_for_the_kick(0.85, 0.85)
    average, _ = waiting_for_the_kick(0.5, 0.5)
    poor, _ = waiting_for_the_kick(0.15, 0.15)
    assert eyes_kept
    assert good == pytest.approx(0.0, abs=1e-6)
    assert good < average < poor


def test_a_defender_on_his_spot_squares_to_his_eyes():
    """Only the team with the ball sets its feet to the rim (feature/spot-up-feet)."""
    state = five_out_vs_man()
    d = state.player("away-2")
    d = replace(d, hips=d.heading, target=d.position, velocity=Point(0.0, 0.0))
    state = replace(state, players=tuple(d if o.id == d.id else o for o in state.players))
    assert update_hips(state, DT).player(d.id).squared == pytest.approx(d.heading)


def test_a_boxer_turns_his_back_into_his_man():
    state = five_out_vs_man()
    man, boxer = state.player("home-5"), state.player("away-5")
    at = Point(man.position.x - 2.0, man.position.y)  # on his spot, facing his man
    boxer = replace(boxer, position=at, target=at, heading=0.0, hips=0.0)
    state = replace(state, boxing=(BoxingOut("away-5", "home-5", False),),
                    players=tuple(boxer if p.id == boxer.id else p for p in state.players))
    assert wrap_angle(hips_target(state, boxer) - math.pi) == pytest.approx(0.0)  # his back to him
