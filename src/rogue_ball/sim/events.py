"""Structured game events emitted by the simulation."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Event:
    tick: int

    @property
    def kind(self) -> str:
        return type(self).__name__


@dataclass(frozen=True)
class PassStarted(Event):
    passer: str
    receiver: str
    distance: float
    arrival_tick: int


@dataclass(frozen=True)
class PassCaught(Event):
    passer: str
    receiver: str


@dataclass(frozen=True)
class CommandRejected(Event):
    command: str
    reason: str
