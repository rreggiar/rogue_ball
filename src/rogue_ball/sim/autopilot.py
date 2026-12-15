"""Placeholder AI: issues the same commands a human does.

Offense: on a fixed cadence the ball-handler either shoots (with probability `shoot_chance`)
or passes to a random teammate, preferring one whose lane no defender would read (the
same check the options panel shows) except on the `MISREAD_CHANCE` share of passes. Shot selection ignores the odds for now.
Defense: `DefensiveCoach` picks a scheme once at the start of each defensive possession.
"""

import random
from dataclasses import dataclass

from rogue_ball.sim.commands import Command, Pass, SetDefense, Shoot
from rogue_ball.sim.lanes import lane_risk
from rogue_ball.sim.state import BallHeld, GameState, Scheme, Team
from rogue_ball.sim.step import TICK_HZ

DECISION_EVERY = 30  # ticks
SHOOT_CHANCE = 0.3
MISREAD_CHANCE = 0.15  # share of passes thrown without checking the lane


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
    if rng.random() < MISREAD_CHANCE:
        return [Pass(holder.id, rng.choice(teammates))]
    safe = [t for t in teammates if lane_risk(state, holder.id, t, TICK_HZ) is None]
    return [Pass(holder.id, rng.choice(safe or teammates))]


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
