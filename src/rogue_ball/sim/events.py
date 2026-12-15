"""Structured game events emitted by the simulation."""

import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from typing import TextIO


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


def to_record(event: Event) -> dict:
    """Flat, JSON-serialisable form of an event: {"kind": ..., "tick": ..., fields...}."""
    return {"kind": event.kind, **asdict(event)}


class EventLog:
    """Appends events to a text stream as JSON Lines."""

    def __init__(self, stream: TextIO):
        self._stream = stream

    def write(self, events: Iterable[Event]) -> None:
        for e in events:
            self._stream.write(json.dumps(to_record(e)) + "\n")
