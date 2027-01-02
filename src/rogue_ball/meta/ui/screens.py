"""What each screen says: a title, rows of cells, and the keys it takes. Pure; no pygame."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from itertools import zip_longest

from rogue_ball.meta.manager import COMPOSITIONS, small_to_big
from rogue_ball.meta.market import Pickup
from rogue_ball.meta.model import FIVE, Change, Club, Coach, Matchup, Person
from rogue_ball.meta.outline import GROUPS, outline
from rogue_ball.meta.run import RunState
from rogue_ball.meta.tournament import ROUNDS

GO_ON = "return"  # pygame's name for enter
WIN = "w"  # for testing: a won game without playing it
MOVES_SHOWN = 5  # of one player's rating changes: as many as fit across the window
COACH, PASS, BACK = "c", "p", "b"  # keys
COACH_TRAITS = ("communication", "motor", "execution", "scouting")


@dataclass(frozen=True)
class Chart:
    """A spider plot: a name, and how far out (0..1) its shape reaches on each axis."""

    name: str
    axes: dict[str, float]
    marked: bool = False


@dataclass(frozen=True)
class Screen:
    title: str
    rows: tuple[tuple[str, ...], ...]  # the first cell labels the row
    hint: str
    keys: tuple[str, ...]  # the keys that answer it
    charts: tuple[Chart, ...] = ()  # side by side, under the rows
    notes: bool = False  # a row without a label is a note on the one above, drawn dim
    marked: tuple[int, ...] = ()  # the columns chosen; the labels are column 0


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


def player_screen(candidates: Sequence[Person], drafted: Sequence[Person],
                  looking: int | None = None) -> Screen:
    """Candidates side by side by outline, no numbers; `looking` is the one marked."""
    charts = tuple(Chart(f"{i + 1}  {p.name}", outline(p), marked=i == looking)
                   for i, p in enumerate(candidates))
    keys = tuple(str(i + 1) for i in range(len(candidates)))
    return Screen(f"Draft a {candidates[0].position} (player {len(drafted) + 1} of 5)", (),
                  f"1-{len(candidates)} look    "
                  + ("ENTER draft    " if looking is not None else "") + "Q quit",
                  keys if looking is None else (*keys, GO_ON), charts)


def drafted_screen(person: Person) -> Screen:
    """The ratings behind his outline, a column to an axis."""
    body = person.physique
    physical = (f"height {_height(body.height_in)}", f"wingspan {_height(body.wingspan_in)}",
                f"weight {body.weight_lb:.0f} lb", f"speed {body.max_speed:.1f} ft/s",
                f"burst {body.acceleration:.0f} ft/s²")
    columns = [physical if axis == "physical" else
               tuple(f"{n.replace('_', ' ')} {_percent(person.ratings[n])}"
                     for n in names if n in person.ratings) for axis, names in GROUPS.items()]
    return Screen(f"Drafted: {person.name}, {person.position}",
                  (("", *GROUPS), *(("", *row) for row in zip_longest(*columns, fillvalue=""))),
                  "ENTER go on    Q quit", (GO_ON,))


def coach_screen(candidates: Sequence[Coach]) -> Screen:
    rows = [("", *(f"{i}  {c.name}" for i, c in enumerate(candidates, start=1)))]
    rows += [(trait, *(_percent(getattr(c, trait)) for c in candidates))
             for trait in COACH_TRAITS]
    return _pick("Hire a coach", rows, len(candidates))


def _keys(count: int) -> tuple[str, ...]:
    return tuple(str(i) for i in range(1, count + 1))


def _squad_rows(people: Sequence[Person]) -> list[tuple[str, ...]]:
    """A column to a person: who he is and every rating."""
    first, last = zip(*(p.name.split(" ", 1) for p in people), strict=True)
    rated = [n for names in GROUPS.values() for n in names if n in people[0].ratings]
    return [("", *first), ("", *last),
            ("position", *(p.position for p in people)),
            ("height", *(_height(p.physique.height_in) for p in people)),
            ("speed (ft/s)", *(f"{p.physique.max_speed:.1f}" for p in people)),
            ("overall", *(_percent(p.overall) for p in people)),
            *((n.replace("_", " "), *(_percent(p.ratings[n]) for p in people)) for n in rated)]


def _sides(theirs: int, yours: int) -> tuple[str, ...]:
    return ("", "them", *[""] * (theirs - 1), "you", *[""] * (yours - 1))


def pickup_screen(club: Club, beaten: Club, looking: Pickup | None, swap: bool) -> Screen:
    """Everyone they have beside everyone you have, or the two coaches. The title says what
    enter does with `looking`."""
    them = small_to_big(beaten.players)
    keys, marked = _keys(len(them)), ()
    title = f"{'Swap with' if swap else 'Take one from'} {beaten.name}'s club"
    if looking and looking.coach:
        title, marked = f"Hire {beaten.coach.name}, let {club.coach.name} go", (1,)
        rows = [_sides(1, 1), ("", beaten.coach.name, club.coach.name),
                *((t, _percent(getattr(beaten.coach, t)), _percent(getattr(club.coach, t)))
                  for t in COACH_TRAITS)]
    else:
        rows = [_sides(len(them), len(club.players)), ("", *keys),
                *_squad_rows([*them, *small_to_big(club.players)])]
        if looking and looking.player:
            him = beaten.player(looking.player)
            title, marked = f"{'Swap for' if swap else 'Take'} {him.name}", (them.index(him) + 1,)
        elif looking:
            title = "Pass"
    return Screen(title, tuple(rows),
                  f"1-{len(them)} look    C coach    P pass    "
                  + ("ENTER confirm    " if looking else "") + "Q quit",
                  (*keys, COACH, PASS, *((GO_ON,) if looking else ())), marked=marked)


def leaving_screen(club: Club, beaten: Club, pick: Pickup) -> Screen:
    """Who goes the other way in a swap: the one you get beside everyone you have."""
    him, yours = beaten.player(pick.player), small_to_big(club.players)
    keys = _keys(len(yours))
    leaves = club.player(pick.leaves) if pick.leaves else None
    return Screen(f"Swap {leaves.name if leaves else '...'} for {him.name}",
                  (_sides(1, len(yours)), ("", "", *keys), *_squad_rows([him, *yours])),
                  f"1-{len(yours)} look    B back    "
                  + ("ENTER confirm    " if leaves else "") + "Q quit",
                  (*keys, BACK, *((GO_ON,) if leaves else ())),
                  marked=(1, *((yours.index(leaves) + 2,) if leaves else ())))


def lineup_screen(squad: Sequence[Person], starting: Collection[str]) -> Screen:
    """Who starts. Enter answers only with exactly five."""
    keys, ready = _keys(len(squad)), len(starting) == FIVE
    return Screen(f"Your lineup: {len(starting)} of {FIVE}",
                  (("", *keys), ("", *("starts" if p.id in starting else "bench" for p in squad)),
                   *_squad_rows(squad)),
                  f"1-{len(squad)} start or bench    "
                  + ("ENTER confirm    " if ready else "") + "Q quit",
                  (*keys, *((GO_ON,) if ready else ())),
                  marked=tuple(i for i, p in enumerate(squad, start=1) if p.id in starting))


def tip_off_screen(round_index: int, game: Matchup) -> Screen:
    """Both fives by slot: your slot numbers are the keys that pass to them."""
    rows = [("", "you", "", f"{game.away.name}'s club", "")]
    for slot, ids in enumerate(zip(game.home_five, game.away_five, strict=True), start=1):
        you, them = game.home.player(ids[0]), game.away.player(ids[1])
        rows.append((str(slot), you.name, f"{you.position} {_percent(you.overall)}",
                     them.name, f"{them.position} {_percent(them.overall)}"))
    rows.append(("coach", game.home.coach.name, "", game.away.coach.name, ""))
    return Screen(ROUNDS[round_index].capitalize(), tuple(rows),
                  "ENTER tip off (quitting the game forfeits it)    W win it (test)    Q quit",
                  (GO_ON, WIN))


def winning_screen() -> Screen:
    """While the computer plays your game until you win it."""
    return Screen("Winning it...", (), "", ())


def results_screen(state: RunState) -> Screen:
    """The round just played."""
    def name(club_id: str) -> str:
        return "YOU" if club_id == state.yours else state.club(club_id).name
    rows = [("forfeit" if g.forfeited_by else "",
             name(g.home), str(g.home_points), name(g.away), str(g.away_points))
            for g in state.rounds[-1]]
    title = ("You won the tournament" if state.champion == state.yours
             else "You are through" if state.alive else "You are out")
    return Screen(f"{title}: {ROUNDS[len(state.rounds) - 1]} results", tuple(rows),
                  "ENTER go on    Q quit", (GO_ON,))


def growth_screen(state: RunState) -> Screen:
    """How the last round moved your players: a line of ratings each, the reasons under it."""
    changes = state.changes[len(state.rounds) - 1]
    rows: list[tuple[str, ...]] = []
    for person in state.club(state.yours).players:
        moves = [m for c in changes if c.person == person.id and (m := _move(person, c))]
        moves = sorted(moves, key=lambda m: m[0], reverse=True)[:MOVES_SHOWN]
        if moves:
            rows += [(person.name, *(rating for _, rating, _ in moves)),
                     ("", *(because for _, _, because in moves)), ("",)]
    return Screen(f"Your players after the {ROUNDS[len(state.rounds) - 1]}",
                  tuple(rows[:-1]) or (("", "No ratings changed"),),
                  "ENTER go on    Q quit", (GO_ON,), notes=bool(rows))


def _move(person: Person, change: Change) -> tuple[float, str, str] | None:
    """Its size in the last digit shown, the new rating with its move, and why. None if the
    number shown is the same. `person` is as he is after the change."""
    if change.trait == "max_speed":
        new = person.physique.max_speed
        now, before = round(new, 1), round(new - change.amount, 1)
        size, text = 10 * abs(now - before), f"top speed {now:.1f} ft/s ({now - before:+.1f})"
    else:
        new = person.ratings[change.trait]
        now, before = int(_percent(new)), int(_percent(new - change.amount))
        name = change.trait.replace("_", " ")
        size, text = abs(now - before), f"{name} {now} ({now - before:+d})"
    return (size, text, change.because) if now != before else None
