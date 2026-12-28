"""A faster `dataclasses.replace` for plain dataclasses.

The sim rebuilds its frozen state many times a tick, and `dataclasses.replace` spends most
of that time re-reading every field and running `__init__`. For a dataclass whose
`__init__` only stores its fields, copying the instance dict gives the same object, so
`replace` here does that, and keeps `dataclasses.replace` for classes where `__init__`
does more: those with `__post_init__`, InitVar or init=False fields, or no instance dict.
"""

import dataclasses
from typing import Any

# Per class: the field names `replace` may change, or None when the class needs the
# real `dataclasses.replace`.
_FIELDS: dict[type, frozenset[str] | None] = {}


def _plain_fields(cls: type) -> frozenset[str] | None:
    """The field names of `cls` if copying its instance dict equals rebuilding it."""
    if not dataclasses.is_dataclass(cls) or not cls.__dataclass_params__.init:
        return None
    if hasattr(cls, "__post_init__") or any("__slots__" in c.__dict__ for c in cls.__mro__):
        return None
    if any(f._field_type is dataclasses._FIELD_INITVAR
           for f in cls.__dataclass_fields__.values()):
        return None
    if any(not f.init for f in dataclasses.fields(cls)):
        return None
    return frozenset(f.name for f in dataclasses.fields(cls))


def replace(obj: Any, /, **changes: Any) -> Any:
    """`dataclasses.replace(obj, **changes)`: a new object, `obj` itself is unchanged."""
    cls = type(obj)
    try:
        names = _FIELDS[cls]
    except KeyError:
        names = _FIELDS[cls] = _plain_fields(cls)
    if names is None:
        return dataclasses.replace(obj, **changes)
    if not names.issuperset(changes):  # cheaper than building the set of unknown names
        unknown = changes.keys() - names
        raise TypeError(f"{cls.__name__}.__init__() got an unexpected keyword argument "
                        f"{min(unknown)!r}")
    new = object.__new__(cls)
    attrs = new.__dict__
    attrs.update(obj.__dict__)
    attrs.update(changes)
    return new
