"""Commands: the only way the UI or an AI changes the game. Applied at tick boundaries."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    pass


@dataclass(frozen=True)
class Pass(Command):
    passer: str
    receiver: str


@dataclass(frozen=True)
class Shoot(Command):
    shooter: str


@dataclass(frozen=True)
class Drive(Command):
    """The ball-handler attacks the rim."""

    player: str
