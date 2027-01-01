import math
import random
from dataclasses import replace
from itertools import pairwise

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.commands import Shoot
from rogue_ball.sim.events import (
    BoxedOut,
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
from rogue_ball.sim.shooting import (
    MOVE_COST,
    contest_distance,
    lift_over_rim,
    shot_odds,
    vertical,
    zone_at,
    zone_of,
)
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



def test_a_layup_off_a_run_past_the_rim_goes_up_square():
    """The last stride turns him to the rim (STEP_TIME at his turn rate): 60 degrees off at 3
    ft is a layup from the side, priced as a square one; his back to the rim still costs."""
    s = five_out_vs_man()
    rim = s.basket
    at = Point(rim.x + 2.0, rim.y + 2.0)
    to_rim = at.angle_to(rim)
    square = shot_odds(move(s, "home-1", at, heading=to_rim), "home-1").probability
    side = shot_odds(move(s, "home-1", at, heading=to_rim + math.radians(60)), "home-1")
    back = shot_odds(move(s, "home-1", at, heading=to_rim + math.pi), "home-1")
    assert side.probability == pytest.approx(square)
    assert back.probability < 0.9 * square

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
            assert state.offense is Team.AWAY and state.ball.holder == "away-1"  # thrown in
            return
    pytest.fail("no make in 50 seeds")


def test_same_seed_same_outcome():
    assert run_shot(7)[1] == run_shot(7)[1]


def test_shot_without_ball_rejected():
    (event,) = step(five_out_vs_man(), [Shoot("home-2")], random.Random(0)).events
    assert isinstance(event, CommandRejected)


def test_misses_go_to_both_kinds_of_rebound():
    """(2026-12-31, feature/geometric-boards: a miss out of bounds, a team rebound, is
    skipped. It happened on the base too (seeds 8, 19, 35, over the backboard), but both
    kinds were seen first; without the box-out roll the seeds draw other caroms.)
    (2026-12-31, feature/contact-fouls: a man crashing into the rebounder as he secures
    it can foul him (sim/contact_fouls.py), so the defensive board's PossessionStarted comes
    right after it, not necessarily last; a closeout run into the shooter can foul the
    three, and a fouled miss goes to the line.)"""
    # a big near the rim gives the offense a chance at the board (from five-out it has none)
    inside = move(five_out_vs_man(), "home-5", Point(court.LEFT_RIM.x + 5.0, 21.0))
    seen = set()
    for seed in range(200):
        state, events = run_shot(seed, state=inside)
        if events[0].made or events[0].fouled:  # a fouled miss goes to the line
            continue
        if not any(isinstance(e, Rebound) for e in events):
            continue  # off a body and out: a team rebound
        kinds = [type(e) for e in events[1:] if not isinstance(e, BoxedOut)]  # box-outs interleave
        board = next(e for e in events if isinstance(e, Rebound))
        assert kinds[:2] == [ShotMissed, Rebound]
        if board.offensive:
            assert state.offense is Team.HOME and state.possession == 1
            assert state.ball == BallHeld(board.player)
            assert board.player.startswith("home-")
        else:
            assert board.player.startswith("away-")
            assert state.offense is Team.AWAY and state.possession == 2
            assert kinds[2] is PossessionStarted
        seen.add(board.offensive)
        if seen == {True, False}:
            return
    pytest.fail(f"only saw offensive={seen}")


def _pair(defender_at: Point, slot: int = 1):
    state = five_out_vs_man()
    shooter = replace(state.player("home-1"), position=Point(25.0, 25.0))
    defender = replace(state.player("away-1"), position=defender_at, target=defender_at,
                       body=ARCHETYPES[slot].body)
    return shooter, defender, state.basket


def test_a_longer_defender_contests_from_farther_away():
    """(2026-12-31, feature/arms-envelope: was real distance less the reach difference; the
    contest is now how near his hand gets to the ball at the release, sim/hands.py.) A big's
    longer arm and higher shoulder get nearer the ball from the same spot; the same man
    gets nowhere near a release he cannot reach, and a taller shooter's release is farther
    from the same hand."""
    in_front = Point(21.0, 25.0)  # 4 ft, between shooter and rim
    short = contest_distance(*_pair(in_front, slot=1))
    long = contest_distance(*_pair(in_front, slot=5))
    assert 0.0 < long < short < 4.0
    shooter, defender, rim = _pair(in_front, slot=1)
    tall = replace(shooter, body=ARCHETYPES[5].body)
    assert contest_distance(tall, defender, rim) > short
    on_top = contest_distance(*_pair(Point(24.5, 25.0), slot=1))
    assert on_top == 0.0  # his hand is on the ball


def test_a_trailing_defender_contests_less_than_one_in_front():
    """(2026-12-31, feature/arms-envelope: was behind == 2 x front in contest feet; the
    stretch now moves where he stands, and the contest is his hand's distance from there.)"""
    front = contest_distance(*_pair(Point(21.0, 25.0)))
    side = contest_distance(*_pair(Point(25.0, 29.0)))
    behind = contest_distance(*_pair(Point(29.0, 25.0)))
    assert front < side < behind
    assert behind == pytest.approx(contest_distance(*_pair(Point(17.0, 25.0))))  # as if twice as far


STILL = Point(0.0, 0.0)


def _at_rim(defender_at: Point, feet: float = 2.0, velocity: Point = STILL):
    """(shooter, defender, rim): the shooter `feet` in front of the rim, an even-reach
    defender standing at `defender_at` (his own target) moving at `velocity`."""
    state = _alone_at(feet)
    shooter = state.player("home-1")
    defender = replace(state.player("away-1"), position=defender_at, target=defender_at,
                       body=shooter.body, velocity=velocity)
    return shooter, defender, state.basket


def test_at_the_rim_a_man_beside_the_finisher_contests_as_one_in_front():
    """A finish goes up toward the rim and past a man at his side (help arriving from the
    weak side is the shot blocker); only a man behind his line to the rim trails it.
    (2026-12-31, feature/arms-envelope: from 3.5 ft, not 2: inside his arm a man's hand is
    on the ball from anywhere, sim/hands.py; behind is now as if twice as far in front.)"""
    rim = court.LEFT_RIM
    me = Point(rim.x + 2.0, rim.y)
    front = contest_distance(*_at_rim(Point(me.x - 3.5, me.y)))
    side = contest_distance(*_at_rim(Point(me.x, me.y + 3.5)))
    behind = contest_distance(*_at_rim(Point(me.x + 3.5, me.y)))
    assert side == pytest.approx(front) and front > 0.0
    assert behind == pytest.approx(contest_distance(*_at_rim(Point(me.x, me.y + 7.0))))


def test_help_arriving_at_speed_contests_a_finish_fully_but_a_closeout_less():
    """Closing momentum unsets a closeout on a jumper; at the rim the man arriving at
    speed is the help that meets the finisher."""
    rim = court.LEFT_RIM
    for feet, finish in ((2.0, True), (20.0, False)):
        me = Point(rim.x + feet, rim.y)
        beside = Point(me.x, me.y + 3.0)
        still = contest_distance(*_at_rim(beside, feet))
        flying = contest_distance(*_at_rim(beside, feet, velocity=Point(0.0, -16.0)))
        assert (flying == pytest.approx(still)) if finish else (flying > still)


def test_a_man_chasing_the_finisher_keeps_up_through_his_last_step():
    """The defense moves on through the shooter's stride: a trailer running with him is
    still on him at the release (stopped at body contact), one standing is left behind."""
    s = _alone_at(5.0)
    me = s.player("home-1").position
    behind = Point(me.x + 2.5, me.y)
    standing = move(s, "away-1", behind)
    chasing = replace(standing, players=tuple(
        replace(p, velocity=Point(-16.0, 0.0)) if p.id == "away-1" else p
        for p in standing.players))
    left, kept = shot_odds(standing, "home-1"), shot_odds(chasing, "home-1")
    assert kept.contest < left.contest and kept.probability < left.probability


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


def running(state, pid, share):
    """`pid` moving toward the rim at `share` of his top speed."""
    p = state.player(pid)
    a = p.position.angle_to(state.basket)
    v = Point(share * p.max_speed * math.cos(a), share * p.max_speed * math.sin(a))
    return replace(state, players=tuple(replace(q, velocity=v) if q.id == pid else q
                                        for q in state.players))


def test_a_jumper_on_the_move_loses_odds_by_pace_and_the_moving_rating():
    s = five_out_vs_man()  # home-1 is at the top: a three
    still = shot_odds(s, "home-1").probability
    full = shot_odds(running(s, "home-1", 1.0), "home-1").probability
    assert full == pytest.approx(still * (1 - MOVE_COST))
    half = shot_odds(running(s, "home-1", 0.5), "home-1").probability
    assert full < half < still
    good = shot_odds(running(rate(s, "home-1", moving=0.9), "home-1", 1.0), "home-1").probability
    bad = shot_odds(running(rate(s, "home-1", moving=0.1), "home-1", 1.0), "home-1").probability
    assert bad < full < good < still
    assert shot_odds(rate(s, "home-1", moving=0.9), "home-1").probability == still


def test_a_shot_at_the_rim_is_made_on_the_move():
    s = five_out_vs_man()
    at_rim = move(s, "home-1", Point(s.basket.x + 2, s.basket.y))
    assert shot_odds(running(at_rim, "home-1", 1.0), "home-1").probability \
        == shot_odds(at_rim, "home-1").probability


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


def _alone_at(feet, shooter="home-1", body=None):
    """The shooter `feet` out in front of the rim, squared up, every defender at half court."""
    s = five_out_vs_man()
    rim = s.basket
    s = move(s, shooter, Point(rim.x + feet, rim.y))
    s = move(s, shooter, heading=s.player(shooter).position.angle_to(rim))
    for i in range(1, 6):
        s = move(s, f"away-{i}", Point(court.HALF_LENGTH, 5.0 + 8 * i))
    if body is not None:
        s = replace(s, players=tuple(replace(p, body=body) if p.id == shooter else p
                                     for p in s.players))
    return s


def test_open_odds_fall_smoothly_from_the_rim_to_mid_range():
    """No cliff at a zone's edge: each half foot changes the odds a little, never up."""
    feet = [1.0 + 0.5 * k for k in range(30)]  # 1 ... 15.5 ft
    odds = [shot_odds(_alone_at(f, "home-3"), "home-3").probability for f in feet]
    steps = [b - a for a, b in pairwise(odds)]
    assert all(step <= 1e-9 for step in steps)
    assert max(-step for step in steps) < 0.08  # the old rim edge dropped 0.38 at once


def test_a_big_dunks_an_open_look_almost_every_time():
    odds = shot_odds(_alone_at(2.0, "home-5"), "home-5")
    assert odds.dunk and 0.97 <= odds.probability <= 0.99


def test_lift_decides_how_sure_the_dunk_is():
    """Height and burst: a short, slow player gets less from a dunk than a tall one."""
    s = _alone_at(2.0, "home-5")
    big = shot_odds(s, "home-5").probability
    small = replace(s.player("home-5"), body=replace(s.player("home-5").body, height_in=72.0),
                    acceleration=16.0, max_speed=14.0)
    s_small = replace(s, players=tuple(small if p.id == "home-5" else p for p in s.players))
    assert shot_odds(s_small, "home-5").probability < big


def _athletic(state, shooter, share):
    """`shooter` with his top speed and acceleration raised by `share`."""
    p = state.player(shooter)
    p = replace(p, max_speed=p.max_speed * (1 + share), acceleration=p.acceleration * (1 + share))
    return replace(state, players=tuple(p if q.id == shooter else q for q in state.players))


def test_athleticism_not_size_makes_the_leaper():
    """The big's low burst is his size's usual, so he jumps only a little less than the
    guard; burst beyond his size's usual is what adds inches."""
    s = five_out_vs_man()
    guard, big = vertical(s.player("home-1")), vertical(s.player("home-5"))
    assert 0.0 < guard - big < 4.0
    assert vertical(_athletic(s, "home-5", 0.15).player("home-5")) > guard


def test_a_guard_rarely_dunks_in_the_half_court_but_an_athletic_one_can_on_the_break():
    s = _alone_at(2.0, "home-1")
    assert not shot_odds(s, "home-1").dunk  # an average guard lays it in
    flying = _athletic(s, "home-1", 0.1)  # about two SD of athleticism
    assert not shot_odds(flying, "home-1").dunk  # even he gathers into a layup in the half court
    assert shot_odds(replace(flying, transition=True), "home-1").dunk  # with a run-up he flies


def test_no_dunk_away_from_the_rim():
    """Alone 6 ft out a big steps in and dunks (the last step); 9 ft out his release is
    still past DUNK_WITHIN."""
    assert shot_odds(_alone_at(6.0, "home-5"), "home-5").dunk
    assert not shot_odds(_alone_at(9.0, "home-5"), "home-5").dunk


def test_shooting_confidence_shrinks_what_a_contest_costs():
    s = five_out_vs_man()
    holder = s.player("home-1").position
    tight = move(s, "away-1", Point(holder.x - 1.0, holder.y))
    wide = move(s, "away-1", Point(holder.x - 8.0, holder.y))
    cool, shaky = rate(tight, "home-1", confidence=0.9), rate(tight, "home-1", confidence=0.1)
    assert (shot_odds(shaky, "home-1").probability < shot_odds(tight, "home-1").probability
            < shot_odds(cool, "home-1").probability)
    assert (shot_odds(rate(wide, "home-1", confidence=0.1), "home-1").probability
            == shot_odds(wide, "home-1").probability)  # open: nothing to be confident against
    assert (shot_odds(rate(tight, "home-1", composure=0.1), "home-1").probability
            == shot_odds(tight, "home-1").probability)  # composure is the ball, not the shot


def test_a_finisher_scores_through_a_contest_at_the_rim():
    """At the rim poise is finishing, not shooting confidence."""
    s = _alone_at(3.0, "home-5")
    me = s.player("home-5").position
    tight = move(s, "away-5", Point(me.x - 1.0, me.y))
    odds = lambda st: shot_odds(st, "home-5").probability
    assert (odds(rate(tight, "home-5", finishing=0.1)) < odds(tight)
            < odds(rate(tight, "home-5", finishing=0.9)))
    assert odds(rate(tight, "home-5", confidence=0.9)) == odds(tight)


class _Lowest(random.Random):
    """Every roll comes up 0: the shot goes in unless blocked, and any block happens."""

    def random(self):
        return 0.0


def _contested_at(feet, defenders, shooter="home-1"):
    """`_alone_at(feet)`, with defenders placed {id: (slot body, point)}, standing still."""
    s = _alone_at(feet, shooter)
    for pid, (slot, at) in defenders.items():
        s = move(s, pid, at)
        s = replace(s, players=tuple(replace(p, body=ARCHETYPES[slot].body) if p.id == pid
                                     else p for p in s.players))
    return s


def test_a_defender_in_reach_can_block_a_two_and_the_ball_comes_loose_off_the_shooter():
    from rogue_ball.sim.events import ShotBlocked
    from rogue_ball.sim.state import BallLoose

    s = _contested_at(6.0, {"away-5": (5, Point(court.LEFT_RIM.x + 4.0, court.LEFT_RIM.y))})
    assert s.basket == court.LEFT_RIM
    shooter = s.player("home-1").position
    result = step(s, [Shoot("home-1")], _Lowest())
    (taken,) = [e for e in result.events if isinstance(e, ShotTaken)]
    (blocked,) = [e for e in result.events if isinstance(e, ShotBlocked)]
    assert blocked.blocker == "away-5" and not taken.made
    ball = result.state.ball
    assert isinstance(ball, BallLoose)
    assert ball.start.distance_to(shooter) < 1.0 and ball.end.distance_to(shooter) < 15.0


def test_block_odds_rise_with_the_defenders_lift_and_closeness_and_need_reach():
    from rogue_ball.sim.shooting import block_odds

    rim = court.LEFT_RIM
    def odds(slot, gap, feet=6.0):
        return block_odds(_contested_at(feet, {"away-1": (slot, Point(rim.x + feet - gap, rim.y))}),
                          "home-1")
    assert odds(5, 2.0) > odds(1, 2.0) > 0.0  # a big's lift beats a guard's
    assert odds(5, 1.0) > odds(5, 2.5)
    assert odds(5, 6.0) == 0.0  # out of reach
    assert block_odds(_alone_at(6.0), "home-1") == 0.0  # open: nothing to block
    # a three is not blocked (for now); 24.5 ft: 24 ft is a foot on the line, a two
    # (spec change, the foot rule)
    assert odds(5, 2.0, feet=24.5) == 0.0



def test_a_better_contester_bothers_the_shot_more_and_blocks_it_more_often():
    """The defender's contest rating: his hand costs the shot more and he times blocks
    better; awareness no longer times them."""
    from rogue_ball.sim.shooting import block_odds

    rim = court.LEFT_RIM
    s = _contested_at(3.0, {"away-1": (1, Point(rim.x + 0.5, rim.y))})
    good, poor = rate(s, "away-1", contest=0.9), rate(s, "away-1", contest=0.1)
    assert (shot_odds(good, "home-1").probability < shot_odds(s, "home-1").probability
            < shot_odds(poor, "home-1").probability)
    assert block_odds(good, "home-1") > block_odds(s, "home-1") > block_odds(poor, "home-1")
    assert block_odds(rate(s, "away-1", awareness=0.9), "home-1") == block_odds(s, "home-1")


def test_a_contested_big_has_to_finish_it_rather_than_dunk_it():
    """The dunk needs an open rim: with a set defender in front of him a big's shot is a
    finish, and his finishing rating counts."""
    rim = court.LEFT_RIM
    s = _contested_at(2.0, {"away-1": (5, Point(rim.x + 0.5, rim.y))}, shooter="home-5")
    odds = shot_odds(s, "home-5")
    assert not odds.dunk and odds.probability < 0.7
    assert shot_odds(rate(s, "home-5", finishing=0.9), "home-5").probability > \
        1.3 * shot_odds(rate(s, "home-5", finishing=0.1), "home-5").probability



def test_a_great_athletic_big_sometimes_dunks_through_the_contest_anyway():
    """Spec (user, 2026-12-17): a small chance for very talented, athletic, large bigs to
    still dunk on a set defender, more over a guard, little for an average player."""
    rim = court.LEFT_RIM
    def odds(defender_slot, **ratings):
        s = _contested_at(2.0, {"away-1": (defender_slot, Point(rim.x + 0.5, rim.y))},
                          shooter="home-5")
        return shot_odds(rate(s, "home-5", **ratings), "home-5")
    star_on_guard, star_on_big = odds(1, finishing=0.9), odds(5, finishing=0.9)
    assert 0.0 < odds(5).poster < 0.05
    assert star_on_guard.poster > star_on_big.poster > odds(5).poster
    assert star_on_guard.poster <= 0.3 and star_on_guard.poster_make > 0.6
    assert shot_odds(_alone_at(2.0, "home-5"), "home-5").poster == 0.0  # open: just a dunk


def test_a_dunk_through_the_contest_is_called_a_dunk_and_is_not_blocked():
    rim = court.LEFT_RIM
    s = _contested_at(2.0, {"away-1": (1, Point(rim.x + 0.5, rim.y))}, shooter="home-5")
    s = replace(rate(s, "home-5", finishing=1.0), ball=BallHeld("home-5"))
    assert shot_odds(s, "home-5").block > 0.0  # he could have been blocked
    result = step(s, [Shoot("home-5")], _Lowest())
    (taken,) = [e for e in result.events if isinstance(e, ShotTaken)]
    assert taken.dunk and taken.made
    assert result.state.ball.dunk  # the renderer throws it down

def test_no_one_man_blocks_more_than_half_of_the_shots():
    from rogue_ball.sim.shooting import MAX_BLOCK, blocks

    rim = court.LEFT_RIM
    s = _contested_at(3.0, {"away-5": (5, Point(rim.x + 2.5, rim.y))})
    s = rate(s, "away-5", contest=1.0)
    assert 0.4 < blocks(s, "home-1")["away-5"] <= MAX_BLOCK

def test_a_second_defender_at_the_rim_lowers_the_odds_further():
    """Every defender near the shot alters it, not only the nearest: the low man counts."""
    rim = court.LEFT_RIM
    one = {"away-1": (1, Point(rim.x + 3.0, rim.y))}
    two = {**one, "away-5": (5, Point(rim.x + 4.0, rim.y + 3.0))}
    assert shot_odds(_contested_at(5.0, two), "home-1").probability < \
        shot_odds(_contested_at(5.0, one), "home-1").probability


def test_a_crowded_paint_costs_a_two_even_from_beyond_the_contest():
    """Bodies in the paint: a second defender between the shot and the rim alters it even
    out of contest range (he walls off the finish), one trailing behind does not, and a
    three over the top is not crowded at all."""
    rim = court.LEFT_RIM
    one = {"away-1": (1, Point(rim.x + 3.0, rim.y))}  # 2 ft in front of a 5-ft shot
    wall = {**one, "away-5": (5, Point(rim.x + 1.0, rim.y + 5.5))}  # 6.8 ft, toward the rim
    trail = {**one, "away-5": (5, Point(rim.x + 11.8, rim.y))}  # 6.8 ft, behind him
    alone = shot_odds(_contested_at(5.0, one), "home-1").probability
    assert shot_odds(_contested_at(5.0, wall), "home-1").probability < 0.9 * alone
    assert shot_odds(_contested_at(5.0, trail), "home-1").probability == pytest.approx(alone)
    deep = {"away-1": (1, Point(rim.x + 22.0, rim.y)), "away-5": (5, Point(rim.x + 15.0, rim.y))}
    farther = {"away-1": (1, Point(rim.x + 22.0, rim.y))}
    assert shot_odds(_contested_at(24.0, deep), "home-1").probability == \
        pytest.approx(shot_odds(_contested_at(24.0, farther), "home-1").probability)


def test_one_set_defender_a_few_feet_off_keeps_a_rim_shot_under_seventy_percent():
    """Spec (user, 2026-12-16): 70% on a contested finish would be the best finisher ever.
    An average finisher 3 ft from the rim, one even-reach defender 3 ft in front of him:
    0.86 open x 0.70 (the contest holds up: CONTEST_SHAPE), less his chance of a block: 0.55."""
    rim = _alone_at(3.0).basket
    s = _contested_at(3.0, {"away-1": (1, Point(rim.x + 0.01, rim.y))})
    p = shot_odds(s, "home-1").probability
    assert 0.50 <= p < 0.62


def test_an_average_shooter_makes_a_league_average_three():
    """Spec (user, 2026-12-16): 0.38 wide open above the break, 0.25 with a set hand
    squarely 3 ft in front (x0.66); a poor shooter (0.2) under 0.30 even open. In games
    hands arrive late, from the side or flying, so a tight three goes ~0.31.
    Spec change, 2026-12-31 (user decision: lower the open rate, not the contest): 0.37 wide
    open, fit to the NBA's 3P% with the closest defender 6+ ft away (.387); 0.245 with the hand."""
    s = _alone_at(25.0)
    rim = s.basket
    assert shot_odds(s, "home-1").probability == pytest.approx(0.37, abs=0.01)
    assert shot_odds(rate(s, "home-1", three=0.2), "home-1").probability < 0.30
    hand = _contested_at(25.0, {"away-1": (1, Point(rim.x + 22.0, rim.y))})
    assert shot_odds(hand, "home-1").probability == pytest.approx(0.245, abs=0.01)


def test_an_open_man_steps_in_and_finishes_from_the_rim():
    """The last step: open 5 ft out, he lays it in from FINISH_AT, at the rim's open rate
    for his finishing; a set man on top of him keeps him where he is."""
    from rogue_ball.sim.shooting import FINISH_AT

    alone = shot_odds(_alone_at(5.0), "home-1")
    assert alone.zone == "rim" and alone.distance == pytest.approx(FINISH_AT)
    assert alone.probability == pytest.approx(shot_odds(_alone_at(FINISH_AT), "home-1").probability)
    poor = shot_odds(rate(_alone_at(5.0), "home-1", finishing=0.2), "home-1").probability
    assert poor < alone.probability
    rim = _alone_at(5.0).basket
    blocked = _contested_at(5.0, {"away-1": (1, Point(rim.x + 4.0, rim.y))})
    assert shot_odds(blocked, "home-1").distance == pytest.approx(5.0)


@pytest.mark.parametrize("off_baseline, at_once", [(2.0, False), (3.9, False), (4.2, True)])
def test_no_shot_goes_up_from_behind_the_backboard(off_baseline, at_once):
    """The board sits 4 ft off the baseline: from behind its plane no shot goes up. Spec
    change, 2026-12-18: a Shoot there is no longer refused (the user was left stuck under the
    rim); he steps out in front of the plane and goes up from there."""
    s = five_out_vs_man()
    rim = s.basket
    inward = 1.0 if rim.x < court.HALF_LENGTH else -1.0
    baseline = 0.0 if inward > 0 else court.LENGTH
    at = Point(baseline + inward * off_baseline, rim.y + 3.0)
    s = move(s, "home-1", at, heading=at.angle_to(rim))
    assert isinstance(s.ball, BallHeld) and s.ball.holder == "home-1"
    rng, commands = random.Random(0), [Shoot("home-1")]
    for tick in range(2 * TICK_HZ):
        result = step(s, commands, rng)
        commands, s = [], result.state
        assert not [e for e in result.events if isinstance(e, CommandRejected)]
        shots = [e for e in result.events if isinstance(e, ShotTaken)]
        if shots:
            assert (tick == 0) == at_once
            assert not court.behind_backboard(s.player("home-1").position, rim)
            return
    raise AssertionError("no shot went up")


def test_two_men_half_there_take_the_dunk_away_and_an_open_one_stays_a_dunk():
    """User, 2026-12-24: "open open dunks/layups should still be basically guaranteed, but
    if the defense is there it should change". One man 4 ft off a big's side leaves him the
    dunk; two, one either side, close the rim between them."""
    rim = court.LEFT_RIM
    left = {"away-4": (4, Point(rim.x + 2.0, rim.y + 4.0))}
    both = {**left, "away-3": (3, Point(rim.x + 2.0, rim.y - 4.0))}
    assert shot_odds(_alone_at(2.0, "home-5"), "home-5").probability >= 0.97
    assert shot_odds(_contested_at(2.0, left, "home-5"), "home-5").dunk
    two = shot_odds(_contested_at(2.0, both, "home-5"), "home-5")
    assert not two.dunk and two.probability < 0.6


def test_a_man_on_the_shooters_hip_is_traffic():
    """User log keypress02.jsonl, 2026-12-24: three men within 4 ft cost a short shot little.
    A second man beside and a little behind a 5-ft shot, out of contest range, still walls
    off the finish."""
    rim = court.LEFT_RIM
    one = {"away-1": (1, Point(rim.x + 3.0, rim.y))}
    off = math.radians(180 - 110)  # 110 degrees off his line to the rim
    hip = {**one, "away-5": (5, Point(rim.x + 5.0 + 6.8 * math.cos(off), rim.y + 6.8 * math.sin(off)))}
    alone = shot_odds(_contested_at(5.0, one), "home-1").probability
    assert shot_odds(_contested_at(5.0, hip), "home-1").probability < 0.9 * alone


@pytest.mark.parametrize("rim", [court.LEFT_RIM, court.RIGHT_RIM])
@pytest.mark.parametrize("side", [1, -1])
def test_zones_split_at_the_break_where_the_corner_line_meets_the_arc(rim, side):
    """Just below the break, a foot clear of the 22 ft line, is a corner three; just above
    it, a foot clear of the arc, an above-the-break three; a foot on either line, or
    inside it, a long two. Spec change (foot rule, NBA Rule 5 Sec I): the shooter's centre
    must be court.FOOT past the line, so the threes are tested at 22 + FOOT + .01."""
    toward_center = 1 if rim is court.LEFT_RIM else -1

    def at(along: float, across: float) -> str:
        x = rim.x + (court.CORNER_THREE_ALONG + along) * toward_center
        return zone_at(Point(x, rim.y + side * across), rim)[0]

    clear = 22.0 + court.FOOT + 0.01
    assert at(-0.01, clear) == "corner3"
    assert at(0.01, clear) == "three"
    assert at(-0.01, 22.01) == "mid"  # foot on the corner line
    assert at(-0.01, 21.99) == "mid"
    assert at(0.01, 21.99) == "mid"


def test_a_longer_wingspan_reaches_higher_over_the_rim():
    """The dunk reads the same standing reach as a block (Body.reach): two more inches of
    wingspan at the same height are an inch more over the rim."""
    big = five_out_vs_man().player("home-5")
    long = replace(big, body=replace(big.body, wingspan_in=big.body.wingspan_in + 2.0))
    assert lift_over_rim(long) - lift_over_rim(big) == pytest.approx(1.0)


def test_long_arms_block_more_and_from_farther():
    """(2026-12-31, feature/arms-envelope) A block needs the shot's early flight in his hand
    at the top of his jump (sim/hands.py): from the same spot a long big gets more of it
    than a guard, and still gets a hand to it a step farther off, where the guard cannot."""
    from rogue_ball.sim.shooting import blocks

    rim = court.LEFT_RIM

    def odds(slot, feet):
        s = _contested_at(6.0, {"away-1": (slot, Point(rim.x + 6.0 - feet, rim.y))})
        return blocks(s, "home-1").get("away-1", 0.0)

    assert odds(5, 3.0) > odds(1, 3.0) > 0.0
    far = next(f for f in (x / 4 for x in range(8, 40)) if odds(1, f) == 0.0)
    assert odds(5, far) > 0.0
