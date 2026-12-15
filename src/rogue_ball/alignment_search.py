"""Setting the team's alignment by name, from the keyboard. Pure; no pygame.

    a            open the search (bound in the keymap)
    letters      narrow it: names that start with the text first, then names containing it
    enter / tab  take the top match
    backspace    undo the last letter
    escape       close without changing anything

Unlike a play, an alignment is a standing call: it is set on offense or on defense (for
the next possession) and lasts until it is set again.
"""

from collections.abc import Sequence
from dataclasses import dataclass, replace

from rogue_ball.input import CallAlignment
from rogue_ball.options import Option
from rogue_ball.play_search import SHOWN, matches


@dataclass(frozen=True)
class AlignmentSearch:
    query: str = ""


@dataclass(frozen=True)
class Picked:
    search: AlignmentSearch | None  # None: the search is closed
    call: CallAlignment | None = None  # set when an alignment is taken


def press(search: AlignmentSearch, key: str, text: str, names: Sequence[str]) -> Picked:
    """Apply one key press (`key` as pygame names it, `text` the character it types)."""
    if key == "escape":
        return Picked(None)
    if key == "backspace":
        return Picked(replace(search, query=search.query[:-1]))
    if key in ("return", "tab"):
        found = matches(names, search.query)
        return Picked(None, CallAlignment(found[0])) if found else Picked(search)
    if len(text) == 1 and (text.isalpha() or text in " -"):
        return Picked(replace(search, query=search.query + text.lower()))
    return Picked(search)


def search_panel(search: AlignmentSearch, names: Sequence[str],
                 current: str) -> tuple[str, list[Option]]:
    """Title and key + label lines for the HUD while the search is open."""
    found = matches(names, search.query)[:SHOWN]
    rows = [Option("enter" if i == 0 else "", f"{n} (current)" if n == current else n)
            for i, n in enumerate(found)]
    if not found:
        rows = [Option("", "no alignment matches")]
    return f"alignment: {search.query}_", [*rows, Option("esc", "cancel")]
