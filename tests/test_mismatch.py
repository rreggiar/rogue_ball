from dataclasses import replace

from rogue_ball.sim.mismatch import crossed
from rogue_ball.sim.setup import five_out_vs_man


def sized(player_id, height_in, speed=16.0):
    p = five_out_vs_man().player(player_id)
    return replace(p, body=replace(p.body, height_in=height_in), max_speed=speed)


def test_a_big_on_a_guard_is_crossed_with_a_wing_on_a_forward_even_at_equal_speed():
    big, guard = sized("away-5", 84.0), sized("home-1", 76.0)
    wing, forward = sized("away-3", 80.0), sized("home-4", 82.0)
    assert crossed(big, guard, wing, forward)


def test_size_order_is_not_crossed():
    big, guard = sized("away-5", 84.0), sized("home-1", 76.0)
    wing, forward = sized("away-3", 80.0), sized("home-4", 82.0)
    assert not crossed(big, forward, wing, guard)
