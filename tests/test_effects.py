import math
import random
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.render.effects import (
    AT_RIM_SECONDS,
    BACK_SECONDS,
    CLANK_SECONDS,
    FLASH_SECONDS,
    STAMP_SECONDS,
    STAMP_START,
    AndOne,
    Effects,
    ball_carrier,
    clank,
    clank_flash,
    fade,
    is_and_one,
    make_flash,
    stamp_scale,
    visual_tick,
)
from rogue_ball.render.elevation import free_throw_release
from rogue_ball.sim.events import Crossed
from rogue_ball.sim.fouls import BETWEEN_SECONDS, line, resolve_free_throws
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.shooting import resolve_shot
from rogue_ball.sim.state import (
    BallAtLine,
    BallDead,
    BallFreeThrow,
    BallHeld,
    BallLoose,
    BallShot,
    Score,
    Team,
)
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


FREE_THROW = BallFreeThrow("home-1", line(court.LEFT_RIM), court.LEFT_RIM, 100, 118, 2)


def test_the_shooter_holds_a_free_throw_until_his_release():
    assert ball_carrier(FREE_THROW, 100.0) == "home-1"
    assert ball_carrier(FREE_THROW, free_throw_release(FREE_THROW)) is None
    assert ball_carrier(FREE_THROW) is None


def _next_free_throw(made: bool):
    """The free throw at the rim, then the sim's next state: the ball back at the line."""
    at_rim = replace(five_out_vs_man(), ball=FREE_THROW, tick=117)
    after = replace(at_rim, tick=118, ball=BallAtLine("home-1", 1, 158),
                    score=Score(1, 0) if made else Score())
    fx = Effects()
    fx.observe(at_rim, at_rim, 0.0)
    fx.observe(at_rim, after, 0.5)
    return fx, after


def test_a_free_throw_with_another_to_come_drops_through_the_net_and_comes_back():
    fx, after = _next_free_throw(made=True)
    back = fx.coming_back(after)
    assert back is not None and back.shooter == "home-1" and isinstance(back.ball, BallDead)
    seen = replace(after, ball=back.ball)
    assert make_flash(seen, court.LEFT_RIM, 119.0) > 0.5
    assert fx.basket.rim == court.LEFT_RIM and fx.basket.points == 1  # the "+1" pops over it
    assert fx.holder(after.ball, after) is None  # not in his hands while it comes back
    fx.now = 118 + (AT_RIM_SECONDS + BACK_SECONDS) * TICK_HZ
    assert fx.coming_back(after) is None and fx.holder(after.ball, after) == "home-1"


def test_a_missed_free_throw_with_another_to_come_clanks_off_the_rim():
    fx, after = _next_free_throw(made=False)
    back = fx.coming_back(after)
    assert isinstance(back.ball, BallLoose) and back.ball.start == court.LEFT_RIM
    seen = replace(after, ball=back.ball)
    assert clank_flash(seen, court.LEFT_RIM, 119.0) > 0.5
    assert back.ball.end.distance_to(FREE_THROW.start) < FREE_THROW.start.distance_to(court.LEFT_RIM)
    assert fx.basket is None


def test_the_ball_is_back_before_the_next_free_throw():
    assert AT_RIM_SECONDS + BACK_SECONDS < BETWEEN_SECONDS


def _arriving_shot(made, fouled_by):
    """home-1's two-pointer reaching the rim now, `made`, fouled by `fouled_by` (or clean)."""
    s = five_out_vs_man()
    shot = BallShot("home-1", s.player("home-1").position, s.basket, s.tick, s.tick, made, 2,
                    fouled_by)
    return replace(s, ball=shot)


def _heard(state, events):
    fx = Effects()
    fx.observe(state, state, 0.0)
    fx.hear(events, state)
    return fx


def test_a_basket_made_through_a_foul_is_an_and_one_for_the_scorer_at_his_rim():
    arriving = _arriving_shot(True, "away-1")
    after, events = resolve_shot(arriving, random.Random(0), TICK_HZ)
    fx = _heard(arriving, [])
    fx.hear(events, after)
    assert fx.and_one == AndOne(Team.HOME, "home-1", arriving.basket, after.tick - 1)
    fx.observe(arriving, after, 1.0)
    assert fx.basket.rim == arriving.basket and fx.basket.points == 2  # its "+2" pops too


@pytest.mark.parametrize("made, fouled_by", [(True, None), (False, "away-1")])
def test_a_clean_make_and_a_fouled_miss_are_not_and_ones(made, fouled_by):
    after, events = resolve_shot(_arriving_shot(made, fouled_by), random.Random(0), TICK_HZ)
    assert not any(is_and_one(e, after) for e in events)
    assert _heard(after, events).and_one is None


class _Makes(random.Random):
    """Every roll 0.0: whatever is rolled goes in."""

    def random(self):
        return 0.0


def test_a_made_free_throw_is_not_an_and_one():
    s = five_out_vs_man()
    ft = BallFreeThrow("home-1", line(s.basket), s.basket, s.tick, s.tick, 1)
    after, events = resolve_free_throws(replace(s, ball=ft), _Makes(0), TICK_HZ)
    assert after.score.home == s.score.home + 1
    assert _heard(after, events).and_one is None


def test_the_and_one_stamp_slams_down_bounces_once_and_rests():
    assert stamp_scale(0.0) == STAMP_START
    assert stamp_scale(STAMP_SECONDS / 2) > stamp_scale(STAMP_SECONDS * 0.9) > 1.0
    assert stamp_scale(STAMP_SECONDS) == pytest.approx(1.0)
    assert stamp_scale(STAMP_SECONDS + 0.1) > 1.0  # the kick back up
    assert stamp_scale(1.0) == 1.0


def _dribbling(**handler):
    state = five_out_vs_man()
    state = replace(state, ball=BallHeld("home-1", dribbled=True))
    return replace(state, players=tuple(replace(p, **handler) if p.id == "home-1" else p
                                        for p in state.players))


def test_the_dribble_starts_on_the_far_side_from_the_guard():
    state = _dribbling()
    holder, guard = state.player("home-1"), state.player("away-1")
    right = holder.heading - math.pi / 2
    at = Point(holder.position.x + 3.0 * math.cos(right), holder.position.y + 3.0 * math.sin(right))
    state = replace(state, players=tuple(replace(p, position=at) if p is guard else p
                                         for p in state.players))
    fx = Effects()
    fx.observe(state, state, 0.0)
    assert fx.hand == -1.0 and fx.ball_side() == -1.0  # guard on his right: the left hand


def test_a_move_crosses_the_dribble_over_once():
    a = _dribbling()
    fx = Effects()
    fx.observe(a, a, 0.0)
    hand = fx.hand
    b = replace(_dribbling(moved_at=a.tick + 1), tick=a.tick + 1)
    fx.hear([], b)
    assert fx.hand == -hand and fx.cross is not None
    assert fx.ball_side() == hand  # it has not left the old hand yet
    c = replace(a, tick=a.tick + 2)  # the move's duel clears moved_at
    fx.hear([Crossed(c.tick, "home-1", "away-1")], c)
    assert fx.hand == -hand  # one crossover for the move


def test_a_move_seen_only_as_its_duel_still_crosses_over():
    a = _dribbling()
    fx = Effects()
    fx.observe(a, a, 0.0)
    hand = fx.hand
    b = replace(a, tick=a.tick + 1)
    fx.hear([Crossed(b.tick, "home-1", "away-1")], b)
    assert fx.hand == -hand
