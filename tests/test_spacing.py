"""Keeping the floor spaced (sim/spacing.py): free men keep re-aligning to the set."""

import random
from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.driving import steer_target
from rogue_ball.sim.plays import load_playbook
from rogue_ball.sim.possession import slot_spot
from rogue_ball.sim.setup import five_out_vs_man, spot_from_rim
from rogue_ball.sim.spacing import keep_spacing, looks_up, still_cast
from rogue_ball.sim.state import RunningPlay, Team
from rogue_ball.sim.step import TICK_HZ

# five out: 1 top (ball), 2 right wing, 3 left wing, 4 right corner, 5 left corner


def _floor(**changes):
    """Five out, everyone on his spot and sharp (no misreads), with `changes` per player id."""
    state = five_out_vs_man()
    return replace(state, transition=False, tick=0, players=tuple(
        replace(p, profile=replace(p.profile, awareness=1.0), **changes.get(p.id, {}))
        for p in state.players))


def _spot(state, slot):
    return slot_spot(state, Team.HOME, slot)


def test_a_free_man_headed_off_the_set_re_aligns_on_his_look():
    """Spec (user, 2026-12-18): free men re-align on every look, not once arrived. The 4,
    with no job, wanders toward the rim: he goes back to his corner."""
    state = _floor()
    moved = keep_spacing(_floor(**{"home-4": {"target": state.basket}}), random.Random(0),
                         TICK_HZ)
    assert moved.player("home-4").target == _spot(state, 4)


def test_a_free_man_headed_for_a_taken_spot_re_reads():
    """The 2 heads for the right corner while the 4 stands on it: he takes the open wing."""
    state = _floor()
    state = keep_spacing(_floor(**{"home-2": {"target": _spot(state, 4)}}), random.Random(0),
                         TICK_HZ)
    assert state.player("home-2").target == _spot(state, 2)
    assert state.player("home-4").target == _spot(state, 4)


def test_a_free_man_steps_out_of_the_actions_lane():
    """The corner runs out through the right wing: the wing drifts to the corner he left."""
    state = _floor()
    rim = state.basket
    cut = {"target": spot_from_rim(rim, 12.0, 45.0), "route": (spot_from_rim(rim, 36.0, 45.0),)}
    state = keep_spacing(_floor(**{"home-4": cut}), random.Random(0), TICK_HZ)
    assert state.player("home-2").target == _spot(state, 4)
    assert state.player("home-3").target == _spot(state, 3)  # out of the lane: he stays


def test_a_free_man_re_aligns_to_his_own_side_rather_than_cross_the_ball():
    """User, 2026-12-21: players re-align away from the action. The 3 has drifted behind the
    handler's right shoulder and the 4 cuts, so the left wing (across the ball, nearer) and
    the right corner (his side, farther) are open: he takes the corner."""
    state = _floor()
    drifted = {"position": Point(34.0, 30.0), "target": _spot(state, 3)}
    cut = {"target": state.basket, "sent": True}
    state = keep_spacing(_floor(**{"home-3": drifted, "home-4": cut}), random.Random(0), TICK_HZ)
    assert state.player("home-3").target == _spot(state, 4)


def test_a_free_man_who_must_cross_the_ball_goes_round_its_back():
    """User, 2026-12-21: no running into the handler. The 3 is behind the handler's right
    shoulder and his left wing is the only open spot: he goes behind the ball (away from
    the rim) first, then on to it."""
    state = _floor()
    drifted = {"position": Point(34.0, 30.0), "target": _spot(state, 3)}
    state = keep_spacing(_floor(**{"home-3": drifted}), random.Random(0), TICK_HZ)
    three, ball = state.player("home-3"), state.player("home-1").position
    assert three.route == (_spot(state, 3),)
    assert three.target.distance_to(state.basket) > ball.distance_to(state.basket)
    assert three.target.distance_to(ball) > 3.0


def test_a_man_a_play_sends_across_the_ball_goes_round_its_back():
    """Coordinator, 2026-12-21: play runs into the handler were the biggest group of walks
    through him. The 3 is sent (a play's move) from behind the handler's right shoulder to
    the left wing: he still goes there, behind the ball first."""
    state = _floor()
    sent = {"position": Point(34.0, 30.0), "target": _spot(state, 3), "sent": True}
    state = keep_spacing(_floor(**{"home-3": sent}), random.Random(0), TICK_HZ)
    three, ball = state.player("home-3"), state.player("home-1").position
    assert three.route == (_spot(state, 3),)
    assert three.target.distance_to(state.basket) > ball.distance_to(state.basket)


def _steered_at_right_corner(at):
    """The handler at `at`, steered toward the right corner: his target runs to the line."""
    rim = _floor().basket
    return {"position": at, "target": steer_target(at, -1.0, 1.0, rim)}


def test_the_corner_holds_while_the_ball_is_only_pointed_at_it():
    """Coordinator, 2026-12-21 (user: "corner man too eager to rotate when he needed to
    stay there to get the pass and shoot"): the corners empty last. The 2 leaves the right
    wing on a job and the handler, at the top, is steered toward the right corner: the
    corner man stays for the kick-out; nobody lifts him to the wing."""
    state = _floor()
    job = {"target": state.basket, "sent": True}
    handler = _steered_at_right_corner(_spot(state, 1))
    state = keep_spacing(_floor(**{"home-1": handler, "home-2": job}), random.Random(0),
                         TICK_HZ)
    assert state.player("home-4").target == _spot(state, 4)


def test_the_corner_man_lifts_when_the_drive_comes_at_him():
    """A read still moves him: the handler is driving at his corner from 10 ft. He gets out
    of the lane, to the wing the 2 left."""
    state = _floor()
    job = {"target": state.basket, "sent": True}
    corner = _spot(state, 4)
    handler = _steered_at_right_corner(Point(corner.x + 7.0, corner.y - 7.0))
    state = keep_spacing(_floor(**{"home-1": handler, "home-2": job}), random.Random(0),
                         TICK_HZ)
    assert state.player("home-4").target != corner


def test_the_man_in_the_corner_holds_it_rather_than_swap_with_a_teammate():
    """Coordinator, 2026-12-21: the corners empty last. Off a break the 5 has run to the
    left corner and the 3 to the paint, each headed for the other's spot: the 5 stays in
    the corner and the 3 takes the wing, rather than the two crossing."""
    state = _floor()
    corner, wing = _spot(state, 5), _spot(state, 3)
    state = keep_spacing(_floor(**{"home-5": {"position": corner, "target": wing},
                                   "home-3": {"position": Point(10.0, 20.0), "target": corner}}),
                         random.Random(0), TICK_HZ)
    assert (state.player("home-5").target, state.player("home-3").target) == (corner, wing)


def test_a_man_passing_a_corner_a_teammate_stands_in_does_not_hold_it():
    """User log overnight.jsonl, tick 110: the 3 walked past the left corner the 5 stood
    in, on a tick the 5 was not looking, and held it too: two men in one corner. A corner
    is held only by the man nearest it."""
    state = _floor()
    corner, wing = _spot(state, 5), _spot(state, 3)
    state = _floor(**{"home-5": {"position": corner, "target": corner},
                      "home-3": {"position": Point(corner.x + 2.0, corner.y + 4.0),
                                 "target": wing}})
    state = replace(state, players=tuple(  # the 5 is slow to look up
        replace(p, profile=replace(p.profile, awareness=0.0)) if p.id == "home-5" else p
        for p in state.players))
    tick = next(t for t in range(1, 200)
                if looks_up(state.player("home-3"), t, TICK_HZ)
                and not looks_up(state.player("home-5"), t, TICK_HZ))
    state = replace(state, tick=tick)
    state = keep_spacing(state, random.Random(0), TICK_HZ)
    assert state.player("home-3").target != corner
    assert state.player("home-5").target == corner


def test_a_careless_man_sometimes_clogs_the_spot_a_teammate_is_sent_to():
    """The 5 is sent to the right corner; its man should rotate to the left corner the 5
    left. A sharp one always does; a careless one sometimes stays and clogs it."""
    def stays(awareness, seed):
        state = _floor()
        sent = {"target": _spot(state, 4), "sent": True}
        state = _floor(**{"home-5": sent})
        state = replace(state, players=tuple(
            replace(p, profile=replace(p.profile, awareness=awareness)) if p.id == "home-4" else p
            for p in state.players))
        state = keep_spacing(state, random.Random(seed), TICK_HZ)
        assert state.player("home-4").target in (_spot(state, 4), _spot(state, 5))
        return state.player("home-4").target == _spot(state, 4)

    assert not any(stays(1.0, seed) for seed in range(40))
    assert 0 < sum(stays(0.0, seed) for seed in range(40)) < 40


def test_a_receiver_holds_for_the_catch_till_the_play_ends():
    """Coordinator, 2026-12-18: the floppy cutter, once his use_screen step has fired, and the
    hand-off receiver stay in the play (no refill to a slot before the ball finds him)."""
    book = load_playbook()
    state = _floor()
    cast = ("home-1", "home-2", "home-3", "home-4", "home-5")
    floppy = replace(state, play=RunningPlay(book["floppy"], 3, state.tick, cast))
    assert "home-2" in still_cast(floppy)
    handoff = book["wing hand-off"]
    done = replace(state, play=RunningPlay(handoff, len(handoff.steps), state.tick, cast))
    assert {cast[r - 1] for r in handoff.receiver_roles} <= still_cast(done)


def test_a_ball_screener_still_on_his_way_up_is_no_part_of_the_balls_action():
    """User, 2026-12-29 (Spain, tick 3950 of their log): the 5 is called up from the paint to
    screen for the ball, and the back screener is sent from under him to a spot beside the
    lane. The 5, not yet at the ball, counted as the ball's action, so that short walk past
    him sent the back screener round the back of the handler, 30 feet out. He walks
    straight there."""
    state = _floor()
    rim = state.basket
    beside = spot_from_rim(rim, 12.0, 55.0)
    screener = {"position": spot_from_rim(rim, 12.8, 55.0), "screen_for": "home-1",
                "screen_set": False}
    sent = {"position": spot_from_rim(rim, 6.0, 47.0), "target": beside, "sent": True}
    state = keep_spacing(_floor(**{"home-2": screener, "home-4": sent}), random.Random(0), TICK_HZ)
    walker = state.player("home-4")
    assert walker.target == beside and walker.route == ()
