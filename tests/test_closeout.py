"""The closeout angle, the closer's read (short or flying), the drive's first step, and
the shot fake."""

import math
import random
from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.input import DEFAULT_KEYMAP, FakeShot, action_to_command
from rogue_ball.render.motion import takeoff_tick
from rogue_ball.sim.autopilot import fake_value
from rogue_ball.sim.closeout import lean
from rogue_ball.sim.commands import Drive, ShotFake
from rogue_ball.sim.defense import (
    CLOSING_FROM,
    FLOWN,
    FLY,
    SHORT,
    closeout_spot,
    closing_out,
    goal_side,
    help_side,
    man_targets,
)
from rogue_ball.sim.driving import _off_segment, first_step
from rogue_ball.sim.fake import FAKE_TICKS, bite_odds, fakeable
from rogue_ball.sim.hands import arm
from rogue_ball.sim.onball import beaten_ticks
from rogue_ball.sim.reaction import reaction_ticks
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, Team
from rogue_ball.sim.step import step


def _side(man: Point, rim: Point, at: Point) -> float:
    """+ left of man's line to the rim, - right."""
    return (rim.x - man.x) * (at.y - man.y) - (rim.y - man.y) * (at.x - man.x)


def _wing_catch(closer_at: Point | None = None, closing: float = 0.0, **profile):
    """home-2 holds it on the left wing; his man away-2 is moved to `closer_at`, running at
    him at `closing` of his top speed, with `profile` overrides."""
    state = five_out_vs_man()
    man = state.player("home-2")
    players = []
    for p in state.players:
        if p.id == "away-2" and closer_at is not None:
            gap = closer_at.distance_to(man.position)
            ux, uy = (man.position.x - closer_at.x) / gap, (man.position.y - closer_at.y) / gap
            speed = closing * p.max_speed
            p = replace(p, position=closer_at, velocity=Point(ux * speed, uy * speed),
                        profile=replace(p.profile, **profile))
        players.append(p)
    return replace(state, players=tuple(players), ball=BallHeld("home-2"))


def _in_front(state, feet: float, degrees: float) -> Point:
    """`feet` from home-2 toward the rim, turned `degrees` (counterclockwise) off the line."""
    man = state.player("home-2").position
    a = man.angle_to(state.basket) + math.radians(degrees)
    return Point(man.x + feet * math.cos(a), man.y + feet * math.sin(a))


def test_a_closeout_comes_on_an_angle_away_from_his_help():
    """Closing out on the ball, he takes away the side with no help: his spot is off the
    line to the rim, across it from his nearest teammate."""
    state = five_out_vs_man()
    state = _wing_catch(_in_front(state, 14.0, 0.0), closing=1.0)
    man, closer = state.player("home-2"), state.player("away-2")
    assert closing_out(state, closer, man)
    straight = goal_side(man.position, state.basket, 3.0)
    spot = closeout_spot(state, closer, man, straight)
    assert abs(spot.distance_to(man.position) - straight.distance_to(man.position)) < 1e-9
    helper_side = help_side(state, closer, man)
    assert helper_side != 0.0
    assert math.copysign(1.0, _side(man.position, state.basket, spot)) == -helper_side
    assert man_targets(state, (closer,))[closer.id] != straight  # the scheme uses it


def test_a_defender_on_his_man_is_not_closing_out():
    state = five_out_vs_man()
    state = _wing_catch(_in_front(state, CLOSING_FROM - 1.0, 0.0))
    assert not closing_out(state, state.player("away-2"), state.player("home-2"))


def _squared(state, lead: float = 0.0, turned: float = 0.0):
    """away-2 in stance: hips squared out from the rim at home-2 (sim/hips.py), turned
    `turned` radians more (counterclockwise), his lead foot `lead`."""
    hips = state.basket.angle_to(state.player("home-2").position) + turned
    return replace(state, players=tuple(replace(p, hips=hips, lead=lead) if p.id == "away-2"
                                        else p for p in state.players))


def test_the_drive_goes_by_the_open_shoulder_of_a_man_off_the_line():
    """A defender in front off the driver's line to the rim: the first step goes past him
    on the side toward the line (the shorter run), along the line that just clears his
    body, then downhill. A square one, feet even: straight. (2026-12-31,
    feature/split-and-first-step: the step is the geometry of his body and the rim line,
    not SHOULDER_STEP feet SHOULDER_TURN off the line.)"""
    state = five_out_vs_man()
    left = _squared(_wing_catch(_in_front(state, 8.0, 30.0)))
    driver, man = left.player("home-2"), left.player("away-2")
    step_to = first_step(left, driver)
    assert step_to is not None
    width = man.body.radius + driver.body.radius
    assert _off_segment(man.position, driver.position, step_to) == pytest.approx(width)
    assert step_to.distance_to(left.basket) < man.position.distance_to(left.basket)
    assert _side(driver.position, man.position, step_to) < 0.0  # right of him: toward the line
    square = _squared(_wing_catch(_in_front(state, 8.0, 0.0)))
    assert first_step(square, square.player("home-2")) is None
    driven = step(left, [Drive("home-2")], random.Random(0)).state.player("home-2")
    assert driven.target == step_to and len(driven.route) == 1


@pytest.mark.parametrize("lead", [1.0, -1.0])
def test_square_in_front_the_first_step_attacks_his_lead_foot(lead):
    """Dead on and square, the side his lead foot is up on is the one he drop-steps to turn
    and run with (sim/stance.py `hip_turn_rate`): the first step goes there. His right
    (lead +1) is the driver's left."""
    state = _squared(_wing_catch(_in_front(five_out_vs_man(), 8.0, 0.0)), lead=lead)
    driver = state.player("home-2")
    step_to = first_step(state, driver)
    assert step_to is not None
    assert math.copysign(1.0, _side(driver.position, state.basket, step_to)) == lead


@pytest.mark.parametrize("turned", [0.3, -0.3])
def test_square_in_front_the_first_step_goes_the_side_his_hips_are_turned_from(turned):
    """Dead on, his hips turned off square: going the side his chest is turned away from
    has him sliding partly back over his heels, the slow way in stance, and turning the
    farther round after: the first step goes there."""
    state = _squared(_wing_catch(_in_front(five_out_vs_man(), 8.0, 0.0)), turned=turned)
    driver, man = state.player("home-2"), state.player("away-2")
    step_to = first_step(state, driver)
    assert step_to is not None
    chest = Point(math.cos(man.squared), math.sin(man.squared))
    off = Point(step_to.x - man.position.x, step_to.y - man.position.y)
    assert chest.x * off.x + chest.y * off.y < 0.0  # behind the line his chest faces


def test_a_set_defender_can_bite_on_the_fake_but_less_than_one_unset():
    """Spec change (user, 2026-12-27): a set man is not immune to the fake; he bites less
    than any closeout still flying at him. (2026-12-31, feature/fake-timing: the spec stays;
    SET_BITE is gone, his odds are his read of the shot he would jump with, sim/fake.py.)"""
    state = five_out_vs_man()
    set_man = _wing_catch(_in_front(state, 3.0, 0.0))
    set_man = replace(set_man, players=tuple(
        replace(p, target=p.position) if p.id == "away-2" else p for p in set_man.players))
    assert [d.id for d in fakeable(set_man, set_man.player("home-2"))] == ["away-2"]
    flying = _wing_catch(_in_front(state, 8.0, 0.0), closing=1.0)

    def odds(s):
        return bite_odds(s, s.player("away-2"), s.player("home-2"))
    assert 0.0 < odds(set_man) < odds(flying)


def test_a_near_closeout_bites_and_a_far_man_sitting_back_is_not_sold():
    """A man 12 ft back coming slowly could not get a hand up by the release: he would not
    jump at the shot, so not at the fake; one flying in from 8 ft is."""
    state = five_out_vs_man()
    flying = _wing_catch(_in_front(state, 8.0, 0.0), closing=1.0)
    back = _wing_catch(_in_front(state, 12.0, 0.0), closing=0.3)
    assert "away-2" not in [d.id for d in fakeable(back, back.player("home-2"))]
    assert bite_odds(back, back.player("away-2"), back.player("home-2")) == 0.0
    assert bite_odds(flying, flying.player("away-2"), flying.player("home-2")) > 0.0


def test_a_flying_closeout_bites_more_than_a_slow_one_and_a_gambler_more_than_a_disciplined_one():
    state = five_out_vs_man()
    at = _in_front(state, 8.0, 0.0)
    flying = _wing_catch(at, closing=1.0)
    slow = _wing_catch(at, closing=0.3)
    gambler = _wing_catch(at, closing=1.0, discipline=0.0)

    def odds(s):
        return bite_odds(s, s.player("away-2"), s.player("home-2"))
    assert odds(slow) < odds(flying) < odds(gambler)


def test_a_bite_freezes_him_for_the_fake_and_then_the_beaten_freeze():
    """The holder stands for the fake; the man who bit is frozen through it and a beaten
    freeze more. One fake a hold."""
    state = five_out_vs_man()
    state = _wing_catch(_in_front(state, 8.0, 0.0), closing=1.0, discipline=0.0)
    for seed in range(50):
        result = step(state, [ShotFake("home-2")], random.Random(seed))
        if any(e.kind == "FakeBit" for e in result.events):
            break
    after = result.state
    tick = after.tick
    assert after.player("home-2").held_until == tick + FAKE_TICKS
    closer = after.player("away-2")
    assert closer.held_until == tick + FAKE_TICKS + beaten_ticks(closer)
    assert after.ball.bitten == ("away-2",)  # the screen shows him leave his feet
    assert takeoff_tick(after, closer) > after.ball.faked_at
    assert takeoff_tick(after, after.player("home-2")) is None
    again = step(after, [ShotFake("home-2")], random.Random(0))
    assert [e.kind for e in again.events if e.kind == "CommandRejected"] == ["CommandRejected"]


def test_the_autopilot_prices_a_fake_only_with_a_man_to_sell():
    state = five_out_vs_man()
    flying = _wing_catch(_in_front(state, 8.0, 0.0), closing=1.0)
    holder = flying.player("home-2")
    assert fake_value(flying, holder, 1.0) is not None
    sagging = _wing_catch(_in_front(state, 12.0, 0.0))  # nobody who would jump at the shot
    sagging = replace(sagging, players=tuple(replace(p, target=p.position)
                                             for p in sagging.players))
    assert fake_value(sagging, sagging.player("home-2"), 1.0) is None
    calm = _wing_catch(_in_front(state, 3.0, 0.0))  # set on him: less to sell than flying
    calm = replace(calm, players=tuple(replace(p, target=p.position) for p in calm.players))
    assert fake_value(calm, calm.player("home-2"), 0.0) < fake_value(flying, holder, 0.0)


def test_shift_s_is_the_shot_fake():
    state = _wing_catch()
    assert DEFAULT_KEYMAP["S"] == FakeShot()
    assert action_to_command(state, FakeShot(), Team.HOME) == ShotFake("home-2")


def _read_state(three: float, handle: float, awareness: float = 0.5, discipline: float = 0.5):
    """home-2 with the ball on the wing, his shot (`three`) against his drive (`handle`);
    away-2 14 ft off him on his closeout line, standing, with `awareness`, `discipline`."""
    state = _wing_catch(_in_front(five_out_vs_man(), 14.0, 0.0), closing=0.0,
                        awareness=awareness, discipline=discipline)
    return replace(state, players=tuple(
        replace(p, profile=replace(p.profile, three=three, handle=handle))
        if p.id == "home-2" else p for p in state.players))


def _committed(state, seed: int = 0, ticks: int = 20):
    """Step until away-2 has read his closeout; the state then."""
    rng = random.Random(seed)
    for _ in range(ticks):
        state = step(state, [], rng).state
        if state.player("away-2").closeout is not None:
            return state
    raise AssertionError("away-2 never read his closeout")


def test_a_closer_runs_a_shooter_off_the_line_and_stops_short_of_a_driver():
    """User, 2026-12-31: closers stop short or run the shooter off the line by their read of
    his ability. A shooter who cannot put it on the floor is flown at; a driver who cannot
    shoot is met short, balanced at arm's length, after the closer's reaction."""
    shooter = _committed(_read_state(three=0.9, handle=0.2, awareness=0.9))
    driver = _committed(_read_state(three=0.2, handle=0.9, awareness=0.9))
    assert shooter.player("away-2").closeout == FLY
    assert driver.player("away-2").closeout == SHORT
    closer = driver.player("away-2")
    assert closer.closing == ("home-2", 1)
    assert driver.tick - 1 >= reaction_ticks(closer, 20)


def test_a_poor_judge_misreads_the_shooter_more_than_a_good_one():
    """His judgement (awareness) sets how true he reads the shooter: on a shooter a shade
    better off the catch than off the dribble, the least aware man stops short of him
    (reading a driver) far more often than the most aware."""
    def short_share(awareness: float) -> float:
        state = _read_state(three=0.6, handle=0.5, awareness=awareness)
        man, closer = state.player("home-2"), state.player("away-2")
        at = man.position
        rng = random.Random(1)
        return sum(lean(state, closer, man, at, rng) <= 0.0 for _ in range(2000)) / 2000
    assert short_share(0.9) + 0.15 < short_share(0.1)


def test_a_gambler_flies_more_than_a_disciplined_closer():
    def fly_share(discipline: float) -> float:
        state = _read_state(three=0.5, handle=0.5, discipline=discipline)
        man, closer = state.player("home-2"), state.player("away-2")
        rng = random.Random(2)
        return sum(lean(state, closer, man, man.position, rng) > 0.0 for _ in range(2000)) / 2000
    assert fly_share(0.9) + 0.15 < fly_share(0.1)


def test_stopping_short_he_arrives_balanced_at_arms_length_and_a_flyer_runs_by():
    """Short: chop steps bring him to a stop at arm's length, his fingertips at the ball.
    Fly: he goes by the shooter's shoulder at his run, the bodies clear, and is then by."""
    short = _committed(_read_state(three=0.2, handle=0.9, awareness=0.9))
    rng = random.Random(0)
    for _ in range(40):
        short = step(short, [], rng).state
    closer, man = short.player("away-2"), short.player("home-2")
    assert closer.closeout == SHORT
    assert closer.position.distance_to(man.position) == pytest.approx(
        arm(closer) + man.body.radius, abs=0.5)
    assert math.hypot(closer.velocity.x, closer.velocity.y) < 1.0
    fly = _committed(_read_state(three=0.9, handle=0.2, awareness=0.9))
    fastest_near = 0.0
    for _ in range(40):
        fly = step(fly, [], rng).state
        closer, man = fly.player("away-2"), fly.player("home-2")
        gap = closer.position.distance_to(man.position)
        assert gap >= closer.body.radius + man.body.radius  # he goes by, not through him
        if gap < 4.0:
            fastest_near = max(fastest_near, math.hypot(closer.velocity.x, closer.velocity.y))
    assert fastest_near > 0.7 * closer.max_speed
    assert fly.player("away-2").closeout == FLOWN


def test_a_zone_closes_out_on_a_catch_by_the_same_read():
    """User, 2026-12-31: "yes, zone and low man close out by the same read". A skip to the
    corner against the zone: the one who steps out to the catch (`zone_on_ball`) reads it,
    stop short or fly, as a man defender does; nobody else closes out."""
    from rogue_ball.sim.closeout import closer_for
    from rogue_ball.sim.commands import Pass, SetDefense
    from rogue_ball.sim.state import BallInFlight, Scheme

    rng = random.Random(0)
    state = step(five_out_vs_man(), [SetDefense(Team.AWAY, Scheme.ZONE_2_3)], rng).state
    for _ in range(120):
        state = step(state, [], rng).state
    state = step(state, [Pass("home-1", "home-4")], rng).state
    assert isinstance(state.ball, BallInFlight)
    closer = closer_for(state, "home-4", state.ball.end)
    seen = set()
    for _ in range(20):
        state = step(state, [], rng).state
        seen |= {(d.id, d.closeout) for d in state.team(Team.AWAY) if d.closeout is not None}
    assert {d for d, _ in seen} == {closer}
    assert {m for _, m in seen} & {SHORT, FLY}
