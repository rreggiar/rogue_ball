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
    man_seen: Point | None = None  # man defenders: where they last saw their man
    unseen_ticks: int = 0  # man defenders: ticks since they last saw their man
    route: tuple[Point, ...] = ()  # waypoints after `target`, taken in order on arrival


@dataclass(frozen=True)
class BallHeld:
    holder: str


@dataclass(frozen=True)
class LaneRead:
    """A defender jumping a pass: he heads for `point`, which the ball passes at `tick`."""

    defender: str
    point: Point
    tick: int


@dataclass(frozen=True)
class BallInFlight:
    passer: str
    receiver: str
    start: Point
    end: Point
    launch_tick: int
    arrival_tick: int
    read: LaneRead | None = None


@dataclass(frozen=True)
class BallShot:
    """A shot in the air. The outcome is rolled at release and revealed on arrival."""

    shooter: str
    start: Point
    end: Point  # the rim
    launch_tick: int
    arrival_tick: int
    made: bool
    points: int


Ball = BallHeld | BallInFlight | BallShot


@dataclass(frozen=True)
class Score:
    home: int = 0
    away: int = 0

    def __getitem__(self, team: Team) -> int:
        return self.home if team is Team.HOME else self.away

    def add(self, team: Team, points: int) -> "Score":
        if team is Team.HOME:
            return Score(self.home + points, self.away)
        return Score(self.home, self.away + points)


class Scheme(StrEnum):
    """Defensive scheme a team can call."""

    MAN = "man"
    ZONE_2_3 = "2-3 zone"


@dataclass(frozen=True)
class DefenseCalls:
    """The scheme each team plays when it is on defense."""

    home: Scheme = Scheme.MAN
    away: Scheme = Scheme.MAN

    def __getitem__(self, team: Team) -> Scheme:
        return self.home if team is Team.HOME else self.away

    def set(self, team: Team, scheme: Scheme) -> "DefenseCalls":
        if team is Team.HOME:
            return DefenseCalls(scheme, self.away)
        return DefenseCalls(self.home, scheme)


@dataclass(frozen=True)
class GameState:
    tick: int
    players: tuple[Player, ...]
    ball: Ball
    offense: Team
    basket: Point  # the rim the offense attacks
    score: Score = Score()
    possession: int = 1  # count of possessions so far, starting at 1
    calls: DefenseCalls = DefenseCalls()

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
