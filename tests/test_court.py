import math

import pytest

from rogue_ball import court
from rogue_ball.court import LEFT_RIM, RIGHT_RIM, Point, is_three_point


def test_rims_are_centred_and_mirrored():
    assert LEFT_RIM == Point(5.25, 25.0)
    assert RIGHT_RIM == Point(88.75, 25.0)


def test_corner_line_meets_arc():
    junction = Point(LEFT_RIM.x + court.CORNER_THREE_ALONG, LEFT_RIM.y + 22.0)
    assert junction.distance_to(LEFT_RIM) == pytest.approx(23.75)


@pytest.mark.parametrize("rim", [LEFT_RIM, RIGHT_RIM])
def test_top_of_arc(rim):
    toward_center = 1 if rim is LEFT_RIM else -1
    assert is_three_point(Point(rim.x + 23.8 * toward_center, rim.y), rim)
    assert not is_three_point(Point(rim.x + 23.7 * toward_center, rim.y), rim)


@pytest.mark.parametrize("side", [1, -1])
def test_corner_three(side):
    assert is_three_point(Point(2.0, 25.0 + side * 22.1), LEFT_RIM)
    assert not is_three_point(Point(2.0, 25.0 + side * 21.9), LEFT_RIM)


def test_point_geometry():
    a, b = Point(0, 0), Point(3, 4)
    assert a.distance_to(b) == 5
    assert Point(0, 0).angle_to(Point(0, 1)) == pytest.approx(math.pi / 2)
