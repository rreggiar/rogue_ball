import pytest

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.render.camera import Camera, look_at
from rogue_ball.render.iso import IsoProjection
from rogue_ball.sim.inbound import dead_ball
from rogue_ball.sim.possession import change_possession
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Team, ball_position

WINDOW = (1280, 720)


def test_centred_on_puts_the_point_at_the_window_centre():
    proj = IsoProjection.centred_on(Point(20.0, 10.0), 12.0, *WINDOW)
    assert proj.to_screen(Point(20.0, 10.0)) == pytest.approx((640.0, 360.0))


def test_camera_looks_between_the_ball_and_the_attacked_rim():
    state = five_out_vs_man()
    target, ball = look_at(state), ball_position(state)
    assert target.distance_to(state.basket) < ball.distance_to(state.basket)
    assert target.distance_to(ball) < ball.distance_to(state.basket)


def test_camera_eases_rather_than_snaps_and_settles():
    start, goal = Point(70.0, 25.0), Point(20.0, 25.0)
    cam = Camera(start).follow(goal, 1 / 60)
    assert start.x > cam.centre.x > goal.x + 40  # moved, but only a little
    for _ in range(180):  # three seconds
        cam = cam.follow(goal, 1 / 60)
    assert cam.centre.distance_to(goal) < 0.1


def test_camera_stays_on_the_court():
    cam = Camera(Point(court.LENGTH / 2, court.WIDTH / 2)).follow(Point(-50.0, 90.0), 10.0)
    assert cam.centre == Point(0.0, court.WIDTH)


def test_the_ball_is_on_screen_after_a_change_of_possession():
    state = change_possession(five_out_vs_man(), Team.AWAY, "away-1")
    proj = Camera(look_at(state)).projection(*WINDOW)
    sx, sy = proj.to_screen(ball_position(state))
    assert 0 <= sx <= WINDOW[0] and 0 <= sy <= WINDOW[1]


def test_camera_stays_on_a_dead_ball_until_it_is_thrown_in():
    state = dead_ball(five_out_vs_man(), 20)
    assert look_at(state) == ball_position(state) == court.LEFT_RIM
