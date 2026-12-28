"""The sim/client boundary: a `Session` owns a game and steps it; a client talks to it
only through actions in and events and snapshots out. Pure; no pygame.

In: the user's levers. Every `input.SimAction` (pass to a number, shoot, drive, cut, run a
play, call a coverage, ...: what the keymap and the menus produce) through `act`, and the
steering stick or keys through `steer` (a `Steering`). The session turns them into sim
commands for its user team and queues them for the next step, as the pygame app always
has: a ball action pressed with a pass in the air to a teammate is held and sent on the
catch (`input.for_the_catch`), and a steer replaces any steer still waiting
(`steering.queue_steer`). App actions (open a menu, pause, quit) never reach it: pausing
is the client not calling `advance`.

Out: `advance` plays one tick (the computers' commands after the user's, then
`sim.step.step`) and returns a `Stepped`: the computers' coach reads and the step's events,
in the order the game log writes them. `snapshot` is the log's Snapshot record of the
current state (rogue_ball/snapshot.py).

The computer opponent plays through the same levers: its commands are of the types the
user's actions and steering produce (`LEVER_COMMANDS`), for its own players only
(tests/test_session.py checks a whole game).

JSON: `action_to_json` / `action_from_json` turn an action into a plain dict and back
({"action": "PassTo", "slot": 2}; enums by value, tuples as lists); `stepped_to_json`
gives the events as the log's records (`events.to_record`). That is enough for a
non-Python client to drive a session over any pipe; there is no server yet.

The pygame renderer still reads `state` and `prev` (positions between ticks, the HUD's
panels): presentation, read only. Decisions go through the session.
"""

import enum
import logging
import random
import typing
from dataclasses import dataclass, fields

from rogue_ball.input import SimAction, action_to_command, for_the_catch
from rogue_ball.sim.autopilot import Computer
from rogue_ball.sim.commands import (
    CallPlay,
    CallTimeout,
    ComeOff,
    Command,
    Cut,
    Drive,
    FlipScreen,
    HandOff,
    Pass,
    PostMove,
    PostUp,
    PullBack,
    Relocate,
    SetAlignment,
    SetBreakDefense,
    SetCoverage,
    SetDefense,
    SetDeny,
    SetDouble,
    SetFoul,
    SetGlass,
    SetHandlers,
    SetHelp,
    SetInbounder,
    SetMatchup,
    SetPace,
    SetPickup,
    SetPressure,
    Shoot,
    ShotFake,
    Steer,
)
from rogue_ball.sim.events import CoachRead, Event, to_record
from rogue_ball.sim.state import BallInFlight, GameState, Team
from rogue_ball.sim.step import step
from rogue_ball.snapshot import snapshot
from rogue_ball.steering import Control, queue_steer, steer_toward

log = logging.getLogger(__name__)

# what the user's actions (`input.action_to_command`) and steering can become
LEVER_COMMANDS = (Pass, HandOff, Shoot, ShotFake, Drive, PullBack, PostUp, PostMove, Cut,
                  Relocate, ComeOff,
                  FlipScreen, CallPlay, Steer, SetDefense, SetPressure, SetCoverage,
                  SetBreakDefense, SetGlass, SetAlignment, SetPace, SetInbounder, SetHelp,
                  SetDouble, SetDeny, SetFoul, SetMatchup, SetPickup, SetHandlers, CallTimeout)


@dataclass(frozen=True)
class Steering:
    """Input action: the steering control this frame. (dx, dy) is a court direction (its
    length does not matter; (0, 0) for none, or keys that cancel out); `held` is whether
    any steering key is down or the stick is pushed (steering.py)."""
    dx: float
    dy: float
    held: bool


@dataclass(frozen=True)
class Stepped:
    """One tick's output: the computers' coach reads (made before the step) and the
    step's events."""
    reads: list[CoachRead]
    events: list[Event]


class Session:
    """One game: the state, the sim's rng, the computers, and the user's queued commands.
    `user_team` is played through `act` and `steer`; `computers` play the rest (both
    teams' for a computer game)."""

    def __init__(self, state: GameState, rng: random.Random, computers: list[Computer],
                 user_team: Team = Team.HOME) -> None:
        self.user_team = user_team
        self._rng = rng
        self.restart(state, computers)

    def restart(self, state: GameState, computers: list[Computer]) -> None:
        """Go on from `state` with these computers; nothing the user queued carries over
        (a new drill)."""
        self._state = self._prev = state
        self._computers = computers
        self._pending: list[Command] = []
        self._waiting: SimAction | None = None  # a ball action held for the catch
        self._control = Control()

    @property
    def state(self) -> GameState:
        """The state after the last tick: read it to draw, never to decide."""
        return self._state

    @property
    def prev(self) -> GameState:
        """The state before the last tick (the renderer interpolates between the two)."""
        return self._prev

    @property
    def queued(self) -> list[Command]:
        """The user's commands waiting for the next tick."""
        return list(self._pending)

    @property
    def steering(self) -> str | None:
        """The user's man the steering moves, if any."""
        return self._control.steering

    @property
    def user_on_offense(self) -> bool:
        return self._state.offense is self.user_team

    def act(self, action: SimAction) -> Command | None:
        """Queue `action` for the next tick: the command it became, or None if it was held
        for the catch or makes no sense now (both logged)."""
        cmd = action_to_command(self._state, action, self.user_team)
        if cmd is None and for_the_catch(self._state, action, self.user_team):
            self._waiting = action  # the latest ball key wins
            log.info("holding %s for the catch at tick %d", action, self._state.tick)
        elif cmd is None:
            log.info("ignored %s at tick %d", action, self._state.tick)
        else:
            self._pending.append(cmd)
        return cmd

    def steer(self, steering: Steering) -> None:
        """Take this frame's steering: a steer for the man it moves, a stop on letting go,
        or nothing (steering.py)."""
        cmd, self._control = steer_toward(self._state, self.user_team, steering.dx,
                                          steering.dy, steering.held, self._control)
        self._pending = queue_steer(self._pending, cmd)

    def advance(self) -> Stepped:
        """Play one tick."""
        commands = self._pending + [c for k in self._computers
                                    for c in k.commands(self._state, self._rng)]
        self._pending = []
        result = step(self._state, commands, self._rng)
        self._prev, self._state = self._state, result.state
        if self._waiting is not None and not isinstance(self._state.ball, BallInFlight):
            action, self._waiting = self._waiting, None
            cmd = action_to_command(self._state, action, self.user_team)
            if cmd is not None:  # caught (a steal sends nothing)
                self._pending.append(cmd)
                log.info("queued %s on the catch for tick %d", cmd, self._state.tick + 1)
        reads = [r for k in self._computers for r in k.take_reads()]
        return Stepped(reads, result.events)

    def snapshot(self) -> dict:
        """The log's Snapshot record of the current state."""
        return snapshot(self._state)


ACTIONS: dict[str, type] = {cls.__name__: cls for cls in typing.get_args(SimAction)}
ACTIONS[Steering.__name__] = Steering


def action_to_json(action: SimAction | Steering) -> dict:
    """A plain dict for `action`: {"action": its class name, field: value, ...}."""
    record: dict = {"action": type(action).__name__}
    for f in fields(action):
        value = getattr(action, f.name)
        record[f.name] = (value.value if isinstance(value, enum.Enum)
                          else list(value) if isinstance(value, tuple) else value)
    return record


def action_from_json(record: dict) -> SimAction | Steering:
    """The action `action_to_json` gave `record` for. Raises ValueError for an unknown
    action or field."""
    cls = ACTIONS.get(record.get("action"))
    if cls is None:
        raise ValueError(f"unknown action {record.get('action')!r}")
    hints = typing.get_type_hints(cls)
    values = {k: v for k, v in record.items() if k != "action"}
    unknown = set(values) - set(hints)
    if unknown:
        raise ValueError(f"{cls.__name__} has no field {sorted(unknown)}")
    return cls(**{k: _field(hints[k], v) for k, v in values.items()})


def _field(hint: object, value: object) -> object:
    """`value` from JSON as the field's type: an enum from its value, a tuple from a list."""
    if isinstance(hint, type) and issubclass(hint, enum.Enum):
        return hint(value)
    return tuple(value) if typing.get_origin(hint) is tuple else value


def stepped_to_json(stepped: Stepped) -> dict:
    """{"reads": [...], "events": [...]}: each as its game-log record."""
    return {"reads": [to_record(r) for r in stepped.reads],
            "events": [to_record(e) for e in stepped.events]}
