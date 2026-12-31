import random
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim import boxout
from rogue_ball.sim.boxout import beat_chance, box_out
from rogue_ball.sim.commands import Shoot
from rogue_ball.sim.contact import separate
from rogue_ball.sim.events import BoxedOut, Rebound
from rogue_ball.sim.profile import Profile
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


def test_the_man_guarding_a_crasher_gets_between_him_and_the_rim(monkeypatch):
    monkeypatch.setattr(boxout, "BEAT_CHANCE", 1e-9)
    big = Point(RIM.x + 10.0, 30.0)
    state = shot_up(place(five_out_vs_man(), home_1=Point(RIM.x + 24.0, 25.0), home_5=big,
                          away_5=Point(RIM.x + 8.0, 34.0)))
    after, events = box_out(state, random.Random(0))
    assert BoxedOut(0, "away-5", "home-5", True) in events
    spot, boxer, man = after.player("away-5").target, after.player("away-5"), after.player("home-5")
    assert spot.distance_to(RIM) < big.distance_to(RIM)
    assert spot.distance_to(big) == pytest.approx(boxer.body.radius + man.body.radius)  # touching


def test_nobody_boxes_out_a_safety():
    state = shot_up(place(five_out_vs_man(), home_1=Point(RIM.x + 24.0, 25.0),
                          home_2=Point(RIM.x + 10.0, 30.0), away_2=Point(RIM.x + 8.0, 34.0)))
    after, _ = box_out(state, random.Random(0))
    assert all(b.man != "home-2" for b in after.boxing)  # balance: the 2 gets back


def test_a_defender_releasing_for_the_break_boxes_nobody():
    spot = Point(RIM.x + 8.0, 20.0)
    state = place(five_out_vs_man(), home_5=Point(RIM.x + 6.0, 30.0),
                  away_1=Point(RIM.x + 8.0, 33.0), away_4=Point(RIM.x + 3.0, 22.0))
    state = replace(state, ball=BallLoose(RIM, spot, -10, 5),
                    boxing=(BoxingOut("away-1", "home-5", True),))
    after, _ = box_out(state, random.Random(0))
    assert all(b.defender != "away-1" for b in after.boxing)  # the 1 is the outlet man


def test_crashers_with_motor_and_rebounding_beat_more_box_outs():
    average = five_out_vs_man().player("home-5")
    eager = replace(average, profile=Profile(rebounding=0.8, motor=0.8))
    assert beat_chance(average, average) == pytest.approx(boxout.BEAT_CHANCE)
    assert beat_chance(eager, average) > beat_chance(average, average) + 0.15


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
def test_a_held_box_out_keeps_crashers_off_the_glass(monkeypatch):
    monkeypatch.setattr(boxout, "BEAT_CHANCE", 1e-9)
    held = _offensive_share(300)
    monkeypatch.setattr(boxout, "BEAT_CHANCE", 1.0 - 1e-9)
    beaten = _offensive_share(300)
    # 600 seeds: .25 held, .42 beaten
    assert beaten > held + 0.08
