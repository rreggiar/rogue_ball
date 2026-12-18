from rogue_ball.court import Point
from rogue_ball.render.iso import IsoProjection
from rogue_ball.sim.commands import Pass, Steer
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Team
from rogue_ball.steering import STEER_KEYS, queue_steer, steer_command, steer_direction


def test_each_key_moves_the_player_that_way_on_screen():
    iso = IsoProjection.fit(1200, 800)
    want = {"h": (-1, 0), "j": (0, 1), "k": (0, -1), "l": (1, 0)}
    for key, (dx, dy) in STEER_KEYS.items():
        x0, y0 = iso.to_screen(Point(40.0, 25.0))
        x1, y1 = iso.to_screen(Point(40.0 + dx, 25.0 + dy))
        sx, sy = x1 - x0, y1 - y0
        assert (round(sx / max(abs(sx), abs(sy))), round(sy / max(abs(sx), abs(sy)))) == want[key]


def test_opposite_keys_cancel_and_two_keys_go_diagonally():
    assert steer_direction({"h", "l"}) == (0.0, 0.0)
    assert steer_direction({"k", "l"}) == (0.0, 2.0)


def test_control_follows_the_ball_and_letting_go_stops_once():
    state = five_out_vs_man()
    holder = state.ball.holder
    assert steer_command(state, Team.HOME, {"l"}, False) == Steer(holder, 1.0, 1.0)
    assert steer_command(state, Team.HOME, set(), True) == Steer(holder, 0.0, 0.0)
    assert steer_command(state, Team.HOME, set(), False) is None
    assert steer_command(state, Team.AWAY, {"l"}, False) is None


def test_a_tap_released_before_the_sim_steps_still_stops_him():
    go, stop = Steer("home-1", 1.0, 1.0), Steer("home-1", 0.0, 0.0)
    other = Pass("home-1", "home-2")
    pending = queue_steer(queue_steer([other], go), stop)
    assert pending == [other, stop]
    assert queue_steer(pending, None) == pending
