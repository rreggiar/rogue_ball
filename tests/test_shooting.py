import math
import random
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.commands import Shoot
from rogue_ball.sim.events import (
    CommandRejected,
    Inbounded,
    PossessionStarted,
    Rebound,
    ShotMade,
    ShotMissed,
    ShotTaken,
)
from rogue_ball.sim.inbound import autopilot_throw
from rogue_ball.sim.setup import ARCHETYPES, five_out_vs_man
from rogue_ball.sim.shooting import contest_distance, shot_odds, zone_of
from rogue_ball.sim.state import BallHeld, BallOut, Team
from rogue_ball.sim.step import TICK_HZ, step


def move(state, pid, pos=None, heading=None):
    players = tuple(
        replace(p, position=pos or p.position, target=pos or p.target,
                heading=p.heading if heading is None else heading)
        if p.id == pid else p for p in state.players)
    return replace(state, players=players)


def test_zones():
    s = five_out_vs_man()
    assert zone_of(s, "home-1")[0] == "three"
    assert zone_of(s, "home-4")[0] == "corner3"
    rim = s.basket
    assert zone_of(move(s, "home-1", Point(rim.x + 2, rim.y)), "home-1")[0] == "rim"
    assert zone_of(move(s, "home-1", Point(rim.x + 10, rim.y)), "home-1")[0] == "short"
    assert zone_of(move(s, "home-1", Point(rim.x + 18, rim.y)), "home-1")[0] == "mid"


def test_probability_in_unit_interval():
    s = five_out_vs_man()
    for p in s.team(Team.HOME):
        assert 0 < shot_odds(s, p.id).probability < 1


def test_tighter_contest_lowers_odds():
    s = five_out_vs_man()
    holder = s.player("home-1").position
    tight = move(s, "away-1", Point(holder.x - 1.0, holder.y))
    wide = move(s, "away-1", Point(holder.x - 8.0, holder.y))
    assert shot_odds(tight, "home-1").probability < shot_odds(s, "home-1").probability
    assert shot_odds(s, "home-1").probability < shot_odds(wide, "home-1").probability


def test_facing_away_lowers_odds():
    s = five_out_vs_man()
    to_rim = s.player("home-1").position.angle_to(s.basket)
    square = move(s, "home-1", heading=to_rim)
    turned = move(s, "home-1", heading=to_rim + math.pi)
    assert shot_odds(turned, "home-1").probability < shot_odds(square, "home-1").probability


def run_shot(seed, shooter="home-1", state=None):
    state, rng = state or five_out_vs_man(), random.Random(seed)
    events = []
    result = step(state, [Shoot(shooter)], rng)
    events.extend(result.events)
    state = result.state
    for _ in range(20 * TICK_HZ):  # the shot, then a loose or dead ball and the throw-in
        if isinstance(state.ball, BallHeld):
            break
        throw = autopilot_throw(state, TICK_HZ) if isinstance(state.ball, BallOut) else None
        result = step(state, [throw] if throw else [], rng)
        events.extend(result.events)
        state = result.state
    return state, events


def test_made_three_scores_three_and_hands_over():
    for seed in range(50):
        state, events = run_shot(seed)
        taken = events[0]
        assert isinstance(taken, ShotTaken)
        if taken.made:
            made = next(e for e in events if isinstance(e, ShotMade))
            assert made.points == 3 and state.score.home == 3
            assert any(isinstance(e, PossessionStarted) for e in events)
            inbound = next(e for e in events if isinstance(e, Inbounded))
            assert inbound.inbounder != "away-1" and inbound.receiver == "away-1"
            assert state.offense is Team.AWAY and state.ball == BallHeld("away-1")  # thrown in
            return
    pytest.fail("no make in 50 seeds")


def test_same_seed_same_outcome():
    assert run_shot(7)[1] == run_shot(7)[1]


def test_shot_without_ball_rejected():
    (event,) = step(five_out_vs_man(), [Shoot("home-2")], random.Random(0)).events
    assert isinstance(event, CommandRejected)


def test_misses_go_to_both_kinds_of_rebound():
    # a big near the rim gives the offense a chance at the board (from five-out it has none)
    inside = move(five_out_vs_man(), "home-5", Point(court.LEFT_RIM.x + 5.0, 21.0))
    seen = set()
    for seed in range(200):
        state, events = run_shot(seed, state=inside)
        if events[0].made:
            continue
        kinds = [type(e) for e in events[1:]]
        board = next(e for e in events if isinstance(e, Rebound))
        assert kinds[:2] == [ShotMissed, Rebound]
        if board.offensive:
            assert state.offense is Team.HOME and state.possession == 1
            assert state.ball == BallHeld(board.player)
            assert board.player.startswith("home-")
        else:
            assert board.player.startswith("away-")
            assert state.offense is Team.AWAY and state.possession == 2
            assert kinds[-1] is PossessionStarted
        seen.add(board.offensive)
        if seen == {True, False}:
            return
    pytest.fail(f"only saw offensive={seen}")


def _pair(defender_at: Point, slot: int = 1):
    state = five_out_vs_man()
    shooter = replace(state.player("home-1"), position=Point(25.0, 25.0))
    defender = replace(state.player("away-1"), position=defender_at,
                       body=ARCHETYPES[slot].body)
    return shooter, defender, state.basket


def test_a_longer_defender_contests_from_farther_away():
    in_front = Point(21.0, 25.0)  # 4 ft, between shooter and rim
    short = contest_distance(*_pair(in_front, slot=1))
    long = contest_distance(*_pair(in_front, slot=5))
    assert short == pytest.approx(4.0)  # even reach: real distance
    assert long == pytest.approx(4.0 - (ARCHETYPES[5].body.reach - ARCHETYPES[1].body.reach))


def test_a_trailing_defender_contests_less_than_one_in_front():
    front = contest_distance(*_pair(Point(21.0, 25.0)))
    side = contest_distance(*_pair(Point(25.0, 29.0)))
    behind = contest_distance(*_pair(Point(29.0, 25.0)))
    assert front < side < behind
    assert behind == pytest.approx(2 * front)


def rate(state, pid, **ratings):
    return replace(state, players=tuple(
        replace(p, profile=replace(p.profile, **ratings)) if p.id == pid else p
        for p in state.players))


def test_the_zones_skill_moves_the_odds_and_only_that_skill():
    s = five_out_vs_man()  # home-1 is at the top: a three
    base = shot_odds(s, "home-1").probability
    assert shot_odds(rate(s, "home-1", three=0.9), "home-1").probability > base
    assert shot_odds(rate(s, "home-1", three=0.1), "home-1").probability < base
    assert shot_odds(rate(s, "home-1", finishing=0.9, mid=0.9), "home-1").probability == base
    at_rim = move(s, "home-1", Point(s.basket.x + 2, s.basket.y))
    rim = shot_odds(at_rim, "home-1").probability
    assert shot_odds(rate(at_rim, "home-1", finishing=0.9), "home-1").probability > rim


@pytest.mark.parametrize("feet, better", [(5.0, "finisher"), (13.0, "shooter")])
def test_a_short_shot_leans_on_finishing_close_and_on_mid_range_farther_out(feet, better):
    s = five_out_vs_man()
    at = move(s, "home-1", Point(s.basket.x + feet, s.basket.y))
    finisher = shot_odds(rate(at, "home-1", finishing=0.9, mid=0.1), "home-1").probability
    shooter = shot_odds(rate(at, "home-1", finishing=0.1, mid=0.9), "home-1").probability
    assert (finisher > shooter) == (better == "finisher")
    assert shot_odds(rate(at, "home-1", three=0.9), "home-1").probability == \
        shot_odds(at, "home-1").probability  # average elsewhere: the zone's rate untouched


def test_a_wide_open_shot_at_the_rim_almost_always_goes_in():
    s = five_out_vs_man()
    rim = s.basket
    s = move(s, "home-1", Point(rim.x + 2.0, rim.y), heading=0.0)
    s = move(s, "home-1", heading=s.player("home-1").position.angle_to(rim))
    for i in range(1, 6):  # every defender back at half court
        s = move(s, f"away-{i}", Point(court.HALF_LENGTH, 5.0 + 8 * i))
    assert shot_odds(s, "home-1").probability >= 0.85
    assert shot_odds(rate(s, "home-1", finishing=0.0), "home-1").probability >= 0.7
    assert shot_odds(rate(s, "home-1", finishing=1.0), "home-1").probability >= 0.93


def test_composure_shrinks_what_a_contest_costs():
    s = five_out_vs_man()
    holder = s.player("home-1").position
    tight = move(s, "away-1", Point(holder.x - 1.0, holder.y))
    wide = move(s, "away-1", Point(holder.x - 8.0, holder.y))
    cool, shaky = rate(tight, "home-1", composure=0.9), rate(tight, "home-1", composure=0.1)
    assert (shot_odds(shaky, "home-1").probability < shot_odds(tight, "home-1").probability
            < shot_odds(cool, "home-1").probability)
    assert (shot_odds(rate(wide, "home-1", composure=0.1), "home-1").probability
            == shot_odds(wide, "home-1").probability)  # open: nothing to be composed about
