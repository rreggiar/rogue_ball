import random
from dataclasses import replace

import pytest

from rogue_ball import court
from rogue_ball.sim.alignments import ALIGNMENTS, DEFAULT_ALIGNMENT, hand
from rogue_ball.sim.commands import CallPlay, SetAlignment
from rogue_ball.sim.events import AlignmentSet, CommandRejected
from rogue_ball.sim.plays import load_playbook, parse_play
from rogue_ball.sim.possession import change_possession, spot_for
from rogue_ball.sim.setup import BASKETS, five_out_vs_man, spot_from_rim
from rogue_ball.sim.state import Team
from rogue_ball.sim.step import TICK_HZ, step


def call(state, *commands):
    result = step(state, list(commands), random.Random(0))
    return result.state, list(result.events)


@pytest.mark.parametrize("name", list(ALIGNMENTS))
def test_every_alignment_puts_five_players_on_distinct_spots_inside_the_frontcourt(name):
    spots = [spot_from_rim(BASKETS[Team.HOME], d, a) for d, a in ALIGNMENTS[name]]
    assert len(spots) == 5
    for i, s in enumerate(spots):
        assert 0 < s.x < court.HALF_LENGTH and 0 < s.y < court.WIDTH, (name, i + 1, s)
        assert all(s.distance_to(o) > 3.0 for o in spots[i + 1:]), (name, i + 1)


def test_teams_start_in_five_out():
    state = five_out_vs_man(Team.HOME)
    assert state.alignment[Team.HOME] == state.alignment[Team.AWAY] == DEFAULT_ALIGNMENT
    assert all(p.target == spot_for(state, p) for p in state.team(Team.HOME))


def test_setting_an_alignment_sends_the_free_offense_to_its_spots_but_not_the_handler():
    state = five_out_vs_man(Team.HOME)
    state, events = call(state, SetAlignment(Team.HOME, "horns"))
    assert AlignmentSet(state.tick, "home", "horns") in events
    assert state.alignment[Team.HOME] == "horns"
    four, five, handler = (state.player(f"home-{s}") for s in (4, 5, 1))
    elbow_l, elbow_r = ALIGNMENTS["horns"][3], ALIGNMENTS["horns"][4]
    assert four.target == spot_from_rim(state.basket, *elbow_l)
    assert five.target == spot_from_rim(state.basket, *elbow_r)
    assert handler.target.distance_to(handler.position) < 1.0  # he keeps the ball where he is


def test_a_called_alignment_forms_even_when_its_men_stand_in_the_corners():
    """User log overnight.jsonl, tick 70: from five out (4 and 5 in the corners) the user
    called horns. The corner hold kept the 4 and 5 in the corners and the 3 joined the 5
    in his: the set never formed. A called alignment is a job till each man gets there."""
    state = replace(five_out_vs_man(Team.HOME), transition=False,  # the half court
                    tick=19)  # the call comes just before the corner men look up
    state, _ = call(state, SetAlignment(Team.HOME, "horns"))
    rng = random.Random(0)
    for _ in range(8 * TICK_HZ):
        state = step(state, [], rng).state
    for p in state.team(Team.HOME)[1:]:
        assert p.position.distance_to(spot_for(state, p)) < 3.0, p.id
    spots = [p.position for p in state.team(Team.HOME)]
    assert all(a.distance_to(b) > 3.0 for i, a in enumerate(spots) for b in spots[i + 1:])


def test_an_unknown_alignment_is_rejected_and_changes_nothing():
    state = five_out_vs_man(Team.HOME)
    after, events = call(state, SetAlignment(Team.HOME, "triangle"))
    assert any(isinstance(e, CommandRejected) for e in events)
    assert after.alignment == state.alignment


def test_a_play_runs_out_of_the_alignment_without_changing_it():
    state = five_out_vs_man(Team.HOME)
    state, _ = call(state, SetAlignment(Team.HOME, "horns"))
    pnr = load_playbook()["high pick and roll"]
    state, _ = call(state, CallPlay(Team.HOME, pnr, ("home-5",)))
    assert state.play is not None
    assert state.alignment[Team.HOME] == "horns"


def test_a_call_during_a_play_waits_and_moves_nobody():
    state = five_out_vs_man(Team.HOME)
    pnr = load_playbook()["high pick and roll"]
    state, _ = call(state, CallPlay(Team.HOME, pnr, ("home-5",)))
    targets = {p.id: p.target for p in state.team(Team.HOME)}
    state, _ = call(state, SetAlignment(Team.HOME, "one four low"))
    assert state.alignment[Team.HOME] == "one four low"
    corner = spot_from_rim(state.basket, *ALIGNMENTS["one four low"][1])
    assert state.player("home-2").target != corner
    assert targets["home-2"] == state.player("home-2").target


def test_the_defense_can_set_its_next_alignment_and_takes_it_on_the_change_of_possession():
    state = five_out_vs_man(Team.HOME)
    state, _ = call(state, SetAlignment(Team.AWAY, "one four high"))
    state = change_possession(state, Team.AWAY, "away-1")
    elbow = spot_from_rim(BASKETS[Team.AWAY], *ALIGNMENTS["one four high"][4])
    assert state.player("away-5").target == elbow
    assert state.alignment[Team.AWAY] == "one four high"  # lasts until changed


def test_the_alignment_survives_possessions():
    state = five_out_vs_man(Team.HOME)
    state, _ = call(state, SetAlignment(Team.HOME, "overload"))
    state = change_possession(state, Team.AWAY, "away-1")
    state = change_possession(state, Team.HOME, "home-1")
    assert state.alignment[Team.HOME] == "overload"
    block = spot_from_rim(BASKETS[Team.HOME], *ALIGNMENTS["overload"][4])
    assert state.player("home-5").target == block


def test_a_left_set_mirrors_its_right_set_and_only_strong_side_sets_get_one():
    assert ALIGNMENTS["overload left"] == tuple((d, -a) for d, a in ALIGNMENTS["overload"])
    assert "five out left" not in ALIGNMENTS and "horns left" not in ALIGNMENTS
    assert hand("overload left") == -1 and hand("overload") == hand("five out") == 1


@pytest.mark.parametrize("team", list(Team))
def test_a_right_set_stands_on_the_attackers_right_at_either_end(team):
    rim = BASKETS[team]
    toward_center = 1.0 if rim.x < court.HALF_LENGTH else -1.0
    # facing the rim, the attacker's right is +y at the left rim and -y at the right one
    for name in ("overload", "overload left"):
        block = spot_from_rim(rim, *ALIGNMENTS[name][4])
        assert (block.y - rim.y) * toward_center * hand(name) > 0, (team, name)


@pytest.mark.parametrize(("alignment", "side", "hand_"),
                         [("overload", "right", 1), ("overload left", "left", -1)])
def test_a_play_runs_on_the_hand_of_the_set_it_is_called_from(alignment, side, hand_):
    state = five_out_vs_man(Team.HOME)
    state, _ = call(state, SetAlignment(Team.HOME, alignment))
    spain = load_playbook()["spain pick and roll"]
    state, _ = call(state, CallPlay(Team.HOME, spain, ("home-5", "home-2")))
    assert state.play.hand == hand_
    assert state.player("home-5").screen_side == side
    distance, angle = spain.steps[0].actions[1].to
    assert state.player("home-2").target == spot_from_rim(state.basket, distance, hand_ * angle)


@pytest.mark.parametrize("alignment", ["overload", "overload left"])
def test_a_slot_spot_in_a_play_is_where_that_slot_stands_in_the_set(alignment):
    to_corner = parse_play({"name": "t", "steps": [{"trigger": "start", "actions": [
        {"do": "move", "role": 2, "to": {"slot": 3}}]}]}, "t.toml")
    state = five_out_vs_man(Team.HOME)
    state, _ = call(state, SetAlignment(Team.HOME, alignment))
    state, _ = call(state, CallPlay(Team.HOME, to_corner))
    corner = spot_from_rim(state.basket, *ALIGNMENTS[alignment][2])
    assert state.player("home-2").target == corner


def test_every_perimeter_spot_is_behind_the_arc():
    """Spec (user playtest, 2026-12-16): spacers at the wing spots stood at 22.5 ft, inside
    the arc, so a kick-out to them was a long two and the computer kept driving instead."""
    from rogue_ball import court
    from rogue_ball.court import Point
    from rogue_ball.sim import alignments as A
    from rogue_ball.sim.setup import spot_from_rim
    rim = Point(88.75, 25.0)
    for name in ("TOP", "SLOT_R", "SLOT_L", "WING_R", "WING_L", "FT_EXT_R", "FT_EXT_L",
                 "DEEP_WING_R", "DEEP_WING_L", "CORNER_R", "CORNER_L"):
        assert court.is_three_point(spot_from_rim(rim, *getattr(A, name)), rim), name
