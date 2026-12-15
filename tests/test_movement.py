import itertools
import math
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.movement import steer
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.step import DT


def speed(v: Point) -> float:
    return math.hypot(v.x, v.y)


def walk(p, ticks):
    trail = [p]
    for _ in range(ticks):
        pos, vel = steer(p, DT)
        p = replace(p, position=pos, velocity=vel)
        trail.append(p)
    return trail


@pytest.fixture
def player():
    return five_out_vs_man().player("home-2")


@pytest.mark.parametrize("distance", [0.5, 6.0, 30.0])
def test_arrives_and_stops(player, distance):
    start = player.position
    p = replace(player, target=Point(start.x + distance * 0.6, start.y - distance * 0.8))
    end = walk(p, 200)[-1]
    assert end.position == p.target
    assert end.velocity == Point(0.0, 0.0)


def test_speed_and_acceleration_limits(player):
    p = replace(player, target=Point(player.position.x + 40, player.position.y))
    trail = walk(p, 120)
    for before, after in itertools.pairwise(trail):
        assert speed(after.velocity) <= p.max_speed + 1e-9
        dv = Point(after.velocity.x - before.velocity.x, after.velocity.y - before.velocity.y)
        assert speed(dv) <= p.acceleration * DT + 1e-9
    assert max(speed(t.velocity) for t in trail) == pytest.approx(p.max_speed)


def test_reverses_without_exceeding_acceleration(player):
    # running full speed in +x, target 10 ft behind: must brake, turn around and arrive
    p = replace(player, velocity=Point(player.max_speed, 0.0),
                target=Point(player.position.x - 10, player.position.y))
    trail = walk(p, 200)
    for before, after in itertools.pairwise(trail):
        dv = Point(after.velocity.x - before.velocity.x, after.velocity.y - before.velocity.y)
        assert speed(dv) <= p.acceleration * DT + 1e-9
    assert trail[-1].position == p.target


def test_stays_in_bounds(player):
    p = replace(player, target=Point(-20.0, court.WIDTH + 20.0))
    for t in walk(p, 200):
        assert 0.0 <= t.position.x <= court.LENGTH
        assert 0.0 <= t.position.y <= court.WIDTH
