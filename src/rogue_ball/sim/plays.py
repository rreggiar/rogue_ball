"""Plays as data: TOML files in rogue_ball/plays, loaded into frozen dataclasses.

A play only moves players, and never the ball handler. Passing, shooting, driving (and so
coming off a ball screen: sim/driving.py) stay the caller's decisions.

    name = "high pick and roll"
    category = "pnr"    # optional: pnr, off ball, iso or post (the P menu groups plays by it)
    transition = true   # optional: a play for the break (a drag screen); default false

    [[steps]]
    trigger = "start"   # or { screen_set = 5 }, { screen_used = 5 }, { after = 0.4 }
                        # or { arrived = 1 } (that role has reached where he was sent)
                        # or { handed_off = 1 } (that role's hand-off has been taken)
                        # or { attack = 1 } (that role drives at the rim with the ball)
    actions = [{ do = "screen", role = 5, for = 1, side = "right" }]

Roles are 1-5: role 1 is whoever has the ball when the play is called, the rest are slots
(the runner swaps the handler's slot with role 1; see `playrunner.cast`). Spots are [feet from the rim, degrees] (0 = toward half court,
+90 = the attacker's right), the same polar spots the formations use, so a play runs at
either end; run out of a left-hand set, a play is mirrored. A spot can instead be
{ slot = n }: where slot n stands in the alignment the play is run out of.

`{ attack = r }` waits for role r, with the ball, to drive at the rim: an isolation's
clear-out holds until he goes. If the ball leaves him first (a pass, a pull-up), the play is
over (see sim/playrunner.py).

Actions:
    move        role runs to `to` ([feet, degrees] or { slot = n })
    screen      role screens for `for`, on `side` (left / right as `for` faces the rim,
                or behind: the rim side of `for`'s defender); or, given `to`, at that
                spot on the floor (an off-ball screen: a pin-down, a stagger, floppy)
    use_screen  off the ball only: role runs off his screener's hip; `off = <role>` names
                which screener (a stagger's second), else the first one set. A ball
                handler is never moved by a play: he comes off a ball screen himself.
    roll        role leaves his screen and rolls to the rim
    short_roll  role leaves his screen and rolls into the middle, SHORT_ROLL feet from the
                rim (sim/playrunner.py): the catch in the pocket behind a hedge or a trap
    pop         role leaves his screen and pops to `to` ([feet, degrees] or { slot = n })
    handoff     `for` runs at role (the ball handler) for a dribble hand-off: over the top
                of him and downhill (sim/handoff.py). Handing it off stays the caller's.
    post        role runs to the ball-side block and posts up (sim/post.py)
"""

import tomllib
from dataclasses import dataclass
from importlib import resources
from pathlib import Path

from rogue_ball.fastcopy import replace

ACTIONS = ("move", "screen", "use_screen", "roll", "pop", "short_roll", "handoff", "post")
SIDES = ("left", "right", "behind")
ROLES = range(1, 6)
CATEGORIES = ("pnr", "off ball", "iso", "post")  # how the plays menu groups the playbook


class PlayError(ValueError):
    """A play file that does not follow the format."""


@dataclass(frozen=True)
class Trigger:
    kind: str  # start | screen_set | screen_used | after | arrived | handed_off | attack
    by: int | None = None  # screen_set / screen_used: the screener's role; the role otherwise
    seconds: float = 0.0  # after: seconds since the step before began


@dataclass(frozen=True)
class PlayAction:
    do: str
    role: int
    screen_for: int | None = None
    side: str = "right"
    to: tuple[float, float] | None = None
    to_slot: int | None = None  # instead of `to`: that slot's spot in the alignment
    off: int | None = None  # use_screen: the screener's role (None: the first one set)


@dataclass(frozen=True)
class Step:
    trigger: Trigger
    actions: tuple[PlayAction, ...]


@dataclass(frozen=True)
class Play:
    name: str
    steps: tuple[Step, ...]
    transition: bool = False  # meant for the break, not the half court
    category: str | None = None  # one of CATEGORIES; None: uncategorised

    @property
    def ball_screens(self) -> bool:
        """It sets a screen, left or right, for role 1 (the handler when it is called)."""
        return any(a.do == "screen" and a.screen_for == 1 and a.side != "behind"
                   for step in self.steps for a in step.actions)

    @property
    def screener_roles(self) -> tuple[int, ...]:
        """Roles that set a screen, in the order the play first uses them."""
        roles: list[int] = []
        for step in self.steps:
            for action in step.actions:
                if action.do == "screen" and action.role not in roles:
                    roles.append(action.role)
        return tuple(roles)

    @property
    def receiver_roles(self) -> tuple[int, ...]:
        """Roles that come for a hand-off or come off an off-ball screen (`cutter_roles`),
        in the order the play first uses them."""
        roles: list[int] = []
        for step in self.steps:
            for action in step.actions:
                if action.do == "handoff" and action.screen_for not in roles:
                    roles.append(action.screen_for)
                if action.role in self.cutter_roles and action.role not in roles:
                    roles.append(action.role)
        return tuple(roles)

    @property
    def cutter_roles(self) -> tuple[int, ...]:
        """Roles that come off an off-ball screen: they use a screen without the ball (not
        role 1) and set none themselves."""
        return tuple(dict.fromkeys(
            action.role for step in self.steps for action in step.actions
            if action.do == "use_screen" and action.role != 1
            and action.role not in self.screener_roles))


def _role(value, where: str) -> int:
    if not isinstance(value, int) or value not in ROLES:
        raise PlayError(f"{where}: role must be 1-5, got {value!r}")
    return value


def _trigger(raw, where: str) -> Trigger:
    if raw == "start":
        return Trigger("start")
    if isinstance(raw, dict) and len(raw) == 1:
        ((kind, value),) = raw.items()
        if kind in ("screen_set", "screen_used", "arrived", "handed_off", "attack"):
            return Trigger(kind, by=_role(value, where))
        if kind == "after" and isinstance(value, int | float) and value >= 0:
            return Trigger("after", seconds=float(value))
    raise PlayError(f"{where}: unknown trigger {raw!r} "
                    "(use \"start\", {{ screen_set = <role> }}, {{ screen_used = <role> }}, "
                    "{{ arrived = <role> }}, {{ handed_off = <role> }}, {{ attack = <role> }} "
                    "or {{ after = <seconds> }})")


def _spot(raw, where: str) -> tuple[float, float]:
    if (isinstance(raw, list) and len(raw) == 2
            and all(isinstance(v, int | float) for v in raw)):
        return float(raw[0]), float(raw[1])
    raise PlayError(f"{where}: `to` must be [feet from rim, degrees] or {{ slot = <1-5> }}, "
                    f"got {raw!r}")


def _action(raw: dict, where: str) -> PlayAction:
    do = raw.get("do")
    if do not in ACTIONS:
        raise PlayError(f"{where}: unknown action {do!r} (one of {', '.join(ACTIONS)})")
    role = _role(raw.get("role"), where)
    if do == "screen":
        screen_for = _role(raw.get("for"), where)
        if screen_for == role:
            raise PlayError(f"{where}: role {role} cannot screen for himself")
        side = raw.get("side", "right")
        if side not in SIDES:
            raise PlayError(f"{where}: unknown side {side!r} (one of {', '.join(SIDES)})")
        if "to" in raw:  # an off-ball screen, set at a spot on the floor
            return replace(_to(raw["to"], do, role, where), screen_for=screen_for, side=side)
        return PlayAction(do, role, screen_for=screen_for, side=side)
    if do == "handoff":
        receiver = _role(raw.get("for"), where)
        if receiver == role:
            raise PlayError(f"{where}: role {role} cannot hand off to himself")
        return PlayAction(do, role, screen_for=receiver)
    if do in ("move", "pop"):
        return _to(raw.get("to"), do, role, where)
    if do == "use_screen" and "off" in raw:
        off = _role(raw["off"], where)
        if off == role:
            raise PlayError(f"{where}: role {role} cannot use his own screen")
        return PlayAction(do, role, off=off)
    return PlayAction(do, role)


def _to(to, do: str, role: int, where: str) -> PlayAction:
    """An action headed for `to`: [feet, degrees] or { slot = n }."""
    if isinstance(to, dict) and set(to) == {"slot"}:
        return PlayAction(do, role, to_slot=_role(to["slot"], where))
    return PlayAction(do, role, to=_spot(to, where))


def parse_play(data: dict, source: str) -> Play:
    name = data.get("name")
    if not isinstance(name, str) or not name:
        raise PlayError(f"{source}: missing `name`")
    raw_steps = data.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise PlayError(f"{source}: needs at least one [[steps]]")
    steps = []
    for i, raw in enumerate(raw_steps):
        where = f"{source}: steps[{i}]"
        actions = raw.get("actions")
        if not isinstance(actions, list) or not actions:
            raise PlayError(f"{where}: needs at least one action")
        steps.append(Step(_trigger(raw.get("trigger"), where),
                          tuple(_action(a, f"{where}.actions[{j}]")
                                for j, a in enumerate(actions))))
    transition = data.get("transition", False)
    if not isinstance(transition, bool):
        raise PlayError(f"{source}: `transition` must be true or false")
    category = data.get("category")
    if category is not None and category not in CATEGORIES:
        raise PlayError(f"{source}: unknown category {category!r} "
                        f"(one of {', '.join(CATEGORIES)})")
    return Play(name, tuple(steps), transition, category)


def load_play(path: Path) -> Play:
    with open(path, "rb") as f:
        return parse_play(tomllib.load(f), str(path))


def load_playbook() -> dict[str, Play]:
    """Every play shipped in rogue_ball/plays, by name, in file-name order."""
    folder = resources.files("rogue_ball") / "plays"
    plays = [load_play(Path(str(f))) for f in sorted(folder.iterdir(), key=lambda f: f.name)
             if f.name.endswith(".toml")]
    return {p.name: p for p in plays}
