import math
import random
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim import boxout
from rogue_ball.sim.boxout import box_out, sealed
from rogue_ball.sim.commands import Shoot
from rogue_ball.sim.contact import separate
from rogue_ball.sim.events import BoxedOut, Rebound
from rogue_ball.sim.miss_read import read_ticks
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallLoose, BallShot, BoxingOut, Glass, GlassCalls
from rogue_ball.sim.step import step

RIM = court.LEFT_RIM  # home attacks it
FAR = Point(80.0, 25.0)


def place(state, **where):
    spots = {k.replace("_", "-"): v for k, v in where.items()}
    players = tuple(replace(p, position=spots.get(p.id, FAR), target=spots.get(p.id, FAR))
                    for p in state.players)
    return replace(state, players=players)


def shot_up(state, glass=Glass.BALANCE):
    shooter = state.player("home-1")
    ball = BallShot("home-1", shooter.position, RIM, state.tick, state.tick + 20, made=False, points=3)
    return replace(state, ball=ball, glass=GlassCalls(home=glass))


def read_it(state, *ids):
    """The shot has been up long enough for `ids` to read it, and they face the shooter."""
    shooter = state.player("home-1").position
    players = tuple(replace(p, heading=p.position.angle_to(shooter)) if p.id in ids else p
                    for p in state.players)
    late = max(read_ticks(state.player(i)) for i in ids)
    return replace(state, players=players, tick=state.tick + late)


def test_the_man_guarding_a_crasher_gets_between_him_and_the_rim():
    """(2026-12-31, feature/geometric-boards: no roll at the start; the box-out is not held
    until the boxer gets there and seals him. 2026-12-31, feature/boxer-reaction: he boxes
    once he has read the shot, so the shot has been up his read time.)"""
    big = Point(RIM.x + 10.0, 30.0)
    state = shot_up(place(five_out_vs_man(), home_1=Point(RIM.x + 24.0, 25.0), home_5=big,
                          away_5=Point(RIM.x + 8.0, 34.0)))
    after, events = box_out(read_it(state, "away-5"))
    assert BoxingOut("away-5", "home-5", False) in after.boxing
    assert not [e for e in events if e.defender == "away-5"]
    spot, boxer, man = after.player("away-5").target, after.player("away-5"), after.player("home-5")
    assert spot.distance_to(RIM) < big.distance_to(RIM)
    assert spot.distance_to(big) == pytest.approx(boxer.body.radius + man.body.radius)  # touching


def test_a_boxer_boxes_out_once_he_has_read_the_shot():
    big = Point(RIM.x + 10.0, 30.0)
    state = shot_up(place(five_out_vs_man(), home_1=Point(RIM.x + 24.0, 25.0), home_5=big,
                          away_5=Point(RIM.x + 8.0, 34.0)))
    up = read_it(state, "away-5")
    assert not box_out(replace(up, tick=up.tick - 1))[0].boxing  # still reading it
    blind = tuple(replace(p, heading=p.heading + math.pi) if p.id == "away-5" else p
                  for p in up.players)
    assert not box_out(replace(up, players=blind))[0].boxing  # he has not seen it go up
    assert box_out(up)[0].boxing


def test_a_good_rebounder_reads_the_miss_sooner():
    boxer = five_out_vs_man().player("away-5")
    good = replace(boxer, profile=replace(boxer.profile, rebounding=0.8))
    poor = replace(boxer, profile=replace(boxer.profile, rebounding=0.2))
    assert read_ticks(good) < read_ticks(boxer) < read_ticks(poor)


def test_nobody_boxes_out_a_safety():
    state = shot_up(place(five_out_vs_man(), home_1=Point(RIM.x + 24.0, 25.0),
                          home_2=Point(RIM.x + 10.0, 30.0), away_2=Point(RIM.x + 8.0, 34.0)))
    after, _ = box_out(state)
    assert all(b.man != "home-2" for b in after.boxing)  # balance: the 2 gets back


def test_a_defender_releasing_for_the_break_boxes_nobody():
    spot = Point(RIM.x + 8.0, 20.0)
    state = place(five_out_vs_man(), home_5=Point(RIM.x + 6.0, 30.0),
                  away_1=Point(RIM.x + 8.0, 33.0), away_4=Point(RIM.x + 3.0, 22.0))
    state = replace(state, ball=BallLoose(RIM, spot, -10, 5),
                    boxing=(BoxingOut("away-1", "home-5", True),))
    after, _ = box_out(state)
    assert all(b.defender != "away-1" for b in after.boxing)  # the 1 is the outlet man


def test_a_boxer_seals_a_man_behind_his_hips_until_the_man_gets_his_own_by():
    """(2026-12-31, feature/geometric-boards: a box-out is beaten by the geometry, not by a
    BEAT_CHANCE roll on his rebounding and motor.)"""
    state = place(five_out_vs_man(), home_5=Point(RIM.x + 10.0, 25.0),
                  away_5=Point(RIM.x + 8.0, 25.0))
    man = replace(state.player("home-5"), heading=math.pi)  # both watch the rim
    boxer = replace(state.player("away-5"), heading=math.pi)
    assert sealed(boxer, man, held=False)  # touching, his back to him
    assert not sealed(replace(boxer, heading=0.0), man, held=False)  # facing him: no seal
    touching = boxer.body.radius + man.body.radius
    off = replace(man, position=Point(RIM.x + 8.0 + touching + boxout.SEAL_GAP + 0.1, 25.0))
    assert not sealed(boxer, off, held=True)  # off him
    beside = replace(man, position=Point(RIM.x + 8.3, 27.0))
    assert sealed(boxer, beside, held=True)  # at his side, not by him: still held
    by = replace(man, position=Point(RIM.x + 7.0, 27.0))
    assert not sealed(boxer, by, held=True)  # his hips past the boxer's: beaten
    boxing = (BoxingOut("away-5", "home-5", False),)
    on = replace(state, ball=shot_up(state).ball, boxing=boxing, glass=GlassCalls(home=Glass.BALANCE),
                 players=tuple(man if p.id == man.id else boxer if p.id == boxer.id else p
                               for p in state.players))
    after, events = box_out(on)
    assert BoxedOut(0, "away-5", "home-5", True) in events
    assert BoxingOut("away-5", "home-5", True) in after.boxing


def test_a_boxer_with_his_back_to_his_man_holds_him():
    man_at, boxer_at = Point(RIM.x + 10.0, 25.0), Point(RIM.x + 8.5, 25.0)
    state = place(five_out_vs_man(), home_5=man_at, away_5=boxer_at)
    players = tuple(replace(p, heading=3.14159 if p.id == "away-5" else p.heading)
                    for p in state.players)  # facing the rim, away from his man
    state = replace(state, players=players)
    blind = separate(state)
    held = separate(replace(state, boxing=(BoxingOut("away-5", "home-5", True),)))
    gave_blind = blind.player("away-5").position.distance_to(boxer_at)
    gave_held = held.player("away-5").position.distance_to(boxer_at)
    man, boxer = state.player("home-5"), state.player("away-5")
    overlap = man.body.radius + boxer.body.radius - 1.5
    assert gave_held == pytest.approx(overlap / 2)  # equal bodies: half
    assert gave_blind > gave_held  # unbraced, he is bumped back


def _offensive_share(seeds: int) -> float:
    """Five-out, crash called, home-1 shoots a three: the offense's share of the boards."""
    boards = []
    for seed in range(seeds):
        rng = random.Random(seed)
        state = step(replace(five_out_vs_man(), glass=GlassCalls(home=Glass.CRASH)),
                     [Shoot("home-1")], rng).state
        while isinstance(state.ball, BallShot | BallLoose):
            result = step(state, [], rng)
            state = result.state
            boards += [e.offensive for e in result.events if isinstance(e, Rebound)]
    return sum(boards) / len(boards)


@pytest.mark.slow
def test_box_outs_keep_crashers_off_the_glass(monkeypatch):
    """(2026-12-31, feature/geometric-boards: box-outs against none, not held against beaten
    rolls; the board is whoever's hands the ball comes to.)"""
    boxed = _offensive_share(300)
    monkeypatch.setattr(boxout, "BOX_REACH", 0.0)
    unboxed = _offensive_share(300)
    assert unboxed > boxed + 0.08
