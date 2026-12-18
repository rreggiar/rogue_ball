from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.render.effects import (
    CLANK_SECONDS,
    FLASH_SECONDS,
    Effects,
    clank,
    clank_flash,
    fade,
    make_flash,
    visual_tick,
)
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallDead, BallHeld, BallLoose, Score, Team
from rogue_ball.sim.step import TICK_HZ

MISS = BallLoose(court.LEFT_RIM, Point(15.0, 20.0), 100, 120)
MAKE = BallDead(court.LEFT_RIM, court.LEFT_RIM, 100, 116, "away-4", "away-1", Point(-2.0, 34.0))


def test_visual_time_runs_from_the_previous_tick_toward_the_current_one():
    a = five_out_vs_man()
    b = replace(a, tick=a.tick + 1)
    assert visual_tick(a, b, 0.0) == a.tick
    assert visual_tick(a, b, 0.5) == pytest.approx(a.tick + 0.5)
    assert visual_tick(a, a, 0.7) == a.tick  # paused: time stands still


def test_fade_runs_from_one_to_nothing_over_its_span():
    assert fade(0.0, 1.0) == 1.0
    assert fade(0.25, 1.0) == pytest.approx(0.75)
    assert fade(1.0, 1.0) == 0.0
    assert fade(-0.1, 1.0) == 0.0


def test_a_miss_shakes_only_its_own_rim_and_settles():
    state = replace(five_out_vs_man(), ball=MISS, tick=101)
    assert clank(state, court.LEFT_RIM, 101.0) != 0.0
    assert clank_flash(state, court.LEFT_RIM, 101.0) > 0.5
    assert clank(state, court.RIGHT_RIM, 101.0) == 0.0
    settled = 100 + CLANK_SECONDS * TICK_HZ + 1
    assert clank(state, court.LEFT_RIM, settled) == 0.0


def test_a_make_flashes_its_rim_briefly():
    state = replace(five_out_vs_man(), ball=MAKE, tick=101)
    assert make_flash(state, court.LEFT_RIM, 101.0) > 0.5
    assert make_flash(state, court.RIGHT_RIM, 101.0) == 0.0
    assert make_flash(state, court.LEFT_RIM, 100 + FLASH_SECONDS * TICK_HZ) == 0.0
    assert clank(state, court.LEFT_RIM, 101.0) == 0.0


def test_strides_advance_only_while_a_player_moves():
    fx = Effects()
    a = five_out_vs_man()
    fx.observe(a, a, 0.0)
    fx.observe(a, a, 0.5)
    assert fx.strides["home-1"] == 0.0
    mover = replace(a.player("home-1"), position=Point(a.player("home-1").position.x + 1.0,
                                                       a.player("home-1").position.y))
    b = replace(a, tick=a.tick + 1, players=tuple(mover if p.id == "home-1" else p
                                                  for p in a.players))
    fx.observe(a, b, 0.5)
    assert fx.strides["home-1"] > 0.0
    assert fx.strides["home-2"] == 0.0


def test_a_basket_is_remembered_with_its_points_and_rim():
    fx = Effects()
    a = five_out_vs_man()
    fx.observe(a, a, 0.0)
    assert fx.basket is None
    b = replace(a, tick=a.tick + 1, ball=MAKE, score=Score(home=3))
    fx.observe(a, b, 0.0)
    assert fx.basket.team is Team.HOME and fx.basket.points == 3
    assert fx.basket.rim == court.LEFT_RIM


def test_the_clock_flashes_when_it_starts_but_not_on_the_first_frame():
    fx = Effects()
    a = replace(five_out_vs_man(), shot_clock_ends=480)
    fx.observe(a, a, 0.0)
    assert fx.clock_started is None
    b = replace(a, tick=a.tick + 1, shot_clock_ends=a.tick + 481)
    fx.observe(a, b, 0.0)
    assert fx.since(fx.clock_started) == 0.0
    c = replace(b, tick=b.tick + 1)
    fx.observe(b, c, 0.0)
    assert fx.since(fx.clock_started) == pytest.approx(1 / TICK_HZ)


def test_a_defender_on_the_ball_is_seen_in_his_stance_and_the_dribble_keeps_time():
    fx = Effects()
    a = five_out_vs_man()
    fx.observe(a, a, 0.0)
    assert fx.crouches["away-1"] == pytest.approx(1.0)  # first sight: straight into it
    assert fx.crouches["home-2"] == 0.0
    b = replace(a, tick=a.tick + 10)
    fx.observe(a, b, 0.5)  # the gather is over: the dribble starts
    first = fx.dribble
    fx.observe(a, b, 1.0)
    assert fx.dribble > first > 0.0


def test_the_lean_eases_toward_a_sudden_start():
    fx = Effects()
    a = five_out_vs_man()
    fx.observe(a, a, 0.0)
    runner = replace(a.player("home-2"), velocity=Point(14.0, 0.0))
    b = replace(a, tick=a.tick + 1, players=tuple(runner if p.id == "home-2" else p
                                                  for p in a.players))
    fx.observe(a, b, 0.2)
    assert 0.0 < fx.leans["home-2"].x
    assert fx.leans["home-2"].y == 0.0


def test_a_rebounder_caught_in_the_air_finishes_his_jump():
    fx = Effects()
    spot = Point(8.0, 25.0)
    a = replace(five_out_vs_man(), tick=100, ball=BallLoose(court.LEFT_RIM, spot, 95, 104))
    near = min(a.players, key=lambda p: p.position.distance_to(spot))
    a = replace(a, players=tuple(replace(p, position=spot) if p is near else p
                                 for p in a.players))
    fx.observe(a, a, 1.0)
    takeoff = fx.takeoffs[near.id]
    held = replace(a, tick=101, ball=BallHeld(near.id))  # caught before it landed
    fx.observe(a, held, 1.0)
    assert fx.takeoffs[near.id] == takeoff  # still up: the arc plays out
    landed = replace(held, tick=120)
    fx.observe(held, landed, 1.0)
    assert near.id not in fx.takeoffs
