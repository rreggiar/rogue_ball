"""Placeholder AI: issues the same commands a human does.

Offense: on a fixed cadence the ball-handler either shoots (with probability `shoot_chance`)
or swings the ball to a random teammate. Shot selection ignores the odds for now.
Defense: `DefensiveCoach` picks a scheme once at the start of each defensive possession.
"""

import random
from dataclasses import dataclass

from rogue_ball.sim.commands import Command, Pass, SetDefense, Shoot
from rogue_ball.sim.state import BallHeld, GameState, Scheme, Team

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


ZONE_RATE = 0.3  # placeholder share of defensive possessions played in a 2-3 zone


@dataclass
class DefensiveCoach:
    """Calls a scheme for `team` once per defensive possession. Remembers the last one called."""

    team: Team
    zone_rate: float = ZONE_RATE
    last_possession: int = 0

    def call(self, state: GameState, rng: random.Random) -> list[Command]:
        if state.offense is self.team or state.possession == self.last_possession:
            return []
        self.last_possession = state.possession
        scheme = Scheme.ZONE_2_3 if rng.random() < self.zone_rate else Scheme.MAN
        return [] if scheme is state.calls[self.team] else [SetDefense(self.team, scheme)]
