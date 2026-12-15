"""Calling a play by name, from the keyboard. Pure; no pygame.

    /            open the menu (bound in the keymap); the game pauses while it is open
    1-9          before any letter: take that row
    letters      narrow it: names that start with the text first, then names containing it
    enter / tab  take the top match
    1-5          after letters: take the top match and name its first screener;
                 once a play is taken: each next screener
    backspace    undo the last letter or screener (back to the search from the first)
    escape       close without calling

A play with no screens is called as soon as it is taken. The ball handler cannot screen,
and nobody screens twice; such a number is ignored.
"""

from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace

from rogue_ball.input import RunPlay
from rogue_ball.options import Option
from rogue_ball.sim.plays import Play
from rogue_ball.sim.state import BallHeld, GameState, Team

SLOTS = "12345"
SHOWN = 9  # rows listed at once; before any letter they are numbered 1-9


@dataclass(frozen=True)
class PlaySearch:
    query: str = ""
    play: str | None = None  # the play taken, once taken
    screeners: tuple[int, ...] = ()


@dataclass(frozen=True)
class Pressed:
    search: PlaySearch | None  # None: the search is closed
    call: RunPlay | None = None  # set when the play is ready to call


def handler_slot(state: GameState, team: Team) -> int | None:
    """Slot of `team`'s ball handler, or None if `team` does not hold the ball."""
    ball = state.ball
    if isinstance(ball, BallHeld) and state.player(ball.holder).team is team:
        return int(ball.holder.split("-")[1])
    return None


def matches(playbook: Collection[str], query: str) -> list[str]:
    """Names in `playbook` (any collection of names) that start with, then contain, `query`."""
    q = query.strip().lower()
    starts = [name for name in playbook if name.lower().startswith(q)]
    return starts + [name for name in playbook if q in name.lower() and name not in starts]


def _take(search: PlaySearch, playbook: Mapping[str, Play], name: str) -> Pressed:
    if not playbook[name].screener_roles:
        return Pressed(None, RunPlay(name))
    return Pressed(replace(search, play=name, screeners=()))


def _screener(search: PlaySearch, playbook: Mapping[str, Play], slot: int,
              handler: int | None) -> Pressed:
    if slot == handler or slot in search.screeners:
        return Pressed(search)
    picked = (*search.screeners, slot)
    if len(picked) == len(playbook[search.play].screener_roles):
        return Pressed(None, RunPlay(search.play, picked))
    return Pressed(replace(search, screeners=picked))


def press(search: PlaySearch, key: str, text: str, playbook: Mapping[str, Play],
          handler: int | None) -> Pressed:
    """Apply one key press (`key` as pygame names it, `text` the character it types).
    `handler` is the ball handler's slot, if the user's team has the ball."""
    if key == "escape":
        return Pressed(None)
    if search.play is not None:
        if key == "backspace":
            if search.screeners:
                return Pressed(replace(search, screeners=search.screeners[:-1]))
            return Pressed(replace(search, play=None))
        if key in SLOTS:
            return _screener(search, playbook, int(key), handler)
        return Pressed(search)
    found = matches(playbook, search.query)
    if key == "backspace":
        return Pressed(replace(search, query=search.query[:-1]))
    if key in ("return", "tab"):
        return _take(search, playbook, found[0]) if found else Pressed(search)
    if not search.query and len(key) == 1 and key.isdigit():
        row = int(key) - 1
        listed = found[:SHOWN]
        return _take(search, playbook, listed[row]) if 0 <= row < len(listed) else Pressed(search)
    if key in SLOTS:
        if not found:
            return Pressed(search)
        taken = _take(search, playbook, found[0])
        if taken.search is None:
            return taken
        return _screener(taken.search, playbook, int(key), handler)
    if len(text) == 1 and (text.isalpha() or text in " -"):
        return Pressed(replace(search, query=search.query + text.lower()))
    return Pressed(search)


def search_panel(search: PlaySearch, playbook: Mapping[str, Play],
                 handler: int | None) -> tuple[str, Sequence[Option]]:
    """Title and key + label lines for the HUD while the search is open."""
    if search.play is None:
        found = matches(playbook, search.query)[:SHOWN]
        if search.query:
            rows = [Option("enter" if i == 0 else "", name) for i, name in enumerate(found)]
        else:
            rows = [Option(str(i), name) for i, name in enumerate(found, start=1)]
        if not found:
            rows = [Option("", "no play matches")]
        return f"play: {search.query}_", [*rows, Option("esc", "cancel")]
    roles = playbook[search.play].screener_roles
    n = len(search.screeners) + 1
    free = [s for s in range(1, 6) if s != handler and s not in search.screeners]
    title = f"{search.play}: who sets screen {n} of {len(roles)}?"
    keys = "/".join(str(s) for s in free)
    return title, [Option(keys, "screener"), Option("bksp", "back"), Option("esc", "cancel")]
