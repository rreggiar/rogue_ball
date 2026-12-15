"""The simulation step: state + commands -> next state + events."""

import logging
import random
from collections.abc import Sequence
from dataclasses import dataclass, replace

from rogue_ball.sim.commands import Command, Pass
from rogue_ball.sim.defense import update_defense_targets
from rogue_ball.sim.events import CommandRejected, Event
from rogue_ball.sim.facing import update_facing
from rogue_ball.sim.movement import update_movement
from rogue_ball.sim.passing import launch_pass, resolve_flight
from rogue_ball.sim.state import GameState

TICK_HZ = 20
DT = 1.0 / TICK_HZ

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class StepResult:
    state: GameState
    events: tuple[Event, ...]


def step(state: GameState, commands: Sequence[Command], rng: random.Random) -> StepResult:
    """Advance one tick. Pure apart from consuming `rng`.

    Order: tick advances, commands apply at the new tick, ball flight resolves, defenders
    pick targets, players move, players turn.
    """
    state = replace(state, tick=state.tick + 1)
    events: list[Event] = []
    for cmd in commands:
        if isinstance(cmd, Pass):
            state, event = launch_pass(state, cmd, TICK_HZ)
        else:
            event = CommandRejected(state.tick, repr(cmd), "unsupported command")
        events.append(event)
    state, flight_events = resolve_flight(state)
    events.extend(flight_events)
    state = update_defense_targets(state)
    state = update_movement(state, DT)
    state = update_facing(state, DT)
    for e in events:
        log.debug("%s", e)
    return StepResult(state, tuple(events))
