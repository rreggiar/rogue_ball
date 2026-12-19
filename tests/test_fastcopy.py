"""fastcopy.replace gives what dataclasses.replace gives."""

import dataclasses
from dataclasses import InitVar, dataclass, field

import pytest

from rogue_ball.fastcopy import replace


@dataclass(frozen=True)
class Point:
    x: float
    y: float = 0.0
    tags: tuple[str, ...] = ()


@dataclass
class Counted:
    n: int
    doubled: int = 0

    def __post_init__(self) -> None:
        self.doubled = 2 * self.n


@dataclass
class Hidden:
    n: int
    cache: int = field(default=7, init=False)


@dataclass
class WithInitVar:
    n: int
    scale: InitVar[int] = 1


@dataclass(frozen=True, slots=True)
class Slotted:
    x: int
    y: int = 0


def test_frozen_copy_changes_only_named_fields():
    p = Point(1.0, 2.0, ("a",))
    q = replace(p, y=5.0)
    assert q == Point(1.0, 5.0, ("a",))
    assert p == Point(1.0, 2.0, ("a",))
    assert q is not p
    with pytest.raises(dataclasses.FrozenInstanceError):
        q.x = 3.0  # type: ignore[misc]


def test_equals_dataclasses_replace():
    p = Point(1.0, 2.0)
    assert replace(p, x=4.0, tags=("b",)) == dataclasses.replace(p, x=4.0, tags=("b",))
    assert replace(p) == p


def test_unknown_field_raises():
    with pytest.raises(TypeError, match="'z'"):
        replace(Point(1.0), z=1.0)


def test_post_init_class_uses_dataclasses_replace():
    c = replace(Counted(2), n=5)
    assert c.doubled == 10


def test_init_false_field_and_initvar_and_slots_fall_back():
    h = Hidden(1)
    h.cache = 99
    assert replace(h, n=2).cache == 7
    assert replace(WithInitVar(1), n=3).n == 3
    s = Slotted(1, 2)
    assert replace(s, y=3) == Slotted(1, 3)
    assert s == Slotted(1, 2)


def test_not_a_dataclass_raises():
    with pytest.raises(TypeError):
        replace(object(), x=1)
