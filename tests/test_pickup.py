from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.sim.commands import SetPickup
from rogue_ball.sim.defense import man_targets
from rogue_ball.sim.events import CommandRejected, PickupSet
from rogue_ball.sim.pickup import PICKUP_DEPTH, apply_pickup_call, pickups_text
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, Pickup, Team


def _out(state, man_id, feet):
    """`man_id` moved straight out from the rim to `feet` from it."""
    rim = state.basket
    sign = 1.0 if rim.x < 47.0 else -1.0
    spot = Point(rim.x + sign * feet, rim.y)
    return replace(state, players=tuple(replace(p, position=spot, target=spot)
                                        if p.id == man_id else p for p in state.players))


def _target(state, defender_id):
    return man_targets(state, (state.player(defender_id),))[defender_id]


def test_a_man_far_out_is_met_at_the_arc_by_default():
    """User report (eyes.jsonl): the ball's defender met it 3.4 ft off wherever it was,
    37 ft out with the ball 40-45 ft out. By default he waits a step outside the arc.
    (Spec change, move.jsonl: this held off the ball too; there he now waits inside it,
    `test_off_the_ball_a_man_far_out_is_waited_for_inside_his_pickup_point`.)"""
    state = _out(five_out_vs_man(), "home-1", 38.0)
    assert _target(state, "away-1").distance_to(state.basket) == pytest.approx(
        PICKUP_DEPTH[Pickup.ARC])


def test_off_the_ball_a_man_far_out_is_waited_for_inside_his_pickup_point():
    """User log move.jsonl tick 6754: the ball 44 ft out, the other four 60-73 ft out, and
    all five defenders on one line 28 ft out, to be beaten together. Only the ball's
    defender meets his man at the pickup point; the others wait deeper, the deeper the
    farther their men have to come."""
    state = _out(five_out_vs_man(), "home-1", 40.0)
    for man, feet in (("home-2", 32.0), ("home-3", 40.0), ("home-4", 70.0)):
        state = _out(state, man, feet)
    rim = state.basket
    on_ball = _target(state, "away-1").distance_to(rim)
    depths = [_target(state, f"away-{n}").distance_to(rim) for n in (2, 3, 4)]
    assert on_ball == pytest.approx(PICKUP_DEPTH[Pickup.ARC])
    assert on_ball - 2.0 > depths[0] > depths[1] > depths[2]
    assert depths[2] < on_ball - 8.0


def test_a_dangerous_man_called_up_is_met_at_half_court():
    state = _out(five_out_vs_man(), "home-1", 38.0)
    state, event = apply_pickup_call(state, SetPickup(Team.AWAY, 1, Pickup.HALF))
    assert event == PickupSet(state.tick, "away", 1, "half court")
    out = _target(state, "away-1").distance_to(state.basket)
    assert PICKUP_DEPTH[Pickup.ARC] + 4.0 < out < 38.0  # up on him, goal side
    assert _target(state, "away-2").distance_to(state.basket) <= PICKUP_DEPTH[Pickup.ARC]


def test_a_denied_man_with_the_ball_is_met_at_his_pickup_point():
    """User log pickup.jsonl: a deny on away-1 had his defender meet him with the ball a
    median 53 ft out. A deny keeps him from getting the ball; once he has it his defender
    waits at his pickup point like anyone's. Off the ball the deny still plays him out."""
    state = _out(five_out_vs_man(), "home-1", 38.0)
    denied = replace(state, calls=state.calls.set_deny(Team.AWAY, 1))
    assert isinstance(state.ball, BallHeld) and state.ball.holder == "home-1"
    assert _target(denied, "away-1").distance_to(state.basket) <= PICKUP_DEPTH[Pickup.ARC] + 1e-9
    off = _out(state, "home-2", 38.0)
    off_denied = replace(off, calls=off.calls.set_deny(Team.AWAY, 2))
    assert _target(off_denied, "away-2").distance_to(off.basket) > PICKUP_DEPTH[Pickup.ARC] + 4.0


def test_a_man_inside_his_pickup_point_is_guarded_as_before():
    state = five_out_vs_man()
    called, _ = apply_pickup_call(state, SetPickup(Team.AWAY, 1, Pickup.HALF))
    assert _target(state, "away-1") == _target(called, "away-1")


def test_a_pickup_is_called_on_one_of_their_five():
    state = five_out_vs_man()
    _, event = apply_pickup_call(state, SetPickup(Team.AWAY, 6, Pickup.HIGH))
    assert isinstance(event, CommandRejected)


def test_pickups_text_names_the_men_picked_up_off_the_arc():
    assert pickups_text((Pickup.ARC,) * 5) == "at the arc"
    assert pickups_text((Pickup.ARC, Pickup.HIGH, Pickup.ARC, Pickup.ARC, Pickup.HALF)) \
        == "2 high, 5 half court"


def test_a_pickup_call_is_logged_described_and_replayed():
    from rogue_ball.playbyplay import describe
    from rogue_ball.replay import CALLS
    from rogue_ball.sim.events import to_record

    cmd = SetPickup(Team.AWAY, 3, Pickup.HIGH)
    _, event = apply_pickup_call(five_out_vs_man(), cmd)
    record = to_record(event)
    assert describe(event).endswith("away defense: pick up 3 high")
    assert CALLS[record["kind"]](Team(record["team"]), record) == cmd
