import math

import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.render.iso import IsoProjection

CORNERS = [Point(0, 0), Point(court.LENGTH, 0), Point(0, court.WIDTH),
           Point(court.LENGTH, court.WIDTH)]


@pytest.mark.parametrize("p", CORNERS + [court.LEFT_RIM, Point(31.4, 12.7)])
def test_round_trip(p):
    proj = IsoProjection(scale=7.3, origin_x=11.0, origin_y=200.0)
    back = proj.to_court(*proj.to_screen(p))
    assert back.x == pytest.approx(p.x)
    assert back.y == pytest.approx(p.y)


def test_fit_keeps_court_inside_window():
    width, height, margin = 1280, 720, 20
    proj = IsoProjection.fit(width, height, margin)
    for c in CORNERS:
        sx, sy = proj.to_screen(c)
        assert margin - 1e-6 <= sx <= width - margin + 1e-6
        assert margin - 1e-6 <= sy <= height - margin + 1e-6


def test_fit_centres_court():
    proj = IsoProjection.fit(1280, 720)
    sx, sy = proj.to_screen(Point(court.LENGTH / 2, court.WIDTH / 2))
    assert (sx, sy) == pytest.approx((640, 360))


def test_near_sideline_is_below_far_sideline():
    proj = IsoProjection.fit(1280, 720)
    _, near = proj.to_screen(Point(47, 0))
    _, far = proj.to_screen(Point(47, 50))
    assert near > far


def test_height_goes_straight_up_the_screen():
    proj = IsoProjection(scale=10.0, origin_x=0.0, origin_y=500.0)
    floor, raised = proj.to_screen(court.LEFT_RIM), proj.to_screen(court.LEFT_RIM, 10.0)
    assert raised[0] == pytest.approx(floor[0])
    assert raised[1] == pytest.approx(floor[1] - 100.0)


def test_a_box_shows_the_faces_nearest_the_viewer_and_its_top():
    from rogue_ball.render.iso import box_faces

    proj = IsoProjection(10.0, 0.0, 0.0)
    faces = box_faces(0.0, 2.0, 0.0, 2.0, 0.0, 1.0)
    centre_y = proj.to_screen(Point(1.0, 1.0))[1]
    for name in ("side", "end"):
        corners = faces[name]
        mid = Point(sum(p.x for p, _ in corners) / 4, sum(p.y for p, _ in corners) / 4)
        assert proj.to_screen(mid)[1] > centre_y  # nearer the viewer than the box's middle
    assert all(z == 1.0 for _, z in faces["top"])


def test_a_sphere_is_drawn_as_wide_as_a_floor_circle_of_its_radius():
    """The ball against the rim keeps its true 9.4 : 18 in ratio on screen: a floor circle's
    widest screen extent is sqrt(2) x radius x scale, and so is the sphere's."""
    proj = IsoProjection(scale=10.0, origin_x=0.0, origin_y=0.0)
    rim = 0.75
    rim_half_width = max(proj.to_screen(Point(rim * math.cos(a / 100), rim * math.sin(a / 100)))[0]
                         for a in range(629))
    ball = proj.sphere_radius(0.39)
    assert ball / rim_half_width == pytest.approx(0.39 / 0.75, rel=1e-3)
