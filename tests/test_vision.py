import math
from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.sim.facing import target_heading
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Team
from rogue_ball.sim.vision import VISION_HALF_ANGLE, half_angle, pistols_heading, sees


def looking_east():
    state = five_out_vs_man()
    return replace(state.player("away-1"), position=Point(40, 25), heading=0.0)


@pytest.mark.parametrize("deg, seen", [(0, True), (74, True), (76, False), (180, False)])
def test_vision_cone(deg, seen):
    p = looking_east()
    a = math.radians(deg)
    assert sees(p, Point(40 + 10 * math.cos(a), 25 + 10 * math.sin(a))) is seen


def at_origin():
    """An average player at (0, 0). Spec change, 2027-01-01 (wider by awareness): pistols
    takes the player, whose awareness sets his cone, not a bare position."""
    return replace(looking_east(), position=Point(0, 0))


def test_pistols_splits_ball_and_man_when_they_fit():
    h = pistols_heading(at_origin(), ball=Point(10, 0), man=Point(0, 10))  # 90 deg apart
    assert h == pytest.approx(math.radians(45))


def test_pistols_gives_up_when_too_far_apart():
    assert pistols_heading(at_origin(), ball=Point(10, 0), man=Point(-10, 1)) is None
    assert 2 * VISION_HALF_ANGLE < math.pi  # the case above is beyond the cone


def test_an_aware_player_sees_wider():
    """75 deg either side for an average player; awareness widens it, never to 90."""
    p = looking_east()
    a = math.radians(80)
    off = Point(40 + 10 * math.cos(a), 25 + 10 * math.sin(a))
    aware = replace(p, profile=replace(p.profile, awareness=0.8))
    assert half_angle(p) == pytest.approx(VISION_HALF_ANGLE)
    assert not sees(p, off) and sees(aware, off)
    assert half_angle(replace(p, profile=replace(p.profile, awareness=1.0))) < math.pi / 2


def test_defender_facing_policy():
    state = five_out_vs_man()
    on_ball = state.player("away-1")
    man = state.player("home-1").position
    assert target_heading(state, on_ball) == pytest.approx(on_ball.position.angle_to(man))
    helper = state.player("away-4")  # corner defender: sees both ball and man
    th = target_heading(state, helper)
    ball = state.player("home-1").position
    for point in (ball, state.player("home-4").position):
        assert sees(replace(helper, heading=th), point)
    # a man behind the defender, opposite the ball: the defender watches the ball. Spec
    # change (deeper arc spots, 2026-12-28): from the 23.5 ft corner, y + 1 put him 13.32 ft
    # from the rim against the defender's 13.35, nearer it: the threat to the rim (next test)
    behind = replace(state, players=tuple(
        replace(p, position=Point(helper.position.x - 6, helper.position.y + 2))
        if p.id == "home-4" else p for p in state.players))
    assert target_heading(behind, behind.player("away-4")) == pytest.approx(
        helper.position.angle_to(ball))
    assert state.calls[Team.AWAY].value == "man"


def test_a_defender_whose_man_is_nearer_the_rim_watches_him_over_the_ball():
    """Ball behind him, man ahead of him toward the rim (a wing running his lane, a cutter
    already past): he cannot see both and watches the man, the threat to the rim."""
    state = five_out_vs_man()
    d = replace(state.player("away-4"), position=Point(30.0, 25.0))
    man = Point(15.0, 30.0)  # nearer the rim (x 5.25) than he is
    state = replace(state, players=tuple(
        d if p.id == d.id else replace(p, position=man) if p.id == "home-4"
        else replace(p, position=Point(60.0, 20.0)) if p.id == "home-1" else p
        for p in state.players))
    assert target_heading(state, d) == pytest.approx(d.position.angle_to(man))


def test_back_cut_loses_the_ball_watcher_until_he_glances():
    import random

    from rogue_ball.sim.step import step
    from rogue_ball.sim.vision import GLANCE_AFTER_TICKS

    state, rng = five_out_vs_man(), random.Random(0)
    for _ in range(40):
        state = step(state, [], rng).state
    # a cut: there and back (spec change, 2026-12-18: a free man with no route re-aligns to
    # the set on his look). Spec change, 2026-12-26: all the way to the rim, not to (8.25,
    # 28), a cut that ended before an average defender's glance once the helpers it bumped
    # into stopped stepping in and out of the lane (sim/three_seconds.py, `cleared_on`).
    cut = Point(6.75, 25)
    state = replace(state, players=tuple(
        replace(p, target=cut, route=(p.position,)) if p.id == "home-2" else p
        for p in state.players))
    gaps, unseen = [], []
    for _ in range(60):
        state = step(state, [], rng).state
        d, m = state.player("away-2"), state.player("home-2")
        gaps.append(d.position.distance_to(m.position))
        unseen.append(d.unseen_ticks)
    lost = next(i for i, u in enumerate(unseen) if u >= GLANCE_AFTER_TICKS)
    assert max(gaps[:lost + 10]) > 6.0  # the cutter came open while he was lost
    found = next(i for i in range(lost, len(unseen)) if unseen[i] == 0)  # the glance finds him
    assert min(gaps[found:]) < gaps[found]  # and he recovers toward his man


def _back_cut_gap(awareness: float) -> float:
    """How open the wing's back cut gets against a ball-watcher of this awareness."""
    import random

    from rogue_ball.sim.step import step

    state, rng = five_out_vs_man(), random.Random(0)
    state = replace(state, players=tuple(
        replace(p, profile=replace(p.profile, awareness=awareness)) if p.id == "away-2" else p
        for p in state.players))
    for _ in range(40):
        state = step(state, [], rng).state
    # a cut: there and back (spec change, 2026-12-18: a free man with no route re-aligns to
    # the set on his look). Spec change, 2026-12-26: all the way to the rim, not to (8.25,
    # 28), a cut that ended before an average defender's glance once the helpers it bumped
    # into stopped stepping in and out of the lane (sim/three_seconds.py, `cleared_on`).
    cut = Point(6.75, 25)
    state = replace(state, players=tuple(
        replace(p, target=cut, route=(p.position,)) if p.id == "home-2" else p
        for p in state.players))
    gaps = []
    for _ in range(60):
        state = step(state, [], rng).state
        if state.player("home-2").target != cut:  # done waiting: he refills a spot
            break
        gaps.append(state.player("away-2").position.distance_to(state.player("home-2").position))
    return max(gaps)


def test_an_aware_defender_glances_sooner_and_gives_the_cutter_less():
    from rogue_ball.sim.vision import GLANCE_AFTER_TICKS, glance_after

    p = five_out_vs_man().player("away-2")
    assert glance_after(p) == GLANCE_AFTER_TICKS
    assert glance_after(replace(p, profile=replace(p.profile, awareness=1.0))) < GLANCE_AFTER_TICKS
    # spec change (deeper arc spots, 2026-12-28): from 25.5 ft an average (0.5) defender's
    # glance came a tick after the cut ended, so he gave the 0.0 one's 10.9 ft; the middle
    # step is 0.75 (main: 9.2 < 10.3 < 10.9 ft; this branch: 9.9 < 10.5 < 10.9)
    assert _back_cut_gap(1.0) < _back_cut_gap(0.75) < _back_cut_gap(0.0)
