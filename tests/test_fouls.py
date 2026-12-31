import math
import random
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.autopilot import shot_value
from rogue_ball.sim.boxout import box_out
from rogue_ball.sim.commands import Shoot
from rogue_ball.sim.events import FreeThrow, PossessionStarted, ShootingFoul, ShotMade
from rogue_ball.sim.fouls import (
    AT_LINE,
    BETWEEN_SECONDS,
    LATE_SECONDS,
    SETUP_SECONDS,
    lane_spots,
    line,
    resolve_free_throws,
)
from rogue_ball.sim.periods import game_seconds_left, start_game
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.shooting import launch_shot, resolve_shot, shot_odds
from rogue_ball.sim.state import (
    BallAtLine,
    BallDead,
    BallFreeThrow,
    BallHeld,
    BallLoose,
    BallShot,
    Glass,
    GlassCalls,
    Team,
    ball_position,
)
from rogue_ball.sim.step import TICK_HZ, step


def _move(state, pid, pos):
    return replace(state, players=tuple(replace(p, position=pos, target=pos) if p.id == pid
                                        else p for p in state.players))


def _rate(state, pid, **ratings):
    return replace(state, players=tuple(
        replace(p, profile=replace(p.profile, **ratings)) if p.id == pid else p
        for p in state.players))


def _at(feet, defender_off=None, closing=10.0):
    """home-1 `feet` in front of the rim facing it; away-1 `defender_off` feet goal-side of
    him (else at half court with the rest), running at him at `closing` ft/s.

    (2026-12-31, feature/contact-fouls: a foul is a body run into the shooter, sim/contact_fouls.py;
    a still man on top of him is vertical, so the fouling fixtures give away-1 a run at him.)"""
    s = five_out_vs_man()
    rim = s.basket
    s = _move(s, "home-1", Point(rim.x + feet, rim.y))
    s = replace(s, players=tuple(replace(p, heading=p.position.angle_to(rim)) if p.id == "home-1"
                                 else p for p in s.players))
    for i in range(1, 6):
        s = _move(s, f"away-{i}", Point(court.HALF_LENGTH, 5.0 + 8 * i))
    if defender_off is not None:
        s = _move(s, "away-1", Point(rim.x + feet - defender_off, rim.y))
        s = replace(s, players=tuple(replace(p, velocity=Point(closing, 0.0)) if p.id == "away-1"
                                     else p for p in s.players))
    return replace(s, ball=BallHeld("home-1"))


class _Rolls(random.Random):
    """Hands out the given rolls in order, then 0.99."""

    def __init__(self, *rolls):
        super().__init__(0)
        self.rolls = list(rolls)

    def random(self):
        return self.rolls.pop(0) if self.rolls else 0.99


def test_a_man_on_top_of_the_shooter_fouls_him_and_an_open_shot_is_not_fouled():
    assert shot_odds(_at(3.0, 1.0), "home-1").foul > 0.1
    assert shot_odds(_at(3.0), "home-1").foul == 0.0


def test_a_man_who_stays_vertical_or_stops_in_time_does_not_foul():
    """(2026-12-31, feature/contact-fouls: verticality, from the bodies' runs.)"""
    assert shot_odds(_at(3.0, 1.0, closing=0.0), "home-1").foul == 0.0
    assert shot_odds(_at(3.0, 1.0, closing=-5.0), "home-1").foul == 0.0  # giving ground
    assert shot_odds(_at(3.0, 4.0, closing=4.0), "home-1").foul == 0.0  # stops short
    assert shot_odds(_at(3.0, 1.0, closing=15.0), "home-1").foul > \
        shot_odds(_at(3.0, 1.0, closing=5.0), "home-1").foul


def test_a_man_running_past_the_shooter_does_not_foul_him():
    """(2026-12-31, feature/contact-fouls: the bodies' paths through the air time.)"""
    s = _at(3.0, 2.5, closing=0.0)
    past = replace(s, players=tuple(replace(p, velocity=Point(0.0, 15.0)) if p.id == "away-1"
                                    else p for p in s.players))
    assert shot_odds(past, "home-1").foul == 0.0


def test_the_same_contact_fouls_alike_at_the_rim_and_on_a_jumper():
    """(2026-12-31, feature/contact-fouls: replaces "contact is likelier at the rim than on
    a jumper", a zone rate. Contact is likelier at the rim because help arrives there late,
    which is geometry's; the same run into the shooter is the same foul anywhere.)"""
    assert shot_odds(_at(3.0, 1.0), "home-1").foul == \
        pytest.approx(shot_odds(_at(20.0, 1.0), "home-1").foul)


def test_an_undisciplined_defender_fouls_more_and_a_finisher_draws_more():
    s = _at(3.0, 1.0)
    foul = lambda st: shot_odds(st, "home-1").foul
    assert foul(_rate(s, "away-1", discipline=0.1)) > foul(s) > foul(_rate(s, "away-1", discipline=0.9))
    assert foul(_rate(s, "home-1", finishing=0.9)) > foul(s)
    jumper = _at(20.0, 1.0)
    assert foul(_rate(jumper, "home-1", finishing=0.9)) == foul(jumper)


def test_the_foul_is_rolled_at_release_and_names_the_defender():
    """Spec change (feature/referees): the crew is perfect here (no crew), and the
    ShootingFoul also names the calling ref and the spot, so it is matched by its players."""
    s = replace(_rate(_at(3.0, 1.0), "away-1", contest=0.0), crew=None)  # no block
    odds = shot_odds(s, "home-1")
    rolls = [odds.poster + 0.001] if odds.poster else []
    rolls += [odds.block + 0.001] if odds.block else []
    s, events = launch_shot(s, Shoot("home-1"), _Rolls(*rolls, 0.0, 0.99), TICK_HZ)
    assert s.ball.fouled_by == "away-1"
    assert any(isinstance(e, ShootingFoul) and (e.tick, e.shooter, e.defender)
               == (s.tick, "home-1", "away-1") for e in events)


def _arriving(made, points, fouled_by="away-1"):
    s = _at(3.0, 1.0)
    shot = BallShot("home-1", s.player("home-1").position, s.basket, s.tick, s.tick, made,
                    points, fouled_by)
    return replace(s, ball=shot, score=s.score)


def test_an_and_one_counts_the_basket_and_sends_him_to_the_line_for_one():
    s, events = resolve_shot(_arriving(True, 2), _Rolls(), TICK_HZ)
    assert [type(e) for e in events] == [ShotMade]
    assert s.score[Team.HOME] == 2 and s.offense is Team.HOME
    assert s.ball == BallAtLine("home-1", 1, s.tick + math.ceil(SETUP_SECONDS * TICK_HZ))
    assert s.shot_clock_ends is None and s.play is None


def test_a_fouled_three_that_misses_shoots_three():
    s, events = resolve_shot(_arriving(False, 3), _Rolls(), TICK_HZ)
    assert events == [] and s.score[Team.HOME] == 0
    assert isinstance(s.ball, BallAtLine) and s.ball.left == 3


def _at_line(left, release_in=0, lined_up=True):
    """home-1 at the line with `left` free throws, the lane lined up (or as it stood)."""
    s = _at(3.0, 1.0)
    if lined_up:
        for pid, spot in lane_spots(s, "home-1").items():
            s = _move(s, pid, spot)
    return replace(s, ball=BallAtLine("home-1", left, s.tick + release_in))


def test_he_shoots_once_it_is_time_and_the_lane_is_set_or_long_after():
    rng = _Rolls()
    early = _at_line(2, release_in=5)
    assert resolve_free_throws(early, rng, TICK_HZ)[0].ball == early.ball
    unset = _at_line(2, lined_up=False)
    assert resolve_free_throws(unset, rng, TICK_HZ)[0].ball == unset.ball
    late = replace(unset, tick=unset.tick + math.ceil(LATE_SECONDS * TICK_HZ))
    assert isinstance(resolve_free_throws(late, rng, TICK_HZ)[0].ball, BallFreeThrow)
    s, _ = resolve_free_throws(_at_line(2), rng, TICK_HZ)
    assert isinstance(s.ball, BallFreeThrow) and s.ball.end == s.basket and s.ball.left == 2


def _arriving_free_throw(left):
    s, _ = resolve_free_throws(_at_line(left), _Rolls(), TICK_HZ)
    return replace(s, tick=s.ball.arrival_tick)


def test_a_free_throw_scores_one_and_the_next_waits_for_its_turn():
    s, events = resolve_free_throws(_arriving_free_throw(2), _Rolls(0.0), TICK_HZ)
    assert [type(e) for e in events] == [FreeThrow] and s.score[Team.HOME] == 1
    assert s.ball == BallAtLine("home-1", 1, s.tick + math.ceil(BETWEEN_SECONDS * TICK_HZ))


def test_a_made_last_free_throw_hands_the_ball_over():
    s, events = resolve_free_throws(_arriving_free_throw(1), _Rolls(0.0), TICK_HZ)
    assert [type(e) for e in events] == [FreeThrow, PossessionStarted]
    assert s.offense is Team.AWAY and isinstance(s.ball, BallDead)


def test_a_missed_last_free_throw_comes_off_the_rim_live():
    s, events = resolve_free_throws(_arriving_free_throw(1), _Rolls(0.99), TICK_HZ)
    assert [type(e) for e in events] == [FreeThrow] and not events[0].made
    assert isinstance(s.ball, BallLoose) and s.ball.start == s.basket
    assert s.offense is Team.HOME


def test_the_lane_lines_up_defense_inside_offense_next_shooter_checked():
    s = _rate(_rate(_at(3.0, 1.0), "away-4", rebounding=0.9), "away-5", rebounding=0.8)
    s = _rate(_rate(s, "home-4", rebounding=0.9), "home-5", rebounding=0.8)
    s = replace(s, players=tuple(replace(p, assignment="home-1") if p.id == "away-1" else p
                                 for p in s.players))
    spots = lane_spots(s, "home-1")
    rim = s.basket
    assert len(spots) == 10 and len(set(spots.values())) == 10
    assert spots["home-1"] == line(rim)
    low = sorted(spots, key=lambda pid: spots[pid].distance_to(rim))[:4]
    assert set(low[:2]) == {"away-4", "away-5"} and set(low[2:]) == {"home-4", "home-5"}
    lane = court.LANE_WIDTH / 2
    assert all(abs(spots[pid].y - rim.y) > lane for pid in low)
    along = sorted(court.from_baseline(spots[pid], rim) for pid in low)
    assert along == pytest.approx([9.5, 9.5, 12.5, 12.5])  # in the spaces 8-11 and 11-14
    assert spots["away-1"].distance_to(rim) > court.THREE_POINT_RADIUS
    assert spots["away-1"].distance_to(spots["home-1"]) < spots["away-2"].distance_to(spots["home-1"])


def test_the_lane_fills_before_the_first_free_throw_and_the_game_clock_stops():
    s = start_game(_at(3.0, 1.0), TICK_HZ)
    s, _ = resolve_shot(replace(_arriving(False, 2), game=s.game), _Rolls(), TICK_HZ)
    left = game_seconds_left(s, TICK_HZ)
    rng = random.Random(3)
    while isinstance(s.ball, BallAtLine):
        s = step(s, [], rng).state
    assert isinstance(s.ball, BallFreeThrow)
    spots = lane_spots(s, "home-1")
    off = {p.id: p.position.distance_to(spots[p.id]) for p in s.players}
    lane = sorted(spots, key=lambda pid: spots[pid].distance_to(s.basket))[:4]
    assert all(off[pid] <= AT_LINE for pid in [*lane, "home-1"])
    assert max(off.values()) < 3.0
    assert game_seconds_left(s, TICK_HZ) == left


def test_drawing_the_foul_is_worth_points_to_the_shot():
    """The autopilot prices contact: the same contested layup is worth more against a
    defender who fouls."""
    s = _at(3.0, 1.0)
    assert shot_value(_rate(s, "away-1", discipline=0.0), "home-1") > \
        shot_value(_rate(s, "away-1", discipline=1.0), "home-1")


def test_a_missed_free_throw_is_boxed_out_from_the_lane_spots():
    """(2026-12-31, feature/geometric-boards: FREE_THROW_EDGE is gone. The defense's inside
    position off a missed free throw is the lane spots themselves and the box-outs from
    them, as on any miss: sim/boxout.py.
    2026-12-31, feature/boxer-reaction: a lane man boxes once he sees the miss, so the
    lane men look at it.)"""
    s, _ = resolve_free_throws(_arriving_free_throw(1), _Rolls(0.99), TICK_HZ)
    end = s.ball.end
    s = _move(replace(s, glass=GlassCalls(home=Glass.CRASH)), "home-3", Point(end.x + 4.0, end.y - 4.0))
    ball = ball_position(s)
    lane = [p for p in s.players if p.team is not s.offense]
    looking = {p.id: replace(p, heading=p.position.angle_to(ball)) for p in lane}
    s = replace(s, players=tuple(looking.get(p.id, p) for p in s.players))
    after, _ = box_out(s)
    (b,) = [b for b in after.boxing if b.man == "home-3"]
    boxer = after.player(b.defender)
    assert boxer.team is not after.offense
    assert boxer.target.distance_to(end) < after.player("home-3").position.distance_to(end)