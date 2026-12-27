import json

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.referees import move_crew
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Role
from rogue_ball.sim.step import TICK_HZ
from rogue_ball.snapshot import snapshot


def _ref(state, role):
    return next(r for r in state.crew.refs if r.role is role)


def test_the_crew_takes_the_three_spots_off_the_floor():
    state = five_out_vs_man()
    lead, trail, slot = (_ref(state, r) for r in (Role.LEAD, Role.TRAIL, Role.SLOT))
    assert lead.position.x < 0.0  # behind the baseline the offense attacks
    assert trail.position.y > court.WIDTH and slot.position.y < 0.0  # opposite sidelines
    assert trail.position.x > slot.position.x  # the trail stays behind the ball


def test_refs_run_toward_their_spots_and_watch_the_ball():
    state = five_out_vs_man()
    lead = _ref(state, Role.LEAD)
    moved = replace(state, crew=replace(state.crew, refs=tuple(
        replace(r, position=Point(30.0, 25.0)) if r.role is Role.LEAD else r
        for r in state.crew.refs)))
    after = _ref(move_crew(moved, TICK_HZ), Role.LEAD)
    assert after.position.distance_to(lead.position) < Point(30.0, 25.0).distance_to(lead.position)
    ball = state.player(state.ball.holder).position
    assert abs(after.heading - after.position.angle_to(ball)) < 1e-9


def test_a_change_of_ends_swaps_the_lead_and_the_trail():
    state = five_out_vs_man()
    other_end = replace(state, basket=court.RIGHT_RIM)
    after = move_crew(other_end, TICK_HZ)
    roles = {r.id: r.role for r in after.crew.refs}
    before = {r.id: r.role for r in state.crew.refs}
    assert roles["ref-1"] is Role.TRAIL and before["ref-1"] is Role.LEAD
    assert roles["ref-2"] is Role.LEAD and roles["ref-3"] is Role.SLOT


def test_the_snapshot_carries_the_crew_and_skips_it_without_one():
    state = five_out_vs_man()
    record = json.loads(json.dumps(snapshot(state)))
    assert [row[0] for row in record["refs"]] == ["ref-1", "ref-2", "ref-3"]
    assert "refs" not in snapshot(replace(state, crew=None))
