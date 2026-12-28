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


def test_a_foot_on_the_line_is_out_of_bounds():
    assert not court.out_of_bounds(Point(10.0, 25.0))
    assert not court.out_of_bounds(Point(47.0, court.FOOT + 0.01))
    assert court.out_of_bounds(Point(47.0, court.FOOT))  # his foot is on the sideline
    assert court.out_of_bounds(Point(-1.0, 25.0))  # behind the baseline
    assert court.out_of_bounds(Point(court.LENGTH - 0.2, 25.0))


def test_keep_inside_moves_a_point_in_to_the_margin():
    assert court.keep_inside(Point(-2.0, 60.0), 1.0) == Point(1.0, court.WIDTH - 1.0)
    assert court.keep_inside(Point(30.0, 20.0), 1.0) == Point(30.0, 20.0)


@pytest.mark.parametrize("rim", [LEFT_RIM, RIGHT_RIM])
def test_behind_the_backboard_plane(rim):
    toward_center = 1 if rim is LEFT_RIM else -1
    board = rim.x - 1.25 * toward_center
    assert court.behind_backboard(Point(board - 0.1 * toward_center, 10.0), rim)
    assert not court.behind_backboard(Point(board + 0.1 * toward_center, 25.0), rim)
    assert court.from_baseline(Point(rim.x, 25.0), rim) == pytest.approx(court.RIM_FROM_BASELINE)


@pytest.mark.parametrize("rim", [LEFT_RIM, RIGHT_RIM])
def test_the_paint_runs_from_the_baseline_to_the_free_throw_line(rim):
    toward_center = 1 if rim is LEFT_RIM else -1
    baseline = rim.x - court.RIM_FROM_BASELINE * toward_center

    def at(along: float, across: float) -> Point:
        return Point(baseline + along * toward_center, rim.y + across)

    assert court.in_paint(at(18.9, 7.9), rim)
    assert not court.in_paint(at(19.1, 0.0), rim)  # past the free-throw line
    assert not court.in_paint(at(10.0, -8.1), rim)  # outside the lane line
    assert not court.in_paint(at(10.0, 0.0), LEFT_RIM if rim is RIGHT_RIM else RIGHT_RIM)
