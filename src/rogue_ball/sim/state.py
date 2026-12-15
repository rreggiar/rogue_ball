"""Immutable game state. Positions in court feet, headings in radians (see court.py)."""

from dataclasses import dataclass
from enum import StrEnum

from rogue_ball.court import Point


class Team(StrEnum):
    HOME = "home"
    AWAY = "away"

    @property
    def opponent(self) -> "Team":
        return Team.AWAY if self is Team.HOME else Team.HOME


@dataclass(frozen=True)
class Player:
    id: str
    team: Team
    position: Point
    heading: float
    target_heading: float
    turn_rate: float  # radians per second
    target: Point  # where the player is trying to go
    velocity: Point  # feet per second, as an (x, y) vector
    max_speed: float  # feet per second
    acceleration: float  # feet per second squared
    assignment: str | None = None  # defenders: the offensive player they guard


@dataclass(frozen=True)
class BallHeld:
    holder: str


@dataclass(frozen=True)
class BallInFlight:
    passer: str
    receiver: str
    start: Point
    end: Point
    launch_tick: int
    arrival_tick: int


Ball = BallHeld | BallInFlight


@dataclass(frozen=True)
class GameState:
    tick: int
    players: tuple[Player, ...]
    ball: Ball
    offense: Team
    basket: Point  # the rim the offense attacks

    def player(self, player_id: str) -> Player:
        for p in self.players:
            if p.id == player_id:
                return p
        raise KeyError(player_id)

    def team(self, team: Team) -> tuple[Player, ...]:
        return tuple(p for p in self.players if p.team is team)


def ball_position(state: GameState) -> Point:
    """Where the ball is at the current tick (straight-line flight between ticks)."""
    ball = state.ball
    if isinstance(ball, BallHeld):
        return state.player(ball.holder).position
    frac = (state.tick - ball.launch_tick) / (ball.arrival_tick - ball.launch_tick)
    frac = min(max(frac, 0.0), 1.0)
    return Point(ball.start.x + (ball.end.x - ball.start.x) * frac,
                 ball.start.y + (ball.end.y - ball.start.y) * frac)
