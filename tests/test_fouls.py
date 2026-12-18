import random
from dataclasses import replace

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.autopilot import shot_value
from rogue_ball.sim.commands import Shoot
from rogue_ball.sim.events import FreeThrow, PossessionStarted, Rebound, ShootingFoul, ShotMade
from rogue_ball.sim.fouls import FT_OREB
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.shooting import launch_shot, resolve_shot, shot_odds
from rogue_ball.sim.state import BallHeld, BallShot, Team
from rogue_ball.sim.step import TICK_HZ


def _move(state, pid, pos):
    return replace(state, players=tuple(replace(p, position=pos, target=pos) if p.id == pid
                                        else p for p in state.players))


def _rate(state, pid, **ratings):
    return replace(state, players=tuple(
        replace(p, profile=replace(p.profile, **ratings)) if p.id == pid else p
        for p in state.players))


def _at(feet, defender_off=None):
    """home-1 `feet` in front of the rim facing it; away-1 `defender_off` feet goal-side of
    him (else at half court with the rest)."""
    s = five_out_vs_man()
    rim = s.basket
    s = _move(s, "home-1", Point(rim.x + feet, rim.y))
    s = replace(s, players=tuple(replace(p, heading=p.position.angle_to(rim)) if p.id == "home-1"
                                 else p for p in s.players))
    for i in range(1, 6):
        s = _move(s, f"away-{i}", Point(court.HALF_LENGTH, 5.0 + 8 * i))
    if defender_off is not None:
        s = _move(s, "away-1", Point(rim.x + feet - defender_off, rim.y))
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


def test_contact_is_likelier_at_the_rim_than_on_a_jumper():
    assert shot_odds(_at(3.0, 1.0), "home-1").foul > 2 * shot_odds(_at(20.0, 1.0), "home-1").foul


def test_an_undisciplined_defender_fouls_more_and_a_finisher_draws_more():
    s = _at(3.0, 1.0)
    foul = lambda st: shot_odds(st, "home-1").foul
    assert foul(_rate(s, "away-1", discipline=0.1)) > foul(s) > foul(_rate(s, "away-1", discipline=0.9))
    assert foul(_rate(s, "home-1", finishing=0.9)) > foul(s)
    jumper = _at(20.0, 1.0)
    assert foul(_rate(jumper, "home-1", finishing=0.9)) == foul(jumper)


def test_the_foul_is_rolled_at_release_and_names_the_defender():
    s = _rate(_at(3.0, 1.0), "away-1", contest=0.0)  # no block
    odds = shot_odds(s, "home-1")
    rolls = [odds.poster + 0.001] if odds.poster else []
    rolls += [odds.block + 0.001] if odds.block else []
    s, events = launch_shot(s, Shoot("home-1"), _Rolls(*rolls, 0.0, 0.99), TICK_HZ)
    assert s.ball.fouled_by == "away-1"
    assert ShootingFoul(s.tick, "home-1", "away-1") in events


def _arriving(made, points, fouled_by="away-1"):
    s = _at(3.0, 1.0)
    shot = BallShot("home-1", s.player("home-1").position, s.basket, s.tick, s.tick, made,
                    points, fouled_by)
    return replace(s, ball=shot, score=s.score)


def test_an_and_one_counts_the_basket_and_shoots_one():
    s, events = resolve_shot(_arriving(True, 2), _Rolls(0.0), TICK_HZ)
    assert [type(e) for e in events] == [ShotMade, FreeThrow, PossessionStarted]
    assert s.score[Team.HOME] == 3
    assert s.offense is Team.AWAY


def test_a_fouled_three_that_misses_shoots_three():
    s, events = resolve_shot(_arriving(False, 3), _Rolls(0.0, 0.0, 0.0), TICK_HZ)
    assert [type(e) for e in events] == [FreeThrow] * 3 + [PossessionStarted]
    assert s.score[Team.HOME] == 3


def test_a_missed_last_free_throw_is_rebounded_mostly_by_the_defense():
    s, events = resolve_shot(_arriving(False, 2), _Rolls(0.99, 0.99, 0.99), TICK_HZ)
    assert isinstance(events[-1], PossessionStarted) and s.offense is Team.AWAY
    s, events = resolve_shot(_arriving(False, 2), _Rolls(0.99, 0.99, FT_OREB / 2), TICK_HZ)
    rebound = next(e for e in events if isinstance(e, Rebound))
    assert rebound.offensive and s.offense is Team.HOME and isinstance(s.ball, BallHeld)
    assert s.shot_clock_ends is not None


def test_drawing_the_foul_is_worth_points_to_the_shot():
    """The autopilot prices contact: the same contested layup is worth more against a
    defender who fouls."""
    s = _at(3.0, 1.0)
    assert shot_value(_rate(s, "away-1", discipline=0.0), "home-1") > \
        shot_value(_rate(s, "away-1", discipline=1.0), "home-1")
