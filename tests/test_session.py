import dataclasses
import json
import random

import pytest

from rogue_ball.input import (
    AttackRim,
    CallBreakDefense,
    CallCoverage,
    CallDefense,
    CallDeny,
    CallDouble,
    CallFoul,
    CallGlass,
    CallHandlers,
    CallHelp,
    CallInbounder,
    CallMatchup,
    CallPickup,
    CallPressure,
    ComeOffScreen,
    FakeShot,
    FlipTheScreen,
    MakePostMove,
    PassTo,
    PostUpHere,
    PostUpMate,
    PullOut,
    RunPlay,
    SendCut,
    SendRelocate,
    TakeShot,
    TakeTimeout,
    TogglePace,
)
from rogue_ball.session import (
    ACTIONS,
    LEVER_COMMANDS,
    Session,
    Steering,
    action_from_json,
    action_to_json,
    stepped_to_json,
)
from rogue_ball.sim.autopilot import Computer
from rogue_ball.sim.commands import CallPlay, CallTimeout, Pass
from rogue_ball.sim.periods import start_game
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import (
    BreakDefense,
    Coverage,
    Glass,
    Help,
    Pickup,
    Pressure,
    Scheme,
    Team,
)
from rogue_ball.sim.step import TICK_HZ

ONE_OF_EACH = [
    PassTo(2), TakeShot(), FakeShot(), AttackRim(), PullOut(), PostUpHere(), MakePostMove("drop step"),
    PostUpMate(5), SendCut(3, through=True), SendRelocate(4),
    ComeOffScreen("curl"), FlipTheScreen(),
    RunPlay("horns", screeners=(4, 5), receivers=()), CallDefense(Scheme.ZONE_2_3),
    CallPressure(Pressure.PRESS), CallCoverage(Coverage.ICE),
    CallBreakDefense(BreakDefense.PRESS), CallGlass(Glass.BACK), TogglePace(),
    CallInbounder(None), CallHelp(Help.LOAD), CallDouble(2), CallDeny(None), CallFoul(True, 4),
    CallMatchup(1, 4), CallPickup(3, Pickup.HIGH), CallHandlers(2, 1), TakeTimeout(advance=True),
    Steering(1.0, -1.0, held=True),
]


def test_every_action_has_an_example_here():
    assert {type(a).__name__ for a in ONE_OF_EACH} | {"CallAlignment"} == set(ACTIONS)


@pytest.mark.parametrize("action", ONE_OF_EACH, ids=lambda a: type(a).__name__)
def test_an_action_survives_a_trip_through_json_text(action):
    text = json.dumps(action_to_json(action))
    assert action_from_json(json.loads(text)) == action


def test_actions_are_plain_dicts_with_enum_values():
    assert action_to_json(PassTo(2)) == {"action": "PassTo", "slot": 2}
    assert action_to_json(CallCoverage(Coverage.HEDGE)) == {"action": "CallCoverage",
                                                            "coverage": "hedge"}
    assert action_to_json(RunPlay("horns", (4, 5))) == {
        "action": "RunPlay", "name": "horns", "screeners": [4, 5], "receivers": []}


def test_an_unknown_action_or_field_is_refused():
    with pytest.raises(ValueError, match="unknown action"):
        action_from_json({"action": "Teleport"})
    with pytest.raises(ValueError, match="no field"):
        action_from_json({"action": "PassTo", "slot": 2, "spin": 1})


def test_an_action_queues_its_command_for_the_next_tick():
    session = Session(five_out_vs_man(), random.Random(0), [], Team.HOME)
    cmd = session.act(PassTo(2))
    assert cmd == Pass("home-1", "home-2")
    assert session.queued == [cmd]
    events = session.advance().events
    assert any(e.kind == "PassStarted" for e in events)
    assert session.queued == []


def test_an_action_that_makes_no_sense_now_is_dropped():
    session = Session(five_out_vs_man(), random.Random(0), [], Team.AWAY)  # home has the ball
    assert session.act(TakeShot()) is None
    assert session.queued == []


def test_a_ball_key_with_the_pass_in_the_air_goes_on_the_catch():
    session = Session(five_out_vs_man(), random.Random(0), [], Team.HOME)
    session.act(PassTo(2))
    session.advance()
    assert session.act(TakeShot()) is None  # in the air: held
    for _ in range(100):
        session.advance()
        if session.queued:
            break
    assert [type(c).__name__ for c in session.queued] == ["Shoot"]
    assert session.queued[0].shooter == "home-2"


def test_the_steering_moves_the_handler_and_stops_him_on_letting_go():
    session = Session(five_out_vs_man(), random.Random(0), [], Team.HOME)
    session.steer(Steering(1.0, 1.0, held=True))
    assert session.steering == "home-1"
    session.steer(Steering(1.0, -1.0, held=True))  # the latest steer wins
    assert [(c.dx, c.dy) for c in session.queued] == [(1.0, -1.0)]
    session.advance()
    session.steer(Steering(0.0, 0.0, held=False))
    assert [(c.dx, c.dy) for c in session.queued] == [(0.0, 0.0)]


def test_a_step_serialises_to_json():
    session = Session(five_out_vs_man(), random.Random(0), [Computer(t) for t in Team])
    for _ in range(200):
        json.dumps(stepped_to_json(session.advance()))
    record = json.loads(json.dumps(session.snapshot()))
    assert record["kind"] == "Snapshot" and record["tick"] == 200


class Watched:
    """A real Computer whose commands are kept for the test to read."""

    def __init__(self, team: Team) -> None:
        self.computer = Computer(team)
        self.sent = []

    def commands(self, state, rng):
        cmds = self.computer.commands(state, rng)
        self.sent += cmds
        return cmds

    def take_reads(self):
        return self.computer.take_reads()


def _player_ids(cmd) -> list[str]:
    if isinstance(cmd, CallPlay):
        return list(cmd.screeners) + list(cmd.receivers)
    return [v for f in dataclasses.fields(cmd) if isinstance(v := getattr(cmd, f.name), str)
            and v.split("-")[0] in ("home", "away") and v.split("-")[-1].isdigit()]


@pytest.mark.slow
def test_the_computer_plays_only_through_the_users_levers():
    """The computer's commands are of the types the user's actions and steering produce,
    for its own players and its own team's calls."""
    watched = [Watched(t) for t in Team]
    session = Session(five_out_vs_man(), random.Random(3), watched)
    for _ in range(3000):
        session.advance()
    for w in watched:
        team = w.computer.team
        assert w.sent
        for cmd in w.sent:
            assert isinstance(cmd, LEVER_COMMANDS), cmd
            assert getattr(cmd, "team", team) is team, cmd
            assert all(pid.startswith(f"{team}-") for pid in _player_ids(cmd)), cmd


def test_the_user_calls_a_timeout_and_the_game_clock_stops():
    """The user's lever end to end (input action, command, step): a timeout in his own
    hands stops the clock and charges him one."""
    state = start_game(five_out_vs_man(), TICK_HZ)
    session = Session(state, random.Random(0), [Computer(Team.AWAY)], Team.HOME)
    session.advance()
    assert session.state.game.running
    assert session.act(TakeTimeout()) == CallTimeout(Team.HOME)
    stepped = session.advance()
    assert [e for e in stepped.events if e.kind == "TimeoutCalled"]
    assert not session.state.game.running and len(session.state.timeouts[Team.HOME]) == 1
