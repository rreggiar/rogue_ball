"""The simulation step: state + commands -> next state + events."""

import random
from collections.abc import Sequence
from dataclasses import dataclass, replace

from rogue_ball.sim.commands import Command
from rogue_ball.sim.events import Event
from rogue_ball.sim.facing import update_facing
from rogue_ball.sim.state import GameState

TICK_HZ = 20
DT = 1.0 / TICK_HZ


@dataclass(frozen=True)
class StepResult:
    state: GameState
    events: tuple[Event, ...]


def step(state: GameState, commands: Sequence[Command], rng: random.Random) -> StepResult:
    """Advance one tick. Pure apart from consuming `rng`."""
    state = replace(state, tick=state.tick + 1)
    state = update_facing(state, DT)
    return StepResult(state, ())
