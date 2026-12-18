import random
from dataclasses import replace

import pytest

from rogue_ball.command_menu import OpenMenu, panel, plays_menu, press
from rogue_ball.court import Point
from rogue_ball.input import DEFAULT_PLAYBOOK, PassTo, RunPlay, action_to_command
from rogue_ball.sim.commands import CallPlay, Drive, HandOff, Pass
from rogue_ball.sim.handoff import (
    REACH,
    bobble_chance,
    exchange,
    request_handoff,
    start_handoff,
)
from rogue_ball.sim.plays import PlayError, load_playbook, parse_play
from rogue_ball.sim.profile import Profile
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, Team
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
    return [HandOff("home-1", "home-2")] if e.kind == "PlayStepped" and e.step == 2 else []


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
    assert kinds.count("BallStripped") > 10
    assert kinds.count("HandoffBobbled") > kinds.count("BallStripped")


@pytest.mark.parametrize("data, message", [
    ({"do": "handoff", "role": 1}, "role must be 1-5"),
    ({"do": "handoff", "role": 1, "for": 1}, "cannot hand off to himself"),
])
def test_bad_hand_offs_fail_loudly(data, message):
    play = {"name": "t", "steps": [{"trigger": "start", "actions": [data]}]}
    with pytest.raises(PlayError, match=message):
        parse_play(play, "file.toml")


def test_hand_off_triggers_parse():
    assert [s.trigger.kind for s in DHO.steps] == ["start", "arrived", "handed_off"]
    assert DHO.screener_roles == ()  # the P menu calls it at once


def test_the_user_calls_it_from_the_plays_menu_and_hands_off_with_the_number_key():
    state, rng = five_out_vs_man(), random.Random(0)
    root = plays_menu(state, Team.HOME, DEFAULT_PLAYBOOK)
    menu = press(OpenMenu("plays"), root, "p")
    key = next(r.key for r in panel(menu.menu, root)[1] if r.label == "wing hand-off")
    pressed = press(menu.menu, root, key)
    assert pressed.action == RunPlay("wing hand-off", ())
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
