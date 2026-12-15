"""Placeholder AI: issues the same commands a human does.

Offense: on a fixed cadence the ball-handler either shoots (with probability `shoot_chance`,
and only from the frontcourt) or passes to a random teammate, preferring one whose lane no defender would read (the
same check the options panel shows) except on the `MISREAD_CHANCE` share of passes. Shot selection ignores the odds for now.
Off the cadence, a backcourt holder in transition throws the outlet as soon as the 1 is
within `OUTLET_READY` of the outlet spot and nobody would read the pass.
`OffensiveCoach` calls a random play on a `play_rate` share of possessions, once the ball
has been brought up; the passing
and shooting above carry on while it runs. At the same moment it picks the glass call
(crash or get back) by `glass_weights`.
Defense: `DefensiveCoach` picks a scheme, a pressure and a screen coverage once at the start
of each defensive possession.
`Computer` is everything one team decides: both coaches and the on-ball play. The headless
runner gives one to each team; the app gives one to the user's opponent only.
"""

import random
from dataclasses import dataclass, field

from rogue_ball.sim.breaks import outlet_man, outlet_spot, wants_outlet
from rogue_ball.sim.commands import (
    CallPlay,
    Command,
    Pass,
    SetCoverage,
    SetDefense,
    SetGlass,
    SetPressure,
    Shoot,
)
from rogue_ball.sim.inbound import autopilot_throw
from rogue_ball.sim.lanes import lane_risk
from rogue_ball.sim.plays import Play, load_playbook
from rogue_ball.sim.possession import in_frontcourt, settled
from rogue_ball.sim.state import (
    BallHeld,
    BallOut,
    Coverage,
    GameState,
    Glass,
    Pressure,
    Scheme,
    Team,
)
from rogue_ball.sim.step import TICK_HZ

DECISION_EVERY = 30  # ticks
SHOOT_CHANCE = 0.3
MISREAD_CHANCE = 0.15  # share of passes thrown without checking the lane
OUTLET_READY = 3.0  # feet from the outlet spot: the 1 is there to take it


def run_offense(state: GameState, rng: random.Random, team: Team,
                every: int = DECISION_EVERY, shoot_chance: float = SHOOT_CHANCE) -> list[Command]:
    if state.offense is not team:
        return []
    if isinstance(state.ball, BallOut):
        throw = autopilot_throw(state, TICK_HZ)
        return [] if throw is None else [throw]
    if not isinstance(state.ball, BallHeld):
        return []
    holder = state.player(state.ball.holder)
    outlet = _outlet(state, holder.id)
    if outlet is not None:
        return [outlet]
    if state.tick % every != 0:
        return []
    if rng.random() < shoot_chance and in_frontcourt(state, holder):
        return [Shoot(holder.id)]
    teammates = [p.id for p in state.team(team) if p.id != holder.id]
    if rng.random() < MISREAD_CHANCE:
        return [Pass(holder.id, rng.choice(teammates))]
    safe = [t for t in teammates if lane_risk(state, holder.id, t, TICK_HZ) is None]
    return [Pass(holder.id, rng.choice(safe or teammates))]


def _outlet(state: GameState, holder: str) -> Pass | None:
    """The outlet pass, if it is on and the 1 is there for it with a clean lane."""
    if not wants_outlet(state):
        return None
    one = state.player(outlet_man(state.offense))
    spot = outlet_spot(state, state.player(holder).position.y)
    if one.position.distance_to(spot) > OUTLET_READY:
        return None
    if lane_risk(state, holder, one.id, TICK_HZ) is not None:
        return None
    return Pass(holder, one.id)


PLAY_RATE = 0.5  # placeholder share of possessions that start with a called play
GLASS_WEIGHTS = {Glass.CRASH: 0.25, Glass.BALANCE: 0.5, Glass.BACK: 0.25}  # placeholder


@dataclass
class OffensiveCoach:
    """Calls a random half-court play (not a transition one) from `playbook` on a
    `play_rate` share of `team`'s possessions, deciding once per possession, when the ball
    has been brought up."""

    team: Team
    play_rate: float = PLAY_RATE
    playbook: dict[str, Play] = field(default_factory=load_playbook)
    glass_weights: dict[Glass, float] = field(default_factory=lambda: dict(GLASS_WEIGHTS))
    last_possession: int = 0

    def call(self, state: GameState, rng: random.Random) -> list[Command]:
        if state.offense is not self.team or state.possession == self.last_possession:
            return []
        if not settled(state):
            return []
        self.last_possession = state.possession
        calls: list[Command] = []
        glass = _pick(self.glass_weights, rng)
        if glass is not state.glass[self.team]:
            calls.append(SetGlass(self.team, glass))
        half_court = [p for p in self.playbook.values() if not p.transition]
        if half_court and rng.random() < self.play_rate:
            calls.append(CallPlay(self.team, rng.choice(half_court)))
        return calls


ZONE_RATE = 0.3  # placeholder share of defensive possessions played in a 2-3 zone
PRESSURE_WEIGHTS = {Pressure.PACK: 0.2, Pressure.NORMAL: 0.6, Pressure.PRESS: 0.2}  # placeholder
COVERAGE_WEIGHTS = {Coverage.DROP: 0.5, Coverage.HEDGE: 0.25, Coverage.SWITCH: 0.25}  # placeholder


@dataclass
class DefensiveCoach:
    """Calls a scheme, a pressure and a screen coverage for `team` once per defensive
    possession.

    `pressure_weights` and `coverage_weights` are the coach's tendencies (placeholders for
    the coach model).
    """

    team: Team
    zone_rate: float = ZONE_RATE
    pressure_weights: dict[Pressure, float] = field(default_factory=lambda: dict(PRESSURE_WEIGHTS))
    coverage_weights: dict[Coverage, float] = field(default_factory=lambda: dict(COVERAGE_WEIGHTS))
    last_possession: int = 0

    def call(self, state: GameState, rng: random.Random) -> list[Command]:
        if state.offense is self.team or state.possession == self.last_possession:
            return []
        self.last_possession = state.possession
        scheme = Scheme.ZONE_2_3 if rng.random() < self.zone_rate else Scheme.MAN
        pressure = _pick(self.pressure_weights, rng)
        coverage = _pick(self.coverage_weights, rng)
        calls: list[Command] = []
        if scheme is not state.calls[self.team]:
            calls.append(SetDefense(self.team, scheme))
        if pressure is not state.calls.pressure(self.team):
            calls.append(SetPressure(self.team, pressure))
        if coverage is not state.calls.coverage(self.team):
            calls.append(SetCoverage(self.team, coverage))
        return calls


def _pick(weights: dict, rng: random.Random):
    options = list(weights)
    return rng.choices(options, weights=[weights[o] for o in options])[0]


@dataclass
class Computer:
    """Every decision for `team`, as commands: its defensive coach, its offensive coach and
    the on-ball play, in that order."""

    team: Team
    defense: DefensiveCoach | None = None
    offense: OffensiveCoach | None = None

    def __post_init__(self) -> None:
        self.defense = self.defense or DefensiveCoach(self.team)
        self.offense = self.offense or OffensiveCoach(self.team)

    def commands(self, state: GameState, rng: random.Random) -> list[Command]:
        return (self.defense.call(state, rng) + self.offense.call(state, rng)
                + run_offense(state, rng, self.team))
