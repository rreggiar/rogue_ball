import random
from dataclasses import replace

import pytest

from rogue_ball.court import Point
from rogue_ball.input import (
    DEFAULT_KEYMAP,
    DEFAULT_PLAYBOOK,
    AttackRim,
    CallCoverage,
    CallDefense,
    CallPressure,
    PassTo,
    PullOut,
    Quit,
    RunPlay,
    SearchPlays,
    TakeShot,
    TogglePause,
    action_to_command,
    next_inbounder,
)
from rogue_ball.sim.commands import (
    CallPlay,
    Drive,
    Pass,
    PullBack,
    SetCoverage,
    SetDefense,
    SetInbounder,
    SetPressure,
    Shoot,
)
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import BallHeld, BallOut, Coverage, Pressure, Scheme, Team
from rogue_ball.sim.step import step


@pytest.mark.parametrize("key, receiver", [("2", "home-2"), ("3", "home-3"), ("5", "home-5")])
def test_number_key_passes_to_that_teammate(key, receiver):
    state = five_out_vs_man()
    assert action_to_command(state, DEFAULT_KEYMAP[key], Team.HOME) == Pass("home-1", receiver)


def test_keymap_is_rebindable():
    keymap = {**DEFAULT_KEYMAP, "q": PassTo(4)}
    assert action_to_command(five_out_vs_man(), keymap["q"], Team.HOME) == Pass("home-1", "home-4")


def test_pass_ignored_to_self_or_when_not_our_ball():
    state = five_out_vs_man()
    assert action_to_command(state, PassTo(1), Team.HOME) is None
    away_ball = replace(state, ball=BallHeld("away-1"))
    assert action_to_command(away_ball, PassTo(2), Team.HOME) is None
    in_flight = step(state, [Pass("home-1", "home-2")], random.Random(0)).state
    assert action_to_command(in_flight, PassTo(3), Team.HOME) is None


def test_produced_pass_is_accepted_by_sim():
    state = five_out_vs_man()
    cmd = action_to_command(state, DEFAULT_KEYMAP["4"], Team.HOME)
    events = step(state, [cmd], random.Random(0)).events
    assert events[0].kind == "PassStarted"  # a defender may also read it (LaneJumped)


def test_s_shoots_only_with_our_ball():
    state = five_out_vs_man()
    assert action_to_command(state, DEFAULT_KEYMAP["s"], Team.HOME) == Shoot("home-1")
    away_ball = replace(state, ball=BallHeld("away-1"))
    assert action_to_command(away_ball, TakeShot(), Team.HOME) is None


def test_default_keymap_binds_every_action():
    actions = set(DEFAULT_KEYMAP.values())
    assert {PassTo(n) for n in range(1, 6)} | {TakeShot(), AttackRim(), TogglePause(), Quit()} <= actions
    assert DEFAULT_KEYMAP["space"] == TogglePause()
    assert DEFAULT_KEYMAP["escape"] == Quit()


def test_j_pulls_back_only_with_our_ball():
    state = five_out_vs_man()
    assert action_to_command(state, DEFAULT_KEYMAP["j"], Team.HOME) == PullBack("home-1")
    away_ball = replace(state, ball=BallHeld("away-1"))
    assert action_to_command(away_ball, PullOut(), Team.HOME) is None


def test_k_drives_only_with_our_ball():
    state = five_out_vs_man()
    assert action_to_command(state, DEFAULT_KEYMAP["k"], Team.HOME) == Drive("home-1")
    assert not isinstance(action_to_command(state, DEFAULT_KEYMAP["d"], Team.HOME), Drive)
    away_ball = replace(state, ball=BallHeld("away-1"))
    assert action_to_command(away_ball, AttackRim(), Team.HOME) is None


@pytest.mark.parametrize("key, scheme", [("m", Scheme.MAN), ("z", Scheme.ZONE_2_3)])
def test_defense_keys_call_for_the_user_team(key, scheme):
    assert DEFAULT_KEYMAP[key] == CallDefense(scheme)
    state = five_out_vs_man()  # user's team on offense: the call is a preset
    assert action_to_command(state, DEFAULT_KEYMAP[key], Team.HOME) == SetDefense(Team.HOME, scheme)


def test_pressure_keys_call_the_users_pressure_on_either_end():
    assert DEFAULT_KEYMAP["p"] == CallPressure(Pressure.PRESS)
    for offense in Team:
        cmd = action_to_command(five_out_vs_man(offense), DEFAULT_KEYMAP["l"], Team.HOME)
        assert cmd == SetPressure(Team.HOME, Pressure.PACK)


def test_play_and_coverage_keys():
    offense, defense = five_out_vs_man(Team.HOME), five_out_vs_man(Team.AWAY)
    assert DEFAULT_KEYMAP["/"] == SearchPlays()
    assert action_to_command(offense, RunPlay("spain pick and roll", (4, 3)), Team.HOME) == \
        CallPlay(Team.HOME, DEFAULT_PLAYBOOK["spain pick and roll"], ("home-4", "home-3"))
    assert action_to_command(defense, RunPlay("high pick and roll"), Team.HOME) is None
    assert action_to_command(offense, RunPlay("no such play"), Team.HOME) is None
    assert DEFAULT_KEYMAP["h"] == CallCoverage(Coverage.HEDGE)
    assert action_to_command(defense, DEFAULT_KEYMAP["x"], Team.HOME) == \
        SetCoverage(Team.HOME, Coverage.SWITCH)
    assert action_to_command(defense, DEFAULT_KEYMAP["d"], Team.HOME) == \
        SetCoverage(Team.HOME, Coverage.BLITZ)


def test_number_keys_throw_it_in_when_we_inbound():
    state = replace(five_out_vs_man(), ball=BallOut("home-4", "home-1", Point(-2.0, 34.0), 0))
    assert action_to_command(state, PassTo(3), Team.HOME) == Pass("home-4", "home-3")
    assert action_to_command(state, PassTo(4), Team.HOME) is None  # to himself
    assert action_to_command(state, TakeShot(), Team.HOME) is None
    assert action_to_command(state, PassTo(3), Team.AWAY) is None


def test_i_cycles_the_inbounder_through_default_and_slots():
    state = five_out_vs_man()
    seen = []
    for _ in range(7):
        cmd = action_to_command(state, DEFAULT_KEYMAP["i"], Team.HOME)
        assert cmd == SetInbounder(Team.HOME, next_inbounder(state.inbound[Team.HOME]))
        state = replace(state, inbound=state.inbound.set(Team.HOME, cmd.slot))
        seen.append(cmd.slot)
    assert seen == [1, 2, 3, 4, 5, None, 1]
    assert state.inbound[Team.AWAY] is None
