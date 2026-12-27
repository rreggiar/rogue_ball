"""The dribble hand-off (DHO): a very short pass that doubles as a ball screen.

A teammate runs at the ball handler for it (`Player.handoff_from`, set by a play's
`handoff` action). The giver is not moved: he stands, or goes where the user steers him,
and the receiver comes to the ball, re-aimed every tick at where the giver is now. He
takes it OVER feet off the giver on the side away from the rim and from his own defender
(`take_side`), so the giver's body is between him and his man, and turns the corner
downhill, PAST feet beyond.

Handing it off or keeping it is the caller's decision (`HandOff`; sim/autopilot.py, or
the user's number key). Called before the receiver is in reach, it waits on the ball
(`BallHeld.handoff_to`) and happens as soon as he gets within REACH; the holder taking
the ball himself (a drive, a pull-back, a steer, a shot, a pass) calls it off. Not
calling it is the fake: the receiver runs on by as a decoy and the giver keeps it.

The exchange is a pass with its own risk. It is bobbled with probability BOBBLE, made
smaller by the giver's passing and the receiver's hands and bigger by a defender within
CROWD of the exchange (his hands against the receiver's composure). A crowded bobble is
taken by that defender (a strip, TAKE); otherwise the receiver gathers it standing still,
no catch-and-go, and the giver has no screen. A clean exchange is a catch (his gather
runs from it, sim/gather.py) on the move, and the giver plants as a set ball screen for
him, behind (sim/screens.py): his screening holds the receiver's trailing defender, and
the screen coverage the defense has called plays it (drop, hedge, switch, blitz;
sim/defense.py). An ice / jump is the deny call on the receiver: his defender sits in the
lane between them and crowds the exchange. The giver's screen lasts while a play still
has a part for him (it rolls or pops him); a free-lance giver is released once the
receiver is RELEASE feet away.
"""

import logging
import math
import random

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import Command, Drive, HandOff, PullBack, Shoot, Steer
from rogue_ball.sim.events import (
    BallStripped,
    CommandRejected,
    Event,
    HandedOff,
    HandoffBobbled,
    PossessionStarted,
)
from rogue_ball.sim.possession import change_possession
from rogue_ball.sim.profile import edge, tilt
from rogue_ball.sim.screens import end_screen, facing, guarding
from rogue_ball.sim.spacing import still_cast
from rogue_ball.sim.state import BallHeld, GameState, Player

log = logging.getLogger(__name__)

REACH = 3.5  # feet between them: close enough to hand it over
OVER = 2.5  # feet: the receiver comes this far over the top of the giver (away from the rim)
PAST = 8.0  # feet he turns the corner beyond the top of the giver, downhill
BOBBLE = 0.03  # chance an average pair fumbles an uncontested exchange
SKILL_K = 2.0  # giver's passing and receiver's hands against the league average
CROWD = 3.0  # feet from the exchange: a defender this close crowds it
CROWD_K = 2.0  # crowding defender's hands against the receiver's composure
TAKE = 0.4  # chance a crowding defender takes a bobble, even hands vs composure
RELEASE = 5.0  # feet: a free-lance giver leaves his screen once the receiver is this far off


def _unit(dx: float, dy: float) -> tuple[float, float]:
    d = math.hypot(dx, dy) or 1.0
    return dx / d, dy / d


def _set(state: GameState, pid: str, **changes) -> GameState:
    return replace(state, players=tuple(replace(p, **changes) if p.id == pid else p
                                        for p in state.players))


def corner(state: GameState, receiver: Player, giver: Player) -> tuple[Point, Point]:
    """The receiver's run, from where the giver stands now: to the side of him away from
    the rim and from the receiver's defender (`take_side`), then past him at 45 degrees
    downhill, carrying on across the way he came (turning the corner)."""
    rim = state.basket
    ux, uy = _unit(giver.position.x - rim.x, giver.position.y - rim.y)
    sx, sy = take_side(state, receiver, giver)
    top = Point(giver.position.x + OVER * sx, giver.position.y + OVER * sy)
    ax, ay = _unit(top.x - receiver.position.x, top.y - receiver.position.y)
    bx, by = -ux, -uy  # toward the rim
    along = ax * bx + ay * by
    sx, sy = _unit(ax - along * bx, ay - along * by)  # across: his run, square to the rim line
    tx, ty = _unit(bx + sx, by + sy)
    return top, Point(top.x + PAST * tx, top.y + PAST * ty)


def take_side(state: GameState, receiver: Player, giver: Player) -> tuple[float, float]:
    """Which side of the giver the receiver takes it on, a unit vector from the giver: away
    from the rim (over the top) and away from the receiver's defender, equally, so the
    giver's body is between the receiver and his man. Unguarded, or the two cancelling out:
    over the top."""
    rim = state.basket
    ux, uy = _unit(giver.position.x - rim.x, giver.position.y - rim.y)
    man = guarding(state, receiver)
    if man is None:
        return ux, uy
    dx, dy = _unit(giver.position.x - man.position.x, giver.position.y - man.position.y)
    if math.hypot(ux + dx, uy + dy) < 0.1:
        return ux, uy
    return _unit(ux + dx, uy + dy)


def start_handoff(state: GameState, giver: str, receiver: str) -> GameState:
    """`receiver` runs at `giver` for a hand-off (a play's `handoff` action)."""
    if receiver == giver or not _holds(state, giver):
        return state
    top, past = corner(state, state.player(receiver), state.player(giver))
    return _set(state, receiver, handoff_from=giver, target=top, route=(past,))


def _holds(state: GameState, pid: str) -> bool:
    return isinstance(state.ball, BallHeld) and state.ball.holder == pid


def approach(state: GameState) -> GameState:
    """Steer each receiver running at a giver: over the top of him while out of reach,
    then he runs the corner through. He stops running at it once the giver no longer has
    the ball, or he is out of reach having run the corner (his route is spent: he has been
    over the top) or been sent elsewhere."""
    for r in state.players:
        if r.handoff_from is None:
            continue
        g = state.player(r.handoff_from)
        out_of_reach = r.position.distance_to(g.position) > REACH
        if not _holds(state, g.id) or (out_of_reach and not r.route):
            state = _set(state, r.id, handoff_from=None)
            log.debug("tick %d: %s no longer running at %s", state.tick, r.id, g.id)
            continue
        if out_of_reach:
            top, past = corner(state, r, g)
            state = _set(state, r.id, target=top, route=(past,))
    return state


def can_hand_off(state: GameState, giver: str, receiver: str) -> bool:
    """`receiver` is running at `giver` for a hand-off, or is in reach of it."""
    r, g = state.player(receiver), state.player(giver)
    return r.team is g.team and r.id != g.id and (
        r.handoff_from == g.id or r.position.distance_to(g.position) <= REACH)


def request_handoff(state: GameState, cmd: HandOff) -> tuple[GameState, Event | None]:
    """Hand it off now if the receiver is in reach, else when he gets there."""
    ball = state.ball
    if not isinstance(ball, BallHeld) or ball.holder != cmd.giver:
        return state, CommandRejected(state.tick, repr(cmd), "giver does not have the ball")
    if ball.shot_at is not None:
        return state, CommandRejected(state.tick, repr(cmd), "giver is gathering a shot")
    if not can_hand_off(state, cmd.giver, cmd.receiver):
        return state, CommandRejected(state.tick, repr(cmd), "receiver is not coming for it")
    return replace(state, ball=replace(ball, handoff_to=cmd.receiver)), None


def keep_it(state: GameState, cmd: Command) -> GameState:
    """The holder takes the ball himself: a waiting hand-off is called off (the fake)."""
    ball = state.ball
    if (isinstance(ball, BallHeld) and ball.handoff_to is not None
            and isinstance(cmd, Drive | PullBack | Steer | Shoot)
            and getattr(cmd, "player", getattr(cmd, "shooter", None)) == ball.holder):
        log.debug("tick %d: %s keeps it", state.tick, ball.holder)
        return replace(state, ball=replace(ball, handoff_to=None))
    return state


def crowding(state: GameState, giver: Player, receiver: Player) -> Player | None:
    """The defender nearest the exchange, if he is within CROWD of it."""
    mid = Point((giver.position.x + receiver.position.x) / 2,
                (giver.position.y + receiver.position.y) / 2)
    near = [d for d in state.team(giver.team.opponent) if d.position.distance_to(mid) <= CROWD]
    return min(near, key=lambda d: d.position.distance_to(mid), default=None)


def bobble_chance(giver: Player, receiver: Player, crowd: Player | None) -> float:
    p = BOBBLE * tilt(giver.profile.passing, -SKILL_K) * tilt(receiver.profile.hands, -SKILL_K)
    if crowd is not None:
        p *= 1.0 + edge(crowd.profile.hands, receiver.profile.composure, CROWD_K)
    return min(1.0, p)


def take_chance(crowd: Player, receiver: Player) -> float:
    return min(1.0, TAKE * edge(crowd.profile.hands, receiver.profile.composure, 1.0))


def exchange(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    """Make a waiting hand-off once the receiver is in reach (module docstring)."""
    ball = state.ball
    if not isinstance(ball, BallHeld) or ball.handoff_to is None:
        return state, []
    giver, receiver = state.player(ball.holder), state.player(ball.handoff_to)
    if ball.shot_at is not None:
        return replace(state, ball=replace(ball, handoff_to=None)), []
    if receiver.position.distance_to(giver.position) > REACH:
        if receiver.handoff_from != giver.id:  # he has run on by: too late
            log.debug("tick %d: %s ran by %s", state.tick, receiver.id, giver.id)
            return replace(state, ball=replace(ball, handoff_to=None)), []
        return state, []
    crowd = crowding(state, giver, receiver)
    state = _set(state, receiver.id, handoff_from=None)
    if rng.random() < bobble_chance(giver, receiver, crowd):
        who = crowd.id if crowd is not None else None
        bobbled = HandoffBobbled(state.tick, giver.id, receiver.id, who)
        log.debug("tick %d: %s bobbles %s's hand-off (crowd %s)", state.tick, receiver.id, giver.id, who)
        if crowd is not None and rng.random() < take_chance(crowd, receiver):
            state = change_possession(state, crowd.team, crowd.id)
            return state, [bobbled, BallStripped(state.tick, crowd.id, receiver.id),
                           PossessionStarted(state.tick, str(state.offense), state.possession)]
        state = replace(state, ball=BallHeld(receiver.id))
        state = _set(state, receiver.id, target=receiver.position, route=(), velocity=Point(0.0, 0.0))
        return state, [bobbled]
    state = replace(state, ball=BallHeld(receiver.id, caught=state.tick))
    state = _set(state, giver.id, screen_for=receiver.id, screen_side="behind", screen_set=True,
                 handed_off=True, target=giver.position, route=(), velocity=Point(0.0, 0.0))
    state = _set(state, giver.id, screen_facing=facing(state, state.player(giver.id)))
    log.debug("tick %d: %s hands off to %s", state.tick, giver.id, receiver.id)
    return state, [HandedOff(state.tick, giver.id, receiver.id)]


def handed_off(state: GameState, giver: Player) -> bool:
    """He has handed it off and the receiver has turned the corner, RELEASE feet away."""
    return (giver.handed_off and giver.screen_for is not None
            and state.player(giver.screen_for).position.distance_to(giver.position) >= RELEASE)


def release_givers(state: GameState) -> GameState:
    """A giver no play has a part for leaves his screen once the receiver is RELEASE away."""
    cast = None
    for p in state.players:
        if not p.handed_off:
            continue
        if p.screen_for is None:
            state = _set(state, p.id, handed_off=False)
            continue
        cast = still_cast(state) if cast is None else cast
        if p.id not in cast and handed_off(state, p):
            state = _set(end_screen(state, p.id), p.id, handed_off=False)
    return state
