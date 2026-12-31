"""Fouls from contact (sim/contact_fouls.py): who ran into whom decides the whistle."""

import math
import random
from dataclasses import replace

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim import referees
from rogue_ball.sim.contact_fouls import body_fouls, body_hits, hit_speed
from rogue_ball.sim.events import Charge, CommonFoul, PossessionStarted
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallDead, BallHeld, Team
from rogue_ball.sim.step import TICK_HZ


def _set_up(off_rim, holder_run, defender_run, defender_hips=None):
    """home-1 `off_rim` feet out driving at the rim at `holder_run`, away-1 a body's width
    goal-side of him, overlapping, running at him at `defender_run`; the rest far off."""
    s = five_out_vs_man()
    rim = s.basket
    holder = s.player("home-1")
    gap = 0.9 * (holder.body.radius + s.player("away-1").body.radius)
    spots = {"home-1": Point(rim.x + off_rim, rim.y),
             "away-1": Point(rim.x + off_rim - gap, rim.y)}
    runs = {"home-1": Point(-holder_run, 0.0), "away-1": Point(defender_run, 0.0)}
    hips = {"home-1": math.pi, "away-1": 0.0 if defender_hips is None else defender_hips}
    players = []
    for p in s.players:
        if p.id in spots:
            p = replace(p, position=spots[p.id], target=spots[p.id], velocity=runs[p.id],
                        hips=hips[p.id])
        elif p.team is Team.AWAY:
            far = Point(court.HALF_LENGTH, 5.0 + 8 * int(p.id[-1]))
            p = replace(p, position=far, target=far)
        players.append(p)
    return replace(s, players=tuple(players), ball=BallHeld("home-1"), crew=None)


def test_a_closing_man_meets_the_other_at_his_own_run_at_most():
    assert hit_speed(0.0, 10.0, 5.0, 0.0, 0.0) == 10.0
    assert hit_speed(0.0, 10.0, -8.0, 0.0, 0.0) == 2.0  # running after a man running away
    assert hit_speed(0.0, 0.0, 10.0, 0.0, 0.0) == 0.0  # stood still: the other ran into him
    assert hit_speed(1.0, 4.0, 0.0, 20.0, 1.0) == 0.0  # stops short
    assert hit_speed(1.0, 10.0, 0.0, 0.0, 0.05) == 0.0  # too far for the window


def test_driving_into_a_set_man_is_a_charge_and_a_man_stepping_in_is_a_block():
    (call, defender, odds), = body_hits(_set_up(15.0, 12.0, 0.0), TICK_HZ)
    assert (call, defender) == (referees.CHARGE, "away-1") and odds > 0.0
    (call, defender, odds), = body_hits(_set_up(15.0, 2.0, 10.0), TICK_HZ)
    assert (call, defender) == (referees.BLOCKING_FOUL, "away-1") and odds > 0.0


def test_no_charge_in_the_restricted_area_or_off_a_man_not_squared_up():
    assert body_hits(_set_up(court.RESTRICTED_AREA_RADIUS - 1.0, 12.0, 0.0), TICK_HZ) == []
    assert body_hits(_set_up(15.0, 12.0, 0.0, defender_hips=math.pi / 2), TICK_HZ) == []


def test_a_man_giving_ground_or_leaning_is_not_a_foul():
    assert body_hits(_set_up(15.0, 12.0, -10.0), TICK_HZ) == []
    assert body_hits(_set_up(15.0, 0.5, 0.0), TICK_HZ) == []


class _Fouls(random.Random):
    def random(self):
        return 0.0


def test_a_called_charge_turns_it_over_and_a_block_is_a_personal_foul():
    moved = _set_up(15.0, 12.0, 0.0)
    after, events = body_fouls(moved, moved, _Fouls(0), TICK_HZ)
    assert [type(e) for e in events] == [Charge, PossessionStarted]
    assert after.offense is Team.AWAY and isinstance(after.ball, BallDead)
    moved = _set_up(15.0, 2.0, 10.0)
    after, events = body_fouls(moved, moved, _Fouls(0), TICK_HZ)
    assert any(isinstance(e, CommonFoul) and e.defender == "away-1" for e in events)
