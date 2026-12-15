"""Placeholder AI: the ball-handler swings the ball to a random teammate on a fixed cadence."""

import random

from rogue_ball.sim.commands import Command, Pass
from rogue_ball.sim.state import BallHeld, GameState


def swing_passes(state: GameState, rng: random.Random, every: int = 30) -> list[Command]:
    if not isinstance(state.ball, BallHeld) or state.tick % every != 0:
        return []
    holder = state.player(state.ball.holder)
    teammates = [p.id for p in state.team(holder.team) if p.id != holder.id]
    return [Pass(holder.id, rng.choice(teammates))]
