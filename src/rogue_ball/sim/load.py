"""The low man and the split behind a hedge or a blitz: who covers the roll while the big
is out on the ball.

Hedge and blitz (`Coverage.HEDGE`, `Coverage.BLITZ`, in man) send the screener's
defender, the big, out on the ball, so the roll is theirs to give up. The coach's rule is
the textbook one: the roll belongs to the low man, and help comes from the weak side,
because the strong side is one pass from the ball.

- Load: once the low man (`tagger`: the defender who holds the low man's role,
  sim/lowman.py; with nobody holding it, `defense.low_man`, the defender whose man is on
  the weak side and farthest from the ball, two passes away) reads the screen coming (`reads_screen`, by his own awareness, so an aware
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
  X-out is a race, read and run: the defender who gets to the catch first, by his reaction
  time and his feet, takes him whatever his size, and the others the men left, least run
  between them):
  typically the splitter closes out the catch, the low man keeps the roller and the big
  takes the man left. On a skip to the low man's man the defender at the nail
  (sim/nail.py, noted while the ball is held) races too: whoever of him, the low man and
  the splitter gets to the catch first closes out, and the rest take the men left (the
  Low Man entry's X-out; user, 2027-01-01). A mismatch it leaves is traded back later in the half court, like
  any other (sim/swaps.py). The trap's own trade on that pass is the same race
  (`help.trade`), so it cannot undo the X-out. Any other end (the trap beaten, the roll
  covered) races the low man and the splitter back to the two men they left: the
  nearer takes the nearer, not each his own.

The tag. In any man coverage, in the half court, the same low man and splitter cover a
man loose to the rim: an off-ball man within LOOSE_FROM of it, rolling or cutting at it
(CUT_SPEED), with no defender goal side within COVER_REACH of him (a beaten drop big, a
ball-watcher on a back cut, a slip), and a passing lane to him from the ball. Tagging is
a read (the Low Man entry; user, 2027-01-01): the low man reads it where he reads the
men (`defense.read_point`, by his awareness), and tags only a man loose and worth more
than his own (`worth`: an unneeded tag gives up a three). He goes after his own reaction
time (sim/reaction.py), so an aware one tags early. The tag lasts while the same handler has
the ball and the runner is loose, and for the low man's reaction time after he stops
being loose (his man back on him, or a pull-up): a big who edges level with him for a step
does not call it off (user log jumpy.jsonl, 2026-12-26, tick 7084: the tag ended and began
again 7 ticks later, its splitter's target swinging 17 ft each way). A pass is X-outed
like the load's. Stay home calls it off: nobody leaves a shooter.

So the call sets that the roll is covered from the weak side; the defenders' awareness
and feet set how early and how well.
"""

import math
from itertools import permutations

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.defense import (
    NORMAL_PRESSURE,
    READ_HZ,
    defender_pressure,
    low_man,
    read_point,
    reads_screen,
    tag_spot,
    weak_side,
)
from rogue_ball.sim.events import Event, Loaded, Rotated, Tagged
from rogue_ball.sim.exposure import exposure, lane_blocked
from rogue_ball.sim.nail import nail_defender
from rogue_ball.sim.reaction import reaction_ticks
from rogue_ball.sim.shooting import OPEN_THREE, open_two, skill_factor, zone_of
from rogue_ball.sim.state import (
    BallHeld,
    BallInFlight,
    Coverage,
    GameState,
    Help,
    Loading,
    Player,
    Scheme,
    ball_position,
)

BACK = 2.0  # feet: a hedger this near his spot on the roll (`tag_spot`) has it back
LOOSE_FROM = 15.0  # feet from the rim: a man loose this near it needs a tag
CUT_SPEED = 5.0  # feet a second toward the rim: he is cutting at it
COVER_REACH = 6.0  # feet: a defender goal side and this near a runner has him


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


def _tagging(state: GameState) -> bool:
    """The defense tags loose men: man, half court, and not staying home."""
    defending = state.offense.opponent
    return (not state.transition and state.calls[defending] is Scheme.MAN
            and state.calls.help(defending) is not Help.STAY_HOME
            and isinstance(state.ball, BallHeld))


def loose(state: GameState, runner: Player, reader: Player | None = None) -> bool:
    """`runner`, off the ball, is near the rim and going at it with nobody goal side of
    him (his own defender behind him, or farther than COVER_REACH), and the ball can get
    to him: no defender but `reader` stands in the pass to him (`exposure.lane_blocked`).
    With a `reader`, as he reads the runner and his defender (`defense.read_point`, by
    his awareness): an aware one sees a roll turn loose, or contained, sooner."""
    rim = state.basket
    at = (lambda p: p.position) if reader is None else (lambda p: read_point(state, reader, p))
    spot = at(runner)
    from_rim = spot.distance_to(rim)
    if from_rim > LOOSE_FROM:
        return False
    to_rim = (rim.x - spot.x, rim.y - spot.y)
    closing = (runner.velocity.x * to_rim[0] + runner.velocity.y * to_rim[1]) / max(from_rim, 1e-9)
    if not runner.rolling and closing < CUT_SPEED:
        return False
    d = _on(state, runner.id)
    if d is not None and at(d).distance_to(rim) < from_rim and at(d).distance_to(spot) <= COVER_REACH:
        return False
    return not lane_blocked(state, ball_position(state), runner,
                            besides=None if reader is None else reader.id)


def worth(state: GameState, d: Player, runner: Player) -> bool:
    """The tag is worth his own man (the Low Man entry: "tagging is always a read"): the
    runner's open finish at the rim (sim/shooting.py's open odds by his finishing) against
    his man's open shot from his spot, by how fast the ball can get to him (`exposure`: a
    skip is slow, a kick one pass away is not) and by how much `d` presses him
    (`defense.defender_pressure`: the call, his `threat` read of the man's three, and his
    discipline, as his sag takes it). So a shooter lifting toward the ball pulls him back,
    a roll is worth more than the skip to a corner, and an undisciplined low man leaves a
    roll still loose for his man before the throw, which gives up the lob or the dump
    (the Low Man entry's recovery on the flight of the ball; user, 2027-01-01)."""
    if d.assignment is None:
        return True
    man = state.player(d.assignment)
    roll = 2 * open_two(0.0) * skill_factor(runner.profile, "rim", 0.0)
    zone, distance, three = zone_of(state, man.id)
    odds = OPEN_THREE[zone] if three else open_two(distance)
    shot = (3 if three else 2) * odds * exposure(state, man)
    return roll > shot * defender_pressure(state, d) / NORMAL_PRESSURE


def reads_loose(state: GameState, d: Player, runner: Player) -> bool:
    """`d` reads `runner` as loose (`loose`) and worth leaving his man for (`worth`)."""
    return loose(state, runner, d) and worth(state, d, runner)


def holds(state: GameState, loading: Loading) -> bool:
    """The roll still needs the low man (see the module docstring)."""
    if loading.tag:
        low = state.player(loading.low)
        return (_tagging(state) and state.ball.holder == loading.holder
                and (loading.settled_since is None
                     or state.tick < loading.settled_since + reaction_ticks(low, READ_HZ)))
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


def tagger(state: GameState, runner: Player) -> Player | None:
    """Who covers `runner`'s roll: the low man, the defender who holds that role now
    (`Player.low_since`, kept by sim/lowman.py; this module cannot import it, sim/help.py
    imports this one), not the runner's own defender or the ball's. He holds it through
    the screen action: the role moves only as the floor moves who is the weak side's
    lowest (sim/lowman.py `low_men`). Of two (the ball in the middle), the one who reaches
    his tag spot sooner. With nobody holding it, the defender two passes away
    (`defense.low_man`). Measured before (64 games, 322367c): the tagger came from
    `defense.low_man` alone and held the role 64% of the time."""
    holders = [d for d in state.team(state.offense.opponent) if d.low_since is not None
               and d.assignment not in (None, runner.id, state.ball.holder)]
    if not holders:
        return low_man(state, runner)
    return min(holders, key=lambda d: (run_time(d, tag_spot(state, d, runner)), d.id))


def tag(state: GameState) -> Loading | None:
    """A new tag on an off-ball man, nearest the rim first, whose low man (`tagger`) reads
    him loose and worth it (`reads_loose`)."""
    if not _tagging(state):
        return None
    rim = state.basket
    for runner in sorted((p for p in state.team(state.offense) if p.id != state.ball.holder),
                         key=lambda p: (p.position.distance_to(rim), p.id)):
        low = tagger(state, runner)
        if low is not None and reads_loose(state, low, runner):
            split = splitter(state, runner, low)
            return Loading(state.ball.holder, runner.id, low.id, split.id if split else None,
                           tag=True, since=state.tick)
    return None


def start(state: GameState) -> Loading | None:
    """A new load, once the low man reads the screen coming for the handler, or a tag."""
    if _coverage(state) is None or not isinstance(state.ball, BallHeld):
        return tag(state)
    screener = ball_screener(state)
    if screener is None or screener.rolling or _on(state, screener.id) is None:
        return tag(state)
    holder = state.player(state.ball.holder)
    low = tagger(state, screener)
    if low is None or not reads_screen(low, screener, holder.position):
        return tag(state)
    split = splitter(state, screener, low)
    return Loading(holder.id, screener.id, low.id, split.id if split else None)


def run_time(d: Player, to: Point) -> float:
    """Seconds for `d` to read the pass (his reaction time, sim/reaction.py) and run to
    `to`: an aware defender wins a close race to the catch, an unaware one loses a race he
    would win on his feet."""
    return reaction_ticks(d, READ_HZ) / READ_HZ + d.position.distance_to(to) / d.max_speed


def race_spot(state: GameState, man: Player) -> Point:
    """Where the race for `man` is run to. For the pass's receiver, where he will catch it:
    the way he is heading (to his target), at his pace, for the rest of the flight. A
    cutter caught at the rim is the defender's who is there, not the one who stood nearest
    him at the throw. Anyone else, where he stands."""
    ball = state.ball
    if not (isinstance(ball, BallInFlight) and ball.receiver == man.id):
        return man.position
    pace = math.hypot(man.velocity.x, man.velocity.y)
    run = pace * max(ball.arrival_tick - state.tick, 0) / READ_HZ
    left = man.position.distance_to(man.target)
    if left <= run:
        return man.target
    f = run / left
    return Point(man.position.x + f * (man.target.x - man.position.x),
                 man.position.y + f * (man.target.y - man.position.y))


def scramble(state: GameState, ids: list[str],
             catch: str | None = None) -> tuple[GameState, list[Event]]:
    """The defenders `ids` take their men by the race: the one first to `catch` (the
    pass's receiver, if he is one of their men, raced to where he will catch it) takes
    him, and the rest the men left by the least summed `run_time`. Size is sorted out
    later, by swaps. Each who changes man rotates to his new one."""
    ds = [state.player(i) for i in ids]
    if any(d.assignment is None for d in ds):
        return state, []
    men = [state.player(d.assignment) for d in ds]
    spots = {m.id: race_spot(state, m) for m in men}
    best = min(permutations(men),
               key=lambda order: (sum(run_time(d, spots[m.id]) for d, m in zip(ds, order) if m.id == catch),
                                  sum(run_time(d, spots[m.id]) for d, m in zip(ds, order))))
    moved = {d.id: replace(d, assignment=m.id, man_seen=None)
             for d, m in zip(ds, best) if m.id != d.assignment}
    state = replace(state, players=tuple(moved.get(p.id, p) for p in state.players))
    return state, [Rotated(state.tick, i, d.assignment) for i, d in moved.items()]


def steer(state: GameState, loading: Loading) -> GameState:
    low, screener = state.player(loading.low), state.player(loading.screener)
    if loading.tag and state.tick < loading.since + reaction_ticks(low, READ_HZ):
        return state  # he has not seen it yet
    targets = {low.id: tag_spot(state, low, screener)}
    if loading.splitter is not None and low.assignment is not None:
        split = state.player(loading.splitter)
        targets[split.id] = split_spot(state, split, low.assignment)
    return replace(state, players=tuple(replace(p, target=targets[p.id]) if p.id in targets
                                        else p for p in state.players))


def _read_runner(state: GameState, loading: Loading) -> Loading:
    """Note the tick the low man stopped reading the tagged runner loose and worth it
    (`reads_loose`: his man got back on him, he pulled up, or the low man's own man is
    worth more now), or forget it once he reads it again: the low man lets the tag go a
    reaction time after."""
    if reads_loose(state, state.player(loading.low), state.player(loading.screener)):
        return replace(loading, settled_since=None)
    if loading.settled_since is None:
        return replace(loading, settled_since=state.tick)
    return loading


def load_the_roll(state: GameState) -> tuple[GameState, list[Event]]:
    """Start, hold or end the load, and steer the low man and the splitter. Runs after the
    scheme targets and before the trap, which takes the low man as its rotator."""
    loading, events = state.loading, []
    if loading is not None and loading.tag:
        loading = _read_runner(state, loading)
    if loading is not None and not holds(state, loading):
        state = replace(state, loading=None)
        passed = isinstance(state.ball, BallInFlight) and state.ball.passer == loading.holder
        skip = passed and state.ball.receiver == state.player(loading.low).assignment
        ids = [d.id for d in (_on(state, loading.screener) if passed else None,
                              state.player(loading.low),
                              loading.splitter and state.player(loading.splitter),
                              loading.nail and skip and state.player(loading.nail)) if d]
        ids = list(dict.fromkeys(ids))
        state, events = scramble(state, ids, state.ball.receiver if passed else None)
        loading = None
    if loading is None:
        loading = start(state)
        if loading is None:
            return state, events
        events.append(Tagged(state.tick, loading.low, loading.screener) if loading.tag
                      else Loaded(state.tick, loading.low, loading.screener))
    if isinstance(state.ball, BallHeld):
        nail = nail_defender(state)
        loading = replace(loading, nail=nail.id if nail is not None else None)
    state = replace(state, loading=loading)
    return steer(state, loading), events
