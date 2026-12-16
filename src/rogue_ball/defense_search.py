"""Making a defensive call from the keyboard, nested or by name. Pure; no pygame.

    :            open the menu (bound in the keymap); the game pauses while it is open
    1-9          take that row: a group (scheme, pressure, screens, ...), then a call in it
    letters      search every call by name: names that start with the text, then containing it
    enter / tab  take the top row
    backspace    undo the last letter, or go back a level
    escape       close without changing anything

"double a man" and "deny a man" ask whom next: 1-5, their player in that slot. Every call here is a
standing call, so the menu works on offense too (it holds for the next defense). The
single-key calls in the keymap still work alongside it.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from rogue_ball.input import (
    CallBreakDefense,
    CallCoverage,
    CallDefense,
    CallDeny,
    CallDouble,
    CallHelp,
    CallPressure,
    SimAction,
)
from rogue_ball.options import Option
from rogue_ball.play_search import SHOWN, SLOTS, matches
from rogue_ball.sim.state import BreakDefense, Coverage, DefenseCalls, Help, Pressure, Scheme, Team

DOUBLE_A_MAN, DENY_A_MAN = "double a man", "deny a man"  # the calls that ask whom
WHOM = {DOUBLE_A_MAN: ("double whom?", CallDouble, DefenseCalls.double),
        DENY_A_MAN: ("deny whom?", CallDeny, DefenseCalls.deny)}


@dataclass(frozen=True)
class DefenseSearch:
    query: str = ""
    group: str | None = None  # the group taken, while its calls are listed
    asking: str | None = None  # a call in WHOM taken: asking whom


@dataclass(frozen=True)
class Picked:
    search: DefenseSearch | None  # None: the menu is closed
    call: SimAction | None = None  # set when a call is made


def groups(calls: DefenseCalls, team: Team) -> dict[str, list[tuple[str, SimAction | None, bool]]]:
    """Each group's calls as (name, action, current); `action` None asks whom (WHOM)."""
    return {
        "scheme": [(str(s), CallDefense(s), s is calls[team]) for s in Scheme],
        "pressure": [(str(p), CallPressure(p), p is calls.pressure(team)) for p in Pressure],
        "screens": [(f"{c} screens", CallCoverage(c), c is calls.coverage(team))
                    for c in Coverage],
        "break": [(f"break: {b}", CallBreakDefense(b), b is calls.break_defense(team))
                  for b in BreakDefense],
        "help": [(f"help: {h}", CallHelp(h), h is calls.help(team)) for h in Help],
        "double": [(DOUBLE_A_MAN, None, calls.double(team) is not None),
                   ("no double", CallDouble(None), calls.double(team) is None)],
        "deny": [(DENY_A_MAN, None, calls.deny(team) is not None),
                 ("no deny", CallDeny(None), calls.deny(team) is None)],
    }


def _rows(search: DefenseSearch, calls: DefenseCalls,
          team: Team) -> list[tuple[str, SimAction | None, bool]]:
    """What the current level lists: groups (no action), a group's calls, or search hits."""
    by_group = groups(calls, team)
    if search.query:
        every = {name: (name, action, current)
                 for listed in by_group.values() for name, action, current in listed}
        return [every[name] for name in matches(list(every), search.query)][:SHOWN]
    if search.group is not None:
        return by_group[search.group]
    return [(g, None, False) for g in by_group]


def _take(search: DefenseSearch, row: tuple[str, SimAction | None, bool]) -> Picked:
    name, action, _ = row
    if action is not None:
        return Picked(None, action)
    if name in WHOM:
        return Picked(replace(search, asking=name))
    return Picked(DefenseSearch(group=name))  # a group


def press(search: DefenseSearch, key: str, text: str, calls: DefenseCalls,
          team: Team) -> Picked:
    """Apply one key press (`key` as pygame names it, `text` the character it types)."""
    if key == "escape":
        return Picked(None)
    if search.asking is not None:
        if key == "backspace":
            return Picked(replace(search, asking=None))
        call = WHOM[search.asking][1]
        return Picked(None, call(int(key))) if key in SLOTS else Picked(search)
    rows = _rows(search, calls, team)
    if key == "backspace":
        if search.query:
            return Picked(replace(search, query=search.query[:-1]))
        return Picked(DefenseSearch())
    if key in ("return", "tab"):
        return _take(search, rows[0]) if rows else Picked(search)
    if len(key) == 1 and key.isdigit():
        row = int(key) - 1
        return _take(search, rows[row]) if 0 <= row < len(rows) else Picked(search)
    if len(text) == 1 and (text.isalpha() or text in " -:"):
        return Picked(replace(search, query=search.query + text.lower(), group=None))
    return Picked(search)


def search_panel(search: DefenseSearch, calls: DefenseCalls,
                 team: Team) -> tuple[str, Sequence[Option]]:
    """Title and key + label lines for the HUD while the menu is open."""
    if search.asking is not None:
        title, _, current_of = WHOM[search.asking]
        current = current_of(calls, team)
        rows = [Option(s, f"their {s} (current)" if current == int(s) else f"their {s}")
                for s in SLOTS]
        return title, [*rows, Option("bksp", "back"), Option("esc", "cancel")]
    rows = [Option(str(i), f"{name} (current)" if current else name)
            for i, (name, _, current) in enumerate(_rows(search, calls, team), start=1)]
    if not rows:
        rows = [Option("", "no call matches")]
    back = [Option("bksp", "back")] if search.group is not None else []
    title = f"defense: {search.group}" if search.group else f"defense: {search.query}_"
    return title, [*rows, *back, Option("esc", "cancel")]
