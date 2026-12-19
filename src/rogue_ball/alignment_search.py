"""Setting the team's alignment from the keyboard, in two levels. Pure; no pygame.

    / o a        open the search (calls menu: offense, alignment); the game pauses while open
    1-9          take that row
    letters      narrow it: names that start with the text first, then names containing it
    enter / tab  take the top row
    backspace    undo the last letter (or, choosing a side, go back to the sets)
    escape       close without changing anything

The first level lists the sets, without their left-hand twins. A set that has one asks
which side next: 1 / r / enter for right, 2 / l for left.

Unlike a play, an alignment is a standing call: it is set on offense or on defense (for
the next possession) and lasts until it is set again.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from rogue_ball.fastcopy import replace
from rogue_ball.input import CallAlignment
from rogue_ball.options import Option
from rogue_ball.sim.alignments import LEFT

SIDES = ("right", "left")
SHOWN = 9  # rows listed at once, numbered 1-9


def matches(names: Sequence[str], query: str) -> list[str]:
    """`names` that start with, then contain, `query`."""
    q = query.strip().lower()
    starts = [name for name in names if name.lower().startswith(q)]
    return starts + [name for name in names if q in name.lower() and name not in starts]


@dataclass(frozen=True)
class AlignmentSearch:
    query: str = ""
    base: str | None = None  # the set taken, while its side is being chosen


@dataclass(frozen=True)
class Picked:
    search: AlignmentSearch | None  # None: the search is closed
    call: CallAlignment | None = None  # set when an alignment is taken


def bases(names: Sequence[str]) -> list[str]:
    """The sets, without their left-hand twins."""
    return [n for n in names if not n.endswith(LEFT)]


def _take(base: str, names: Sequence[str]) -> Picked:
    if base + LEFT in names:
        return Picked(AlignmentSearch(base=base))
    return Picked(None, CallAlignment(base))


def _side(search: AlignmentSearch, key: str) -> Picked:
    if key == "backspace":
        return Picked(AlignmentSearch())
    if key in ("1", "r", "return", "tab"):
        return Picked(None, CallAlignment(search.base))
    if key in ("2", "l"):
        return Picked(None, CallAlignment(search.base + LEFT))
    return Picked(search)


def press(search: AlignmentSearch, key: str, text: str, names: Sequence[str]) -> Picked:
    """Apply one key press (`key` as pygame names it, `text` the character it types)."""
    if key == "escape":
        return Picked(None)
    if search.base is not None:
        return _side(search, key)
    found = matches(bases(names), search.query)[:SHOWN]
    if key == "backspace":
        return Picked(replace(search, query=search.query[:-1]))
    if key in ("return", "tab"):
        return _take(found[0], names) if found else Picked(search)
    if len(key) == 1 and key.isdigit():
        row = int(key) - 1
        return _take(found[row], names) if 0 <= row < len(found) else Picked(search)
    if len(text) == 1 and (text.isalpha() or text in " -"):
        return Picked(replace(search, query=search.query + text.lower()))
    return Picked(search)


def search_panel(search: AlignmentSearch, names: Sequence[str],
                 current: str) -> tuple[str, list[Option]]:
    """Title and key + label lines for the HUD while the menu is open."""
    if search.base is not None:
        on = {search.base: "right", search.base + LEFT: "left"}.get(current)
        rows = [Option(str(i), f"{side} (current)" if side == on else side)
                for i, side in enumerate(SIDES, start=1)]
        return f"{search.base}: which side?", [*rows, Option("bksp", "back"),
                                               Option("esc", "cancel")]
    found = matches(bases(names), search.query)[:SHOWN]
    current_base = current.removesuffix(LEFT)
    rows = [Option(str(i), f"{n} (current)" if n == current_base else n)
            for i, n in enumerate(found, start=1)]
    if not found:
        rows = [Option("", "no alignment matches")]
    return f"alignment: {search.query}_", [*rows, Option("esc", "cancel")]
