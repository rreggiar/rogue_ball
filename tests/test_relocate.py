"""Relocating behind the help: drift and dive (sim/relocate.py)."""

import random
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.input import DEFAULT_KEYMAP, SendRelocate, action_to_command
from rogue_ball.sim.autopilot import off_ball
from rogue_ball.sim.commands import Relocate
from rogue_ball.sim.help import reaction_ticks
from rogue_ball.sim.relocate import relocation_spot
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Helping, Team
from rogue_ball.sim.step import TICK_HZ, step


def _helped(driver_at: Point, helper: str, moved: dict[str, Point] | None = None,
            helped_at: int = 0):
    """home-1 driving at `driver_at`; `helper` has left his man to help at `helped_at`."""
    at = {"home-1": driver_at, **(moved or {})}
    state = five_out_vs_man()
    state = replace(state, players=tuple(
        replace(p, position=at[p.id], target=at[p.id]) if p.id in at else p
        for p in state.players))
    return replace(state, helping=Helping("home-1", helped_at, helper, helped_at))


def test_a_wing_drifts_toward_the_corner_behind_a_drive_down_the_middle():
    state = _helped(Point(15.0, 25.0), "away-2")
    wing = state.player("home-2")
    spot = relocation_spot(state, wing, state.player("home-1"))
    rim = state.basket
    assert spot is not None
    assert abs(spot.distance_to(rim) - wing.position.distance_to(rim)) < 0.5  # on the arc
    assert spot.y > wing.position.y and spot.x < wing.position.x  # down toward the corner


def test_a_corner_man_lifts_behind_a_baseline_drive_and_holds_behind_a_middle_one():
    corner = five_out_vs_man().player("home-4")
    baseline = _helped(Point(8.0, 38.0), "away-4")
    lifted = relocation_spot(baseline, corner, baseline.player("home-1"))
    assert lifted is not None and lifted.x > corner.position.x
    middle = _helped(Point(15.0, 25.0), "away-4")
    assert relocation_spot(middle, middle.player("home-4"), middle.player("home-1")) is None


def test_a_big_inside_dives_to_the_dunker_spot_away_from_the_drive():
    state = _helped(Point(15.0, 30.0), "away-5", {"home-5": Point(14.0, 18.0)})
    spot = relocation_spot(state, state.player("home-5"), state.player("home-1"))
    rim = state.basket
    assert spot is not None
    assert spot.y < rim.y - 8.0 and abs(spot.x - rim.x) <= 1.5  # baseline, far side


def test_relocate_sends_him_and_is_rejected_unless_his_man_helped():
    state = _helped(Point(15.0, 25.0), "away-2")
    result = step(state, [Relocate("home-2")], random.Random(0))
    assert [e.kind for e in result.events if e.kind == "Relocated"] == ["Relocated"]
    assert result.state.player("home-2").sent
    other = step(state, [Relocate("home-3")], random.Random(0))
    assert any(e.kind == "CommandRejected" for e in other.events)


def test_the_autopilot_relocates_his_man_a_reaction_time_after_the_help():
    state = _helped(Point(15.0, 25.0), "away-2")
    wing = state.player("home-2")
    at = replace(state, tick=reaction_ticks(wing, TICK_HZ))
    assert off_ball(at, Team.HOME) == [Relocate("home-2")]
    assert off_ball(replace(at, tick=at.tick + 1), Team.HOME) == []


def test_shift_and_a_cut_key_relocates_that_man():
    state = five_out_vs_man()
    assert DEFAULT_KEYMAP["W"] == SendRelocate(2)
    assert action_to_command(state, SendRelocate(2), Team.HOME) == Relocate("home-2")
