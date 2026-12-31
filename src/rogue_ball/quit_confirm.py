"""Asking before the game quits, so a stray escape (it also backs out of the menus) never
ends a game. Pure; no pygame.

    escape       ask: "quit the game?" (the game pauses while it asks)
    enter / y    quit
    escape / n   keep playing
"""

from dataclasses import dataclass

QUESTION = "Quit the game?   ENTER / Y quit   ESC / N keep playing"
YES = ("return", "y")
NO = ("escape", "n", "backspace")


@dataclass(frozen=True)
class ConfirmQuit:
    """The question is on screen."""


@dataclass(frozen=True)
class Answer:
    asking: ConfirmQuit | None  # None: the question is closed
    quit: bool = False


def press(asking: ConfirmQuit, key: str) -> Answer:
    """Apply one key press (`key` as pygame names it); any other key leaves it asking."""
    if key in YES:
        return Answer(None, quit=True)
    if key in NO:
        return Answer(None)
    return Answer(asking)
