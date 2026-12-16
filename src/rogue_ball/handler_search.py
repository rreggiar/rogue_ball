"""Calling the team's ball handlers from the keyboard, in two levels. Pure; no pygame.

    ,            open the menu (bound in the keymap); the game pauses while it is open
    1-5          the primary handler's slot, then the secondary's (any other slot)
    enter / tab  keep the current one at this level
    backspace    go back to the primary
    escape       close without changing anything

The handlers are a standing call, on offense or defense: the primary is the outlet man and
receives the throw-ins; the secondary receives when the primary takes it out.
"""

from dataclasses import dataclass

from rogue_ball.input import CallHandlers
from rogue_ball.options import Option

SLOTS = range(1, 6)


@dataclass(frozen=True)
class HandlerSearch:
    primary: int | None = None  # the primary taken, while the secondary is being chosen


@dataclass(frozen=True)
class Picked:
    search: HandlerSearch | None  # None: the menu is closed
    call: CallHandlers | None = None  # set when both handlers are taken


def _slot(key: str, keep: int) -> int | None:
    if key in ("return", "tab"):
        return keep
    if len(key) == 1 and key.isdigit() and int(key) in SLOTS:
        return int(key)
    return None


def press(search: HandlerSearch, key: str, current: tuple[int, int]) -> Picked:
    """Apply one key press (`key` as pygame names it); `current` is the call on now."""
    if key == "escape":
        return Picked(None)
    if search.primary is None:
        slot = _slot(key, current[0])
        return Picked(HandlerSearch(slot) if slot is not None else search)
    if key == "backspace":
        return Picked(HandlerSearch())
    keep = current[1] if current[1] != search.primary else current[0]
    slot = _slot(key, keep)
    if slot is None or slot == search.primary:
        return Picked(search)
    return Picked(None, CallHandlers(search.primary, slot))


def search_panel(search: HandlerSearch, current: tuple[int, int]) -> tuple[str, list[Option]]:
    """Title and key + label lines for the HUD while the menu is open."""
    if search.primary is None:
        rows = [Option(str(s), f"{s} (current)" if s == current[0] else str(s)) for s in SLOTS]
        return "primary handler?", [*rows, Option("esc", "cancel")]
    rows = [Option(str(s), f"{s} (current)" if s == current[1] else str(s))
            for s in SLOTS if s != search.primary]
    return (f"primary {search.primary}; secondary handler?",
            [*rows, Option("bksp", "back"), Option("esc", "cancel")])
