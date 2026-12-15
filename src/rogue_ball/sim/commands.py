"""Commands: the only way the UI or an AI changes the game. Applied at tick boundaries."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    pass
