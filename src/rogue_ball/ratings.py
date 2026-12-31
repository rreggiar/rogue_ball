"""The ratings overview shown on the pause screen: every player's profile and body, in
columns grouped by what they drive in the sim. Pure; no pygame (render/ratings.py draws it).

Profile ratings are league percentiles in 0..1 (sim/profile.py) and are shown as 0-99,
so 50 is a league-average player. Body columns are shown in real units (feet-inches, ft/s)
and graded against the league's spread of bodies (sim/setup.py ARCHETYPES), on the same
percentile-like scale, so every cell carries one above/below-average grade.
"""

import math
import statistics
from dataclasses import dataclass
from enum import Enum

from rogue_ball.sim.profile import AVERAGE, RATING_SD
from rogue_ball.sim.setup import (
    ARCHETYPES,
    HEIGHT_SD,
    SPEED_ATHLETICISM,
    SPEED_SIZE,
    WINGSPAN_SD,
)
from rogue_ball.sim.state import GameState, Player, Team


@dataclass(frozen=True)
class Column:
    label: str  # short header
    field: str  # a Profile field, or "height" / "wingspan" / "speed"


# Grouped by what each rating drives (grep sim/ for `profile.<field>`).
GROUPS: tuple[tuple[str, tuple[Column, ...]], ...] = (
    ("shooting", (Column("3PT", "three"), Column("MID", "mid"), Column("MOV", "moving"),
                  Column("CNF", "confidence"), Column("FIN", "finishing"))),
    ("ball", (Column("HDL", "handle"), Column("PAS", "passing"), Column("TOS", "toss"),
              Column("HND", "hands"), Column("CMP", "composure"))),
    ("defense", (Column("OBD", "on_ball_d"), Column("CON", "contest"), Column("AWR", "awareness"),
                 Column("DSC", "discipline"), Column("MTR", "motor"))),
    ("bigs", (Column("REB", "rebounding"), Column("SCR", "screening"), Column("PST", "post"),
              Column("STR", "strength"))),
    ("body", (Column("HT", "height"), Column("WS", "wingspan"), Column("SPD", "speed"))),
)
BODY_FIELDS = ("height", "wingspan", "speed")
POSITIONS = {1: "PG", 2: "SG", 3: "SF", 4: "PF", 5: "C"}


class Grade(Enum):
    """How a value sits against the league. Thresholds are on the 0..1 percentile scale."""

    ELITE = "elite"  # >= 0.80: about 1 player in 20
    ABOVE = "above"  # >= 0.60
    AVERAGE = "average"
    BELOW = "below"  # <= 0.40
    POOR = "poor"  # <= 0.20


def grade(level: float) -> Grade:
    if level >= 0.80:
        return Grade.ELITE
    if level >= 0.60:
        return Grade.ABOVE
    if level <= 0.20:
        return Grade.POOR
    if level <= 0.40:
        return Grade.BELOW
    return Grade.AVERAGE


def _body_spread(values: list[float], sampled_sd: float) -> tuple[float, float]:
    """League mean and SD of a body measure: the slots' archetypes plus each player's draw."""
    return statistics.mean(values), math.sqrt(statistics.pvariance(values) + sampled_sd ** 2)


_KINDS = list(ARCHETYPES.values())
LEAGUE_BODY: dict[str, tuple[float, float]] = {  # field -> (mean, sd)
    "height": _body_spread([k.body.height_in for k in _KINDS], HEIGHT_SD),
    "wingspan": _body_spread([k.body.wingspan_in for k in _KINDS],
                             math.hypot(HEIGHT_SD, WINGSPAN_SD)),
    "speed": _body_spread([k.max_speed for k in _KINDS],
                          statistics.mean(k.max_speed for k in _KINDS)
                          * math.hypot(SPEED_ATHLETICISM, SPEED_SIZE)),
}


@dataclass(frozen=True)
class Cell:
    text: str
    level: float  # 0..1 on the percentile scale: the bar's length
    grade: Grade


@dataclass(frozen=True)
class Row:
    label: str  # "1 PG"
    team: Team
    cells: tuple[Cell, ...]  # in column order


@dataclass(frozen=True)
class Table:
    groups: tuple[tuple[str, int], ...]  # (group label, how many columns)
    columns: tuple[str, ...]  # column headers
    teams: tuple[tuple[str, Team, tuple[Row, ...]], ...]  # (heading, team, its five rows)


def score(rating: float) -> int:
    """A 0..1 rating on the familiar 0-99 scale: 50 is league average."""
    return min(99, max(0, round(rating * 100)))


def feet_inches(inches: float) -> str:
    feet, rest = divmod(round(inches), 12)
    return f"{feet}'{rest}\""


def body_level(field: str, value: float) -> float:
    """A body measure on the 0..1 percentile scale, with the profile ratings' spread."""
    mean, sd = LEAGUE_BODY[field]
    return min(1.0, max(0.0, AVERAGE + RATING_SD * (value - mean) / sd))


def cell(player: Player, field: str) -> Cell:
    if field == "height":
        value, text = player.body.height_in, feet_inches(player.body.height_in)
    elif field == "wingspan":
        value, text = player.body.wingspan_in, feet_inches(player.body.wingspan_in)
    elif field == "speed":
        value, text = player.max_speed, f"{player.max_speed:.1f}"
    else:
        rating = getattr(player.profile, field)
        return Cell(str(score(rating)), rating, grade(rating))
    level = body_level(field, value)
    return Cell(text, level, grade(level))


def row(player: Player) -> Row:
    slot = int(player.id.split("-")[1])
    return Row(f"{slot} {POSITIONS.get(slot, '')}".strip(), player.team,
               tuple(cell(player, c.field) for _, cols in GROUPS for c in cols))


def ratings_table(state: GameState, user_team: Team) -> Table:
    """Both teams, the user's first, each player in slot order."""
    teams = []
    for team in (user_team, user_team.opponent):
        heading = f"{team} (you)" if team is user_team else str(team)
        teams.append((heading.upper(), team, tuple(row(p) for p in state.team(team))))
    return Table(groups=tuple((name, len(cols)) for name, cols in GROUPS),
                 columns=tuple(c.label for _, cols in GROUPS for c in cols),
                 teams=tuple(teams))


@dataclass(frozen=True)
class Layout:
    """Where the panel and its columns go, in pixels."""

    left: int
    top: int
    width: int
    height: int
    column_x: tuple[int, ...]  # left edge of each column
    group_x: tuple[tuple[int, int], ...]  # (left, right) of each group's columns


NAME_WIDTH = 64  # the "1 PG" column
COLUMN_WIDTH = 46  # a number over its bar
GROUP_GAP = 14  # extra space between groups
PADDING = 16
HEADER_LINES = 3  # title, group names, column headers
FOOTER_LINES = 2  # gap, legend


def layout(table: Table, window: tuple[int, int], line_height: int) -> Layout:
    """Centre the panel in the window: one line per player and per team heading."""
    column_x, group_x = [], []
    x = PADDING + NAME_WIDTH
    for _, count in table.groups:
        start = x
        for _ in range(count):
            column_x.append(x)
            x += COLUMN_WIDTH
        group_x.append((start, x))
        x += GROUP_GAP
    width = x - GROUP_GAP + PADDING
    lines = HEADER_LINES + sum(1 + len(rows) for _, _, rows in table.teams) + FOOTER_LINES
    height = 2 * PADDING + lines * line_height
    left, top = (window[0] - width) // 2, (window[1] - height) // 2
    return Layout(left, top, width, height,
                  tuple(left + cx for cx in column_x),
                  tuple((left + a, left + b) for a, b in group_x))


def legend(toggle_key: str | None) -> str:
    """The panel's footer: how to read a cell, and the key that hides the panel."""
    text = "50 = league average   80+ elite   60+ above   40- below   20- poor"
    return text + (f"   {toggle_key.upper()} hide" if toggle_key else "")
