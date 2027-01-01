import random
from dataclasses import replace

import pytest

from rogue_ball.command_menu import OpenMenu, panel, plays_menu, press
from rogue_ball.court import Point
from rogue_ball.input import DEFAULT_PLAYBOOK, PassTo, RunPlay, action_to_command
from rogue_ball.sim.commands import CallPlay, Drive, HandOff, Pass, SetCoverage, Steer
from rogue_ball.sim.handoff import (
    OVER,
    REACH,
    bobble_chance,
    exchange,
    request_handoff,
    start_handoff,
    take_side,
)
from rogue_ball.sim.plays import PlayError, load_playbook, parse_play
from rogue_ball.sim.profile import Profile
from rogue_ball.sim.screens import blocks
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, Coverage, Team
from rogue_ball.sim.step import step

DHO = load_playbook()["wing hand-off"]


def _with(state, pid, **changes):
    return replace(state, players=tuple(replace(p, **changes) if p.id == pid else p
                                        for p in state.players))


def _run(state, rng, ticks, first=(), on=None):
    """Step `ticks` ticks; `on(event)` may return commands for the next tick."""
    events, commands = [], list(first)
    for _ in range(ticks):
        result = step(state, commands, rng)
        state, commands = result.state, []
        events.extend(result.events)
        for e in result.events:
            commands.extend(on(e) if on else [])
    return state, events


def _hand_off_when_sent(e):
    return [HandOff("home-1", "home-2")] if e.kind == "PlayStepped" and e.step == 1 else []


def test_wing_hand_off_runs_with_the_callers_hand_off():
    _, events = _run(five_out_vs_man(), random.Random(0), 120,
                     [CallPlay(Team.HOME, DHO)], _hand_off_when_sent)
    kinds = [e.kind for e in events]
    assert "HandedOff" in kinds and "PlayEnded" in kinds
    handed = kinds.index("HandedOff")
    assert kinds.index("PlayEnded") > handed
    screened = [e for e in events[handed:] if e.kind == "Screened"]
    assert [(e.defender, e.screener) for e in screened][:1] == [("away-2", "home-1")]


def test_without_the_call_the_receiver_runs_by_and_the_giver_keeps_it():
    state, events = _run(five_out_vs_man(), random.Random(0), 140, [CallPlay(Team.HOME, DHO)])
    kinds = [e.kind for e in events]
    assert "HandedOff" not in kinds and "PlayBroken" in kinds
    assert state.ball.holder == "home-1"
    assert state.player("home-2").handoff_from is None


def test_a_hand_off_waits_for_the_receiver_coming_for_it():
    state = five_out_vs_man()
    far = HandOff("home-1", "home-2")
    _, rejected = request_handoff(state, far)
    assert rejected.reason == "receiver is not coming for it"
    state = start_handoff(state, "home-1", "home-2")
    state, event = request_handoff(state, far)
    assert event is None and state.ball.handoff_to == "home-2"
    state, events = exchange(state, random.Random(0))
    assert events == [] and state.ball.holder == "home-1"  # not in reach yet


def test_driving_calls_off_a_waiting_hand_off():
    state = start_handoff(five_out_vs_man(), "home-1", "home-2")
    state, _ = request_handoff(state, HandOff("home-1", "home-2"))
    result = step(state, [Drive("home-1")], random.Random(0))
    assert result.state.ball.handoff_to is None


AVERAGE = Profile()


def _in_reach(giver_profile=AVERAGE, receiver_profile=AVERAGE):
    """home-2 beside home-1, the ball waiting to be handed over; defenders far off."""
    state = five_out_vs_man()
    at = state.player("home-1").position
    state = _with(state, "home-1", profile=giver_profile)
    state = _with(state, "home-2", position=Point(at.x + REACH - 1.0, at.y),
                  handoff_from="home-1", profile=receiver_profile)
    for d in state.team(Team.AWAY):
        state = _with(state, d.id, position=Point(d.position.x, d.position.y + 30.0))
    return replace(state, ball=BallHeld("home-1", handoff_to="home-2"))


def test_a_clean_exchange_is_a_catch_and_the_giver_screens():
    state, events = exchange(_in_reach(), random.Random(1))
    assert [e.kind for e in events] == ["HandedOff"]
    assert state.ball == BallHeld("home-2", caught=state.tick)
    giver = state.player("home-1")
    assert (giver.screen_for, giver.screen_side, giver.screen_set) == ("home-2", "behind", True)


def test_skill_sets_the_bobble():
    good, poor = Profile(passing=0.9, hands=0.9), Profile(passing=0.1, hands=0.1)
    state = _in_reach()
    g, r = state.player("home-1"), state.player("home-2")
    average = bobble_chance(g, r, None)
    assert bobble_chance(replace(g, profile=good), replace(r, profile=good), None) < average / 4
    assert bobble_chance(replace(g, profile=poor), replace(r, profile=poor), None) > average * 4
    crowd = state.player("away-2")
    assert bobble_chance(g, r, crowd) > average


def test_a_crowded_bobble_can_be_stolen():
    poor = Profile(passing=0.2, hands=0.2, composure=0.2)
    state = _in_reach(poor, poor)
    mid = state.player("home-2").position
    state = _with(state, "away-2", position=Point(mid.x, mid.y + 1.0), profile=Profile(hands=0.8))
    rng, kinds = random.Random(0), []
    for _ in range(200):
        _, events = exchange(state, rng)
        kinds.extend(e.kind for e in events)
    # spec: the crowd knocks it loose (sim/carom.py); the race for it decides the steal
    assert kinds.count("KnockedLoose") > 10
    assert kinds.count("HandoffBobbled") > kinds.count("KnockedLoose")


@pytest.mark.parametrize("data, message", [
    ({"do": "handoff", "role": 1}, "role must be 1-5"),
    ({"do": "handoff", "role": 1, "for": 1}, "cannot hand off to himself"),
])
def test_bad_hand_offs_fail_loudly(data, message):
    play = {"name": "t", "steps": [{"trigger": "start", "actions": [data]}]}
    with pytest.raises(PlayError, match=message):
        parse_play(play, "file.toml")


def test_hand_off_triggers_parse():
    assert [s.trigger.kind for s in DHO.steps] == ["start", "handed_off"]
    assert DHO.screener_roles == () and DHO.receiver_roles == (2,)
    arrived = parse_play({"name": "t", "steps": [
        {"trigger": "start", "actions": [{"do": "move", "role": 1, "to": [25.0, 35.0]}]},
        {"trigger": {"arrived": 1}, "actions": [{"do": "handoff", "role": 1, "for": 3}]}]}, "t")
    assert arrived.steps[1].trigger.kind == "arrived" and arrived.receiver_roles == (3,)


def test_the_user_calls_it_from_the_plays_menu_and_hands_off_with_the_number_key():
    state, rng = five_out_vs_man(), random.Random(0)
    root = plays_menu(state, Team.HOME, DEFAULT_PLAYBOOK)
    menu = press(OpenMenu("plays"), root, "p")
    key = next(r.key for r in panel(menu.menu, root)[1] if r.label == "wing hand-off")
    menu = press(menu.menu, root, key)
    title, rows = panel(menu.menu, root)
    assert title.endswith("wing hand-off")
    assert [(r.key, r.label) for r in rows] == [
        ("2", "hand off to 2"), ("3", "hand off to 3"), ("4", "hand off to 4"),
        ("5", "hand off to 5"), ("d", "as the play has it"), ("esc", "back")]
    assert press(menu.menu, root, "1").action is None  # the handler gives it
    assert press(menu.menu, root, "d").action == RunPlay("wing hand-off", ())
    pressed = press(menu.menu, root, "2")
    assert pressed.action == RunPlay("wing hand-off", (), (2,))
    commands, kinds = [action_to_command(state, pressed.action, Team.HOME)], []
    for _ in range(120):
        result = step(state, commands, rng)
        state, commands = result.state, []
        kinds.extend(e.kind for e in result.events)
        if state.player("home-2").handoff_from == "home-1" and "HandedOff" not in kinds:
            key = action_to_command(state, PassTo(2), Team.HOME)
            assert key == HandOff("home-1", "home-2")
            commands = [key]
    assert "HandedOff" in kinds and "PassStarted" not in kinds


def test_the_number_key_still_passes_to_a_man_not_coming_for_it():
    state = five_out_vs_man()
    assert action_to_command(state, PassTo(3), Team.HOME) == Pass("home-1", "home-3")


def test_the_autopilot_prices_a_hand_off_only_to_a_man_coming_for_it():
    from rogue_ball.sim.autopilot import holder_options
    state = five_out_vs_man()
    holder = state.player("home-1")
    assert not any(isinstance(c, HandOff) for c in holder_options(state, holder, random.Random(0)))
    state = start_handoff(state, "home-1", "home-2")
    values = holder_options(state, state.player("home-1"), random.Random(0))
    assert 0.0 < values[HandOff("home-1", "home-2")] < 2.0


def test_the_receiver_may_drive_off_a_hand_off():
    from rogue_ball.sim.autopilot import holder_options
    state = start_handoff(five_out_vs_man(), "home-1", "home-3")
    state = _with(state, "home-3", position=state.player("home-1").position)
    state, _ = request_handoff(state, HandOff("home-1", "home-3"))
    state, events = exchange(state, random.Random(0))
    assert [e.kind for e in events] == ["HandedOff"]
    values = holder_options(state, state.player("home-3"), random.Random(0))
    assert Drive("home-3") in values and None not in values  # a wing, not a handler: no hold


def _user_runs(state, receiver, ticks, steer=None):
    """The user calls the wing hand-off with `receiver` (slot) coming, and presses his
    number key once he is coming; `steer(state)` may give the giver's commands."""
    from rogue_ball.command_menu import plays_menu as menu_of
    root = menu_of(state, Team.HOME, DEFAULT_PLAYBOOK)
    menu = press(OpenMenu("plays"), root, "p")
    key = next(r.key for r in panel(menu.menu, root)[1] if r.label == "wing hand-off")
    menu = press(menu.menu, root, key)
    action = press(menu.menu, root, str(receiver)).action
    rng, commands, events = random.Random(0), [action_to_command(state, action, Team.HOME)], []
    states = []
    for _ in range(ticks):
        result = step(state, commands, rng)
        state, commands = result.state, list(steer(state) if steer else [])
        states.append(state)
        events.extend(result.events)
        coming = state.player(f"home-{receiver}").handoff_from == "home-1"
        if coming and state.ball.handoff_to is None and "HandedOff" not in [e.kind for e in events]:
            commands.append(action_to_command(state, PassTo(receiver), Team.HOME))
    return states, events


def test_the_user_picks_who_comes_for_it():
    states, events = _user_runs(five_out_vs_man(), 3, 160)
    assert states[0].play.cast[1] == "home-3"
    assert states[0].player("home-3").handoff_from == "home-1"
    assert states[0].player("home-2").handoff_from is None
    handed = [e for e in events if e.kind == "HandedOff"]
    assert [(e.giver, e.receiver) for e in handed] == [("home-1", "home-3")]


def test_calling_it_leaves_the_giver_where_he_is_and_the_receiver_comes_to_him():
    state = five_out_vs_man()
    giver = state.player("home-1")
    called = step(state, [CallPlay(Team.HOME, DHO, receivers=("home-4",))], random.Random(0)).state
    after = called.player("home-1")
    assert (after.target, after.route) == (giver.target, giver.route)
    receiver = called.player("home-4")
    assert receiver.handoff_from == "home-1"
    assert receiver.target.distance_to(after.position) == pytest.approx(OVER)
    states, events = _user_runs(state, 4, 160)
    handed = next(e.tick for e in events if e.kind == "HandedOff")
    at = next(s for s in states if s.tick == handed)
    assert at.player("home-1").position.distance_to(giver.position) < 1.0  # never moved
    assert at.ball.holder == "home-4"


def test_the_receiver_tracks_a_steered_giver():
    state = five_out_vs_man()
    start = state.player("home-1").position
    states, events = _user_runs(state, 2, 40, steer=lambda s: [Steer("home-1", 0.0, 1.0)])
    tracked = []
    for s in states:
        giver, receiver = s.player("home-1"), s.player("home-2")
        if receiver.handoff_from == "home-1" and receiver.route \
                and receiver.position.distance_to(giver.position) > REACH:
            assert receiver.target.distance_to(giver.position) == pytest.approx(OVER, abs=0.75)
            tracked.append(giver.position.distance_to(start))
    assert max(tracked) > 3.0  # he kept coming to the giver as the user moved him
    assert any(e.kind == "HandedOff" for e in events)


def test_the_receiver_takes_it_on_the_side_away_from_his_man():
    state = start_handoff(five_out_vs_man(), "home-1", "home-2")
    g = state.player("home-1").position
    sides = []
    for dy in (6.0, -6.0):
        moved = _with(state, "away-2", position=Point(g.x, g.y + dy))
        sides.append(take_side(moved, moved.player("home-2"), moved.player("home-1")))
    (_, up_y), (_, down_y) = sides
    assert up_y < 0 < down_y  # the giver between him and his man
    above = _with(state, "away-2", position=Point(g.x + 3.0, g.y))  # cancels: over the top
    out = Point(g.x - state.basket.x, g.y - state.basket.y)
    length = out.distance_to(Point(0.0, 0.0))
    assert take_side(above, above.player("home-2"), above.player("home-1")) == \
        pytest.approx((out.x / length, out.y / length))


@pytest.mark.parametrize("receivers, reason", [
    (("home-1",), "receivers"), (("home-2", "home-3"), "receivers"), (("away-2",), "receivers"),
])
def test_bad_receivers_are_rejected(receivers, reason):
    result = step(five_out_vs_man(), [CallPlay(Team.HOME, DHO, receivers=receivers)],
                  random.Random(0))
    assert result.state.play is None
    assert any(e.kind == "CommandRejected" and reason in e.reason for e in result.events)


def test_the_computer_picks_the_receiver_with_the_best_look_off_it():
    from rogue_ball.sim.autopilot import handoff_look, pick_receivers
    state = five_out_vs_man()
    state = _with(state, "home-4", profile=Profile(three=0.95, mid=0.95, finishing=0.95,
                                                   handle=0.95, moving=0.95))
    (receiver,) = pick_receivers(state, DHO)
    holder = state.player("home-1")
    looks = {m.id: handoff_look(state, holder, m) for m in state.team(Team.HOME) if m.id != "home-1"}
    assert receiver == max(looks, key=looks.get)
    assert receiver == "home-4"
    called = step(state, [CallPlay(Team.HOME, DHO, receivers=(receiver,))], random.Random(0)).state
    assert called.player("home-4").handoff_from == "home-1"


def _giver_screen_hold(state):
    """Ticks the giver's body stands on away-2's line to the receiver once he has met it."""
    rng, commands, caught, blocked = random.Random(0), [CallPlay(Team.HOME, DHO, receivers=("home-2",))], False, 0
    for _ in range(150):
        result = step(state, commands, rng)
        state, commands = result.state, []
        for e in result.events:
            commands.extend(_hand_off_when_sent(e))
            caught |= e.kind == "Screened" and e.screener == "home-1" and e.defender == "away-2"
        giver = state.player("home-1")
        if caught and giver.screen_set and blocks(giver, state.player("away-2"),
                                                  state.player("home-2").position):
            blocked += 1
    assert caught  # he went over: the giver caught him
    return blocked


def _rated(state, pid, **ratings):
    p = state.player(pid)
    return _with(state, pid, profile=replace(p.profile, **ratings))


def test_a_navigator_gets_round_the_givers_screen_sooner():
    """The giver is a real screen on the receiver's man. (Spec change, 2026-12-30, screens
    as bodies: no fixed hold. The giver's body stands on his line to the receiver; a
    defender who reads and fights through goes round it tighter (screens.over_spot), so it
    stands in his way for less time. The screener's craft is in his stance, met in contact
    by a man who runs into him blind: tests/test_contact.py.)"""
    base = five_out_vs_man()
    even = _giver_screen_hold(base)
    assert even > 0
    assert _giver_screen_hold(_rated(base, "away-2", awareness=0.9, on_ball_d=0.9)) < even


def test_switching_the_hand_off_takes_the_giver_instead_of_running_into_him():
    _, events = _run(five_out_vs_man(), random.Random(0), 120,
                     [SetCoverage(Team.AWAY, Coverage.SWITCH),
                      CallPlay(Team.HOME, DHO, receivers=("home-2",))], _hand_off_when_sent)
    assert any(e.kind == "Switched" for e in events)
    assert not any(e.kind == "Screened" and e.screener == "home-1" for e in events)


def test_a_hand_off_is_priced_with_the_warning_the_sim_gives():
    """User, 2027-01-01 ("price the warning"): the giver's defender, seeing him, calls the
    giver's screen once the hand-off is made (screens.warned), so the receiver's man who
    does not see the giver is priced at the hold of a man who knew it was there."""
    import math

    from rogue_ball.sim.autopilot import warned_at_handoff
    from rogue_ball.sim.screens import hold_ticks
    from rogue_ball.sim.vision import sees
    state = five_out_vs_man()
    giver, mate = state.player("home-1"), state.player("home-2")
    closer = state.player("away-2")
    away = closer.position.angle_to(giver.position) + math.pi
    state = _with(state, "away-2", heading=away)
    closer = state.player("away-2")
    big = state.player("away-1")
    state = _with(state, "away-1", heading=big.position.angle_to(giver.position))
    assert not sees(closer, giver.position)
    assert warned_at_handoff(state, closer, giver, mate)
    assert hold_ticks(closer, giver, True) < hold_ticks(closer, giver)
    blind = _with(state, "away-1", heading=big.position.angle_to(giver.position) + math.pi)
    assert not warned_at_handoff(blind, closer, giver, mate)
