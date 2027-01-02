"""What each screen says: a title, rows of cells, and the keys it takes. Pure; no pygame."""

from collections.abc import Sequence
from dataclasses import dataclass

from rogue_ball.meta.manager import COMPOSITIONS
from rogue_ball.meta.model import Coach, Matchup, Person
from rogue_ball.meta.run import RunState
from rogue_ball.meta.tournament import ROUNDS

GO_ON = "return"  # pygame's name for enter


@dataclass(frozen=True)
class Screen:
    title: str
    rows: tuple[tuple[str, ...], ...]  # the first cell labels the row
    hint: str
    keys: tuple[str, ...]  # the keys that answer it


def _pick(title: str, rows: Sequence[tuple[str, ...]], count: int) -> Screen:
    return Screen(title, tuple(rows), f"1-{count} choose    Q quit",
                  tuple(str(i) for i in range(1, count + 1)))


def _percent(rating: float) -> str:
    return f"{100 * rating:.0f}"


def _height(inches: float) -> str:
    feet, rest = divmod(round(inches), 12)
    return f"{feet}'{rest}\""


def composition_screen() -> Screen:
    rows = [("", "guards", "wings", "bigs")]
    rows += [(str(i), *map(str, c)) for i, c in enumerate(COMPOSITIONS, start=1)]
    return _pick("Build your club", rows, len(COMPOSITIONS))


def player_screen(candidates: Sequence[Person], drafted: Sequence[Person]) -> Screen:
    """Candidates side by side, one rating to a row."""
    rows = [("", *(f"{i}  {p.name}" for i, p in enumerate(candidates, start=1))),
            ("height", *(_height(p.physique.height_in) for p in candidates)),
            ("overall", *(_percent(p.overall) for p in candidates))]
    rows += [(name.replace("_", " "), *(_percent(p.ratings[name]) for p in candidates))
             for name in candidates[0].ratings]
    return _pick(f"Draft a {candidates[0].position} (player {len(drafted) + 1} of 5)",
                 rows, len(candidates))


def coach_screen(candidates: Sequence[Coach]) -> Screen:
    rows = [("", *(f"{i}  {c.name}" for i, c in enumerate(candidates, start=1)))]
    rows += [(trait, *(_percent(getattr(c, trait)) for c in candidates))
             for trait in ("communication", "motor", "execution", "scouting")]
    return _pick("Hire a coach", rows, len(candidates))


def tip_off_screen(round_index: int, game: Matchup) -> Screen:
    """Both fives by slot: your slot numbers are the keys that pass to them."""
    rows = [("", "you", "", "them", "")]
    for slot, ids in enumerate(zip(game.home_five, game.away_five, strict=True), start=1):
        you, them = game.home.player(ids[0]), game.away.player(ids[1])
        rows.append((str(slot), you.name, f"{you.position} {_percent(you.overall)}",
                     them.name, f"{them.position} {_percent(them.overall)}"))
    rows.append(("coach", game.home.coach.name, "", game.away.coach.name, ""))
    return Screen(ROUNDS[round_index].capitalize(), tuple(rows), "ENTER tip off    Q quit", (GO_ON,))


def results_screen(state: RunState) -> Screen:
    """The round just played."""
    def name(club_id: str) -> str:
        return "YOU" if club_id == state.yours else state.club(club_id).coach.name
    rows = [("", name(g.home), str(g.home_points), name(g.away), str(g.away_points))
            for g in state.rounds[-1]]
    title = ("You won the tournament" if state.champion == state.yours
             else "You are through" if state.alive else "You are out")
    return Screen(f"{title}: {ROUNDS[len(state.rounds) - 1]} results", tuple(rows),
                  "ENTER go on    Q quit", (GO_ON,))
