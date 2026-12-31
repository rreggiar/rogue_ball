"""The box score: per-player counting stats folded from the sim's events. Pure; no pygame
(render/box_score.py draws it).

Only what the event stream records is counted:
  PTS, FG (made-attempted), 3P   ShotTaken (an attempt, blocked or not; a fouled miss is
                                 none) and ShotMade
  FT (made-attempted)            FreeThrow: a technical's or a fouled shooter's
  REB                            Rebound, offensive or defensive
  AST                            Assisted, to the passer (sim/assists.py)
  STL                            PassStolen and BallStripped, to the defender
  TO                             PassStolen (the passer), BallStripped (the holder),
                                 ShotClockViolation (the holder), FiveSeconds (the inbounder),
                                 ThreeSeconds (the man in the lane), OutOfBounds and
                                 Backcourt (the holder), Charge (the holder),
                                 LooseBallRecovered by the
                                 defense (the passer of the loose pass)
"""

from collections.abc import Iterable
from dataclasses import dataclass, field

from rogue_ball.fastcopy import replace
from rogue_ball.sim.events import (
    Assisted,
    Backcourt,
    BallStripped,
    Charge,
    Event,
    FiveSeconds,
    FreeThrow,
    LooseBallRecovered,
    OutOfBounds,
    PassStolen,
    Rebound,
    ShotClockViolation,
    ShotMade,
    ShotTaken,
    ThreeSeconds,
)
from rogue_ball.sim.state import GameState, Team

THREE_ZONES = ("corner3", "three")  # sim/shooting.py's zones behind the arc
COLUMNS = ("PTS", "FG", "3P", "FT", "REB", "AST", "STL", "TO")


@dataclass(frozen=True)
class Line:
    """One player's counting stats."""

    pts: int = 0
    fgm: int = 0
    fga: int = 0
    tpm: int = 0  # threes made
    tpa: int = 0
    ftm: int = 0
    fta: int = 0
    reb: int = 0
    ast: int = 0
    stl: int = 0
    to: int = 0

    def cells(self) -> tuple[str, ...]:
        """The line as text, in COLUMNS order."""
        return (str(self.pts), f"{self.fgm}-{self.fga}", f"{self.tpm}-{self.tpa}", f"{self.ftm}-{self.fta}",
                str(self.reb), str(self.ast), str(self.stl), str(self.to))


def _added(line: Line, **counts: int) -> Line:
    return replace(line, **{k: getattr(line, k) + v for k, v in counts.items()})


@dataclass(frozen=True)
class BoxScore:
    """Lines by player id; a player with nothing yet has no entry (see `line`)."""

    lines: dict[str, Line] = field(default_factory=dict)

    def line(self, player_id: str) -> Line:
        return self.lines.get(player_id, Line())

    def _credit(self, player_id: str, **counts: int) -> "BoxScore":
        return BoxScore({**self.lines, player_id: _added(self.line(player_id), **counts)})

    def record(self, event: Event) -> "BoxScore":
        """This box score with `event` counted (unchanged for events it doesn't count)."""
        match event:
            case ShotTaken(fouled=True, made=False):
                return self
            case ShotTaken(shooter=shooter, zone=zone):
                return self._credit(shooter, fga=1, tpa=int(zone in THREE_ZONES))
            case ShotMade(shooter=shooter, points=points):
                return self._credit(shooter, pts=points, fgm=1, tpm=int(points == 3))
            case FreeThrow(shooter=shooter, made=made):
                return self._credit(shooter, pts=int(made), ftm=int(made), fta=1)
            case Rebound(player=player):
                return self._credit(player, reb=1)
            case Assisted(passer=passer):
                return self._credit(passer, ast=1)
            case LooseBallRecovered(offensive=False, passer=passer):
                return self._credit(passer, to=1)
            case PassStolen(defender=defender, passer=passer):
                return self._credit(defender, stl=1)._credit(passer, to=1)
            case BallStripped(defender=defender, holder=holder):
                return self._credit(defender, stl=1)._credit(holder, to=1)
            case ShotClockViolation(holder=holder) | Charge(holder=holder):
                return self._credit(holder, to=1)
            case ThreeSeconds(player=player) | OutOfBounds(player=player) | Backcourt(player=player):
                return self._credit(player, to=1)
            case FiveSeconds(inbounder=inbounder):
                return self._credit(inbounder, to=1)
        return self

    def record_all(self, events: Iterable[Event]) -> "BoxScore":
        box = self
        for e in events:
            box = box.record(e)
        return box


@dataclass(frozen=True)
class Row:
    label: str  # the player's number, as on the court
    cells: tuple[str, ...]  # COLUMNS order


@dataclass(frozen=True)
class TeamBox:
    team: Team
    heading: str  # "HOME 12"
    rows: tuple[Row, ...]


def box_table(box: BoxScore, state: GameState) -> tuple[TeamBox, ...]:
    """Both teams' lines, home first, players in roster order."""
    return tuple(
        TeamBox(team, f"{team.value.upper()} {state.score[team]}",
                tuple(Row(p.id.split("-")[1], box.line(p.id).cells()) for p in state.team(team)))
        for team in (Team.HOME, Team.AWAY))
