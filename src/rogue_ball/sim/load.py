"""The low man and the split behind a hedge or a blitz: who covers the roll while the big
is out on the ball.

Hedge and blitz (`Coverage.HEDGE`, `Coverage.BLITZ`, in man) send the screener's
defender, the big, out on the ball, so the roll is theirs to give up. The coach's rule is
the textbook one: the roll belongs to the low man, and help comes from the weak side,
because the strong side is one pass from the ball.

- Load: once the low man (`defense.low_man`: the defender whose man is on the weak side
  and farthest from the ball, two passes away) reads the screen coming (`reads_screen`, by his own awareness, so an aware
  one is there early and an unaware one late), he leaves his man for the roll lane
  (`tag_spot`). Under a blitz he is the trap's rotator (sim/trap.py).
- Split: the next weak-side defender, the one whose man stands nearest the low man's,
  sinks to the middle of the two (`split_spot`): one man guarding two, so the skip pass
  out of the coverage meets a closeout instead of an empty corner.
- It lasts while the same handler has the ball and the roll needs covering: the screen
  is still coming or set, or the screener rolls while the hedger is not yet back on his
  spot on the roll (within BACK of `tag_spot`), or while the blitz's trap is on.
- When the handler passes, the big, the low man and the splitter take whichever of the
  roller, the low man's man and the splitter's man they reach soonest (`scramble`: the
  X-out is a race; the nearest man takes the catch, whatever his size, and the others the
  men left, least run between them):
  typically the splitter closes out the catch, the low man keeps the roller and the big
  takes the man left. A mismatch it leaves is traded back later in the half court, like
  any other (sim/swaps.py). A shot, or the
  roll covered, sends each back to his own man.

So the call sets that the roll is covered from the weak side; the defenders' awareness
and feet set how early and how well.
"""

from dataclasses import replace
from itertools import permutations

from rogue_ball.court import Point
from rogue_ball.sim.defense import low_man, reads_screen, tag_spot, weak_side
from rogue_ball.sim.events import Event, Loaded, Rotated
from rogue_ball.sim.state import (
    BallHeld,
    BallInFlight,
    Coverage,
    GameState,
    Loading,
    Player,
    Scheme,
)

BACK = 2.0  # feet: a hedger this near his spot on the roll (`tag_spot`) has it back


def _on(state: GameState, man_id: str) -> Player | None:
    return next((d for d in state.team(state.offense.opponent) if d.assignment == man_id), None)


def _coverage(state: GameState) -> Coverage | None:
    """The defense's screen coverage if it is a hedge or a blitz in man, in the half court
    (in transition `get_back` deals out the matchups), else None."""
    defending = state.offense.opponent
    coverage = state.calls.coverage(defending)
    if state.transition or state.calls[defending] is not Scheme.MAN \
            or coverage not in (Coverage.HEDGE, Coverage.BLITZ):
        return None
    return coverage


def ball_screener(state: GameState) -> Player | None:
    """The man screening for the handler, or rolling off his screen."""
    holder = state.ball.holder
    return next((p for p in state.team(state.offense)
                 if p.screen_for == holder or p.rolling), None)


def holds(state: GameState, loading: Loading) -> bool:
    """The roll still needs the low man (see the module docstring)."""
    coverage = _coverage(state)
    if coverage is None or not isinstance(state.ball, BallHeld) \
            or state.ball.holder != loading.holder:
        return False
    screener, big = state.player(loading.screener), _on(state, loading.screener)
    if big is None:
        return False
    if not screener.rolling:
        return screener.screen_for == loading.holder
    if coverage is Coverage.BLITZ:
        return state.trapping is not None and state.trapping.trapper == big.id
    return big.position.distance_to(tag_spot(state, big, screener)) > BACK


def splitter(state: GameState, screener: Player, low: Player) -> Player | None:
    """The weak-side defender whose man stands nearest the low man's."""
    if low.assignment is None:
        return None
    left = state.player(low.assignment).position
    others = [d for d in weak_side(state, screener) if d.id != low.id]
    return min(others, key=lambda d: state.player(d.assignment).position.distance_to(left),
               default=None)


def split_spot(state: GameState, d: Player, other: str) -> Point:
    """Halfway between his man and `other`."""
    a, b = state.player(d.assignment).position, state.player(other).position
    return Point((a.x + b.x) / 2, (a.y + b.y) / 2)


def start(state: GameState) -> Loading | None:
    """A new load, once the low man reads the screen coming for the handler."""
    if _coverage(state) is None or not isinstance(state.ball, BallHeld):
        return None
    screener = ball_screener(state)
    if screener is None or screener.rolling or _on(state, screener.id) is None:
        return None
    holder = state.player(state.ball.holder)
    low = low_man(state, screener)
    if low is None or not reads_screen(low, screener, holder.position):
        return None
    split = splitter(state, screener, low)
    return Loading(holder.id, screener.id, low.id, split.id if split else None)


def run_time(d: Player, man: Player) -> float:
    """Seconds for `d` to run to where `man` stands."""
    return d.position.distance_to(man.position) / d.max_speed


def scramble(state: GameState, ids: list[str],
             catch: str | None = None) -> tuple[GameState, list[Event]]:
    """The defenders `ids` take their men by the race: the one nearest `catch` (the
    pass's receiver, if he is one of their men) takes him, and the rest the men left by
    the least summed `run_time`. Size is sorted out later, by swaps. Each who changes man
    rotates to his new one."""
    ds = [state.player(i) for i in ids]
    if any(d.assignment is None for d in ds):
        return state, []
    men = [state.player(d.assignment) for d in ds]
    best = min(permutations(men),
               key=lambda order: (sum(run_time(d, m) for d, m in zip(ds, order) if m.id == catch),
                                  sum(run_time(d, m) for d, m in zip(ds, order))))
    moved = {d.id: replace(d, assignment=m.id, man_seen=None)
             for d, m in zip(ds, best) if m.id != d.assignment}
    state = replace(state, players=tuple(moved.get(p.id, p) for p in state.players))
    return state, [Rotated(state.tick, i, d.assignment) for i, d in moved.items()]


def steer(state: GameState, loading: Loading) -> GameState:
    low, screener = state.player(loading.low), state.player(loading.screener)
    targets = {low.id: tag_spot(state, low, screener)}
    if loading.splitter is not None and low.assignment is not None:
        split = state.player(loading.splitter)
        targets[split.id] = split_spot(state, split, low.assignment)
    return replace(state, players=tuple(replace(p, target=targets[p.id]) if p.id in targets
                                        else p for p in state.players))


def load_the_roll(state: GameState) -> tuple[GameState, list[Event]]:
    """Start, hold or end the load, and steer the low man and the splitter. Runs after the
    scheme targets and before the trap, which takes the low man as its rotator."""
    loading, events = state.loading, []
    if loading is not None and not holds(state, loading):
        state = replace(state, loading=None)
        if isinstance(state.ball, BallInFlight) and state.ball.passer == loading.holder:
            ids = [i for i in (_on(state, loading.screener), state.player(loading.low),
                               loading.splitter and state.player(loading.splitter)) if i]
            state, events = scramble(state, [d.id for d in ids], state.ball.receiver)
        loading = None
    if loading is None:
        loading = start(state)
        if loading is None:
            return state, events
        events.append(Loaded(state.tick, loading.low, loading.screener))
    state = replace(state, loading=loading)
    return steer(state, loading), events
