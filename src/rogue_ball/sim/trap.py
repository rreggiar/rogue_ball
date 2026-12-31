"""Trapping the ball: two defenders on the handler, at the cost of the man one of them left.

A trap starts by a call, in man (zone traps are not modelled):

- blitz (`Coverage.BLITZ`, man scheme, not in transition): once a screen for the handler comes within
  his read (`reads_screen`, sim/defense.py), the screener's defender leaves the screener
  and traps: an aware big jumps it early, an unaware one late. It is
  a ball-screen coverage out on the floor: a handler inside BLITZ_FROM of the rim (a
  roller who caught it, a back screen at the rim) is played as usual.
- double (`SetDouble`, a slot): when that man has the ball in the half court, settled
  (not in transition), the others notice after their reaction time and the cheapest of
  them, by help's cost (his run plus the man he leaves, sim/help.py), comes to trap him,
  from his own side. The call says a double comes, so it is not held to the help budget;
  the help call still sets who is cheap. Calling it off ends the trap.

While it lasts (`state.trapping`), the trapper crowds the handler TRAP_GAP from where he
reads him going (`read_ball`: his read lags the run by his on-ball D) (in a
blitz on his man's side, the screen's: where the handler means to go; in a double on the
side he comes from), in stance on the ball (sim/hips.py), and the handler's defender
stays on him as usual: the duel between them
and the handler is a trap duel (sim/onball.py). Once the trap is on, the others notice
after their reaction time, and the cheapest, by help's budget (sim/help.py), leaves his
man to tag the trapper's: he goes goal side of him. So the call sets how often a trap
comes; the profiles set what it wins (the duel) and what it gives up (the rotation, and
the pass out of it).

The trap ends when the ball leaves the handler (a pass, a shot, a strip) or he gets his
hip past the trapper (sim/onball.py `hip_beat`: the trapper is beaten, reacting); then each defender goes back to his man, and the trapper
and the rotator trade men if that saves them time (`help.trade`).
"""

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import SetDouble
from rogue_ball.sim.defense import READ_AHEAD, reads_screen, tag_spot
from rogue_ball.sim.events import DoubleSet, Event, Rotated, Trapped
from rogue_ball.sim.help import HELP_BUDGET, cost, noticed, rotate_spot, trade
from rogue_ball.sim.possession import in_frontcourt
from rogue_ball.sim.state import BallHeld, Coverage, GameState, Player, Scheme, Trapping

TRAP_GAP = 2.0  # feet from the handler the trapper crowds him at
BLITZ_FROM = 18.0  # feet from the rim: a blitz traps only a handler at least this far out


def blitz_trapper(state: GameState, holder: Player) -> Player | None:
    """Under a blitz, the defender of a screener coming to (or set for) the handler, once
    the defense is out of transition (until then `get_back` deals out the matchups)."""
    defending = state.offense.opponent
    if state.transition or state.calls[defending] is not Scheme.MAN or \
            state.calls.coverage(defending) is not Coverage.BLITZ:
        return None
    if holder.position.distance_to(state.basket) < BLITZ_FROM:
        return None
    for screener in state.team(state.offense):
        if screener.screen_for != holder.id:
            continue
        for d in state.team(defending):
            if d.assignment == screener.id and d.held_until <= state.tick \
                    and reads_screen(d, screener, holder.position):
                return d
    return None


def apply_double_call(state: GameState, cmd: SetDouble) -> tuple[GameState, Event]:
    state = replace(state, calls=state.calls.set_double(cmd.team, cmd.slot))
    return state, DoubleSet(state.tick, str(cmd.team), cmd.slot)


def doubled(state: GameState, holder: Player) -> bool:
    """`holder` is the man his defense has called to double, and he has it in the half
    court, settled."""
    defending = state.offense.opponent
    slot = state.calls.double(defending)
    return (slot is not None and holder.id == f"{state.offense}-{slot}"
            and state.calls[defending] is Scheme.MAN and not state.transition
            and in_frontcourt(state, holder))


def pick_doubler(state: GameState, t: Trapping, hz: int) -> Player | None:
    """The cheapest defender who has noticed the ball reach the doubled man (his own
    defender aside): his run to the handler plus the man he leaves."""
    holder = state.player(t.holder)
    options = [d for d in noticed(state, t.since, hz, {t.holder}) if d.assignment is not None]
    return min(options, key=lambda d: cost(state, d, crowd_spot(holder.position, d.position)),
               default=None)


def crowd_spot(at: Point, toward: Point) -> Point:
    """TRAP_GAP from the handler at `at`, on the side of `toward`."""
    apart = toward.distance_to(at)
    if apart == 0.0:
        return toward
    f = TRAP_GAP / apart
    return Point(at.x + (toward.x - at.x) * f, at.y + (toward.y - at.y) * f)


def read_ball(trapper: Player, holder: Player) -> Point:
    """Where the trapper reads the handler going: READ_AHEAD along his read of the run
    (`Player.man_run`, sim/vision.py: a trapper's eyes are on the ball, lagging it by his
    on-ball D), as the ball's own defender guards him (sim/defense.py `read_man`)."""
    run = trapper.man_run
    return Point(holder.position.x + run.x * READ_AHEAD, holder.position.y + run.y * READ_AHEAD)


def pick_rotator(state: GameState, t: Trapping, hz: int) -> Player | None:
    """Who tags the trapper's man. A blitz is planned: the low man (`low_man`, from the
    weak side), loaded on his read of the screen. A double comes on the ball: the
    cheapest defender who has noticed it, by help's budget."""
    trapper = state.player(t.trapper)
    if trapper.assignment is None:
        return None
    if not t.double:  # the low man, once he has loaded (sim/load.py)
        loading = state.loading
        return state.player(loading.low) if loading is not None else None
    spot = rotate_spot(state, state.player(trapper.assignment))
    options = [d for d in noticed(state, t.trapped_at, hz, {t.holder, trapper.id})
               if d.assignment is not None and cost(state, d, spot) <= HELP_BUDGET]
    return min(options, key=lambda d: cost(state, d, spot), default=None)


def end_trap(state: GameState) -> tuple[GameState, list[Event]]:
    t, state = state.trapping, replace(state, trapping=None)
    return trade(state, t.trapper, t.rotator)


def over(state: GameState, t: Trapping) -> bool:
    """The ball has left the handler, he has split the trap, or the double is off."""
    ball = state.ball
    if not isinstance(ball, BallHeld) or ball.holder != t.holder:
        return True
    if t.double and not doubled(state, state.player(t.holder)):
        return True
    return t.trapper is not None and state.player(t.trapper).held_until > state.tick


def steer(state: GameState, t: Trapping) -> GameState:
    holder = state.player(t.holder)
    trapper = state.player(t.trapper)
    side = trapper.position if t.double else state.player(trapper.assignment).position
    targets = {trapper.id: crowd_spot(read_ball(trapper, holder), side)}
    if t.rotator is not None and trapper.assignment is not None:
        man = state.player(trapper.assignment)
        targets[t.rotator] = rotate_spot(state, man) if t.double \
            else tag_spot(state, state.player(t.rotator), man)  # a blitz leaves the roller
    return replace(state, players=tuple(replace(p, target=targets[p.id]) if p.id in targets
                                        else p for p in state.players))


def trap_the_ball(state: GameState, hz: int) -> tuple[GameState, list[Event]]:
    """Start, advance or end the trap, and steer the trapper and the rotator. Runs after
    the scheme targets and before help, which overrides it on a split."""
    events: list[Event] = []
    t = state.trapping
    if t is not None and over(state, t):
        state, events = end_trap(state)
        t = None
    if t is None:
        if not isinstance(state.ball, BallHeld):
            return state, events
        holder = state.player(state.ball.holder)
        trapper = blitz_trapper(state, holder)
        if trapper is not None:
            t = Trapping(holder.id, state.tick, trapper.id, state.tick)
            events.append(Trapped(state.tick, trapper.id, holder.id))
        elif doubled(state, holder):
            t = Trapping(holder.id, state.tick, double=True)
        else:
            return state, events
    if t.trapper is None:
        d = pick_doubler(state, t, hz)
        if d is None:  # nobody has seen it yet
            return replace(state, trapping=t), events
        t = replace(t, trapper=d.id, trapped_at=state.tick)
        events.append(Trapped(state.tick, d.id, t.holder))
    if t.rotator is None:
        d = pick_rotator(state, t, hz)
        if d is not None:
            t = replace(t, rotator=d.id)
            events.append(Rotated(state.tick, d.id, state.player(t.trapper).assignment))
    state = replace(state, trapping=t)
    return steer(state, t), events
