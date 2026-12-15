"""Placeholder AI: issues the same commands a human does.

Offense: on a fixed cadence the ball-handler either shoots (with probability `shoot_chance`)
or passes to a random teammate, preferring one whose lane no defender would read (the
same check the options panel shows) except on the `MISREAD_CHANCE` share of passes. Shot selection ignores the odds for now.
Defense: `DefensiveCoach` picks a scheme and a pressure once at the start of each defensive
possession.
"""

import random
from dataclasses import dataclass, field

from rogue_ball.sim.commands import Command, Pass, SetDefense, SetPressure, Shoot
from rogue_ball.sim.lanes import lane_risk
from rogue_ball.sim.state import BallHeld, GameState, Pressure, Scheme, Team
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
PRESSURE_WEIGHTS = {Pressure.PACK: 0.2, Pressure.NORMAL: 0.6, Pressure.PRESS: 0.2}  # placeholder


@dataclass
class DefensiveCoach:
    """Calls a scheme and a pressure for `team` once per defensive possession.

    `pressure_weights` is the coach's tendency (a placeholder for the coach model).
    """

    team: Team
    zone_rate: float = ZONE_RATE
    pressure_weights: dict[Pressure, float] = field(default_factory=lambda: dict(PRESSURE_WEIGHTS))
    last_possession: int = 0

    def call(self, state: GameState, rng: random.Random) -> list[Command]:
        if state.offense is self.team or state.possession == self.last_possession:
            return []
        self.last_possession = state.possession
        scheme = Scheme.ZONE_2_3 if rng.random() < self.zone_rate else Scheme.MAN
        levels = list(self.pressure_weights)
        pressure = rng.choices(levels, weights=[self.pressure_weights[p] for p in levels])[0]
        calls: list[Command] = []
        if scheme is not state.calls[self.team]:
            calls.append(SetDefense(self.team, scheme))
        if pressure is not state.calls.pressure(self.team):
            calls.append(SetPressure(self.team, pressure))
        return calls
