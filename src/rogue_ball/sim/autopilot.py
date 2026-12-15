"""Placeholder AI: runs a team's offense through the same commands a human issues.

On a fixed cadence the ball-handler either shoots (with probability `shoot_chance`)
or swings the ball to a random teammate. Shot selection ignores the odds for now.
"""

import random

from rogue_ball.sim.commands import Command, Pass, Shoot
from rogue_ball.sim.state import BallHeld, GameState, Team

DECISION_EVERY = 30  # ticks
SHOOT_CHANCE = 0.3


def run_offense(state: GameState, rng: random.Random, team: Team,
                every: int = DECISION_EVERY, shoot_chance: float = SHOOT_CHANCE) -> list[Command]:
    if state.offense is not team or not isinstance(state.ball, BallHeld):
        return []
    if state.tick % every != 0:
        return []
    holder = state.player(state.ball.holder)
    if rng.random() < shoot_chance:
        return [Shoot(holder.id)]
    teammates = [p.id for p in state.team(team) if p.id != holder.id]
    return [Pass(holder.id, rng.choice(teammates))]
