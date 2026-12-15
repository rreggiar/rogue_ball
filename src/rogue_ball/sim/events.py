"""Structured game events emitted by the simulation."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Event:
    tick: int

    @property
    def kind(self) -> str:
        return type(self).__name__
