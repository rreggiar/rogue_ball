"""Made baskets: the ball drops through the net and the other team throws it in.

On a make the ball is dead (BallDead): it falls through the net to the floor under the rim.
Each team chooses its inbounder by slot (`SetInbounder`); by default it is the player
nearest the rim other than the primary handler, and the primary handler receives (the
secondary if the primary inbounds; sim/handlers.py). The inbounder takes the ball as soon as it is in reach, out of the net if he is
under it (BallOut), and steps out behind the baseline beside the lane while the receiver
comes back toward the ball to meet it. Once he is out at his spot he takes SET_SECONDS to
set his feet and find his man (`is_set`); then he can throw it in to any teammate (a
`Pass`: the throw-in is a pass, and a defender may read it). The sim never throws it for
him: the user's number keys do, or the autopilot's choice (`autopilot_throw`): the
receiver once the receiver is at his spot, or the first teammate no defender would read if
the receiver's lane is covered. If nobody is open it waits, and at FORCE_SECONDS throws to
the first open man, else to the receiver anyway. Nobody can shoot or drive a dead ball; the
defense uses the time to get back (sim/transition.py).

The five-second count runs from the moment he has the ball (BallOut); after a violation,
from the moment he is out at his spot, where the referee hands it to him (`handed`; the
sim has him fetch the dead ball and carry it there). At COUNT_SECONDS
without a throw it is a turnover (FiveSeconds): the other team takes it out at the same
spot, by its player nearest it, to its primary handler (the secondary if the primary takes
it out).
"""

import math

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.commands import Pass, SetInbounder
from rogue_ball.sim.events import (
    CommandRejected,
    Event,
    FiveSeconds,
    Inbounded,
    InbounderSet,
    PossessionStarted,
)
from rogue_ball.sim.handlers import primary, receiver_for
from rogue_ball.sim.lanes import jump_lane, lane_risk
from rogue_ball.sim.passing import launch_pass
from rogue_ball.sim.possession import change_possession, spot_for
from rogue_ball.sim.state import (
    BallDead,
    BallHeld,
    BallInFlight,
    BallOut,
    GameState,
    Player,
    Team,
)

DROP_SECONDS = 0.8  # a ball falls the 10 ft from the rim to the floor in about 0.8 s
REACH_SECONDS = 0.45  # by then it has fallen below 7 ft: in reach of a player under the rim
PICKUP_RANGE = 1.5  # feet: the inbounder picks the ball up from this close
SET_RANGE = 0.5  # feet: he throws it in once this close to his spot
INBOUND_BEHIND = 2.0  # feet behind the baseline (within court.BASELINE_APRON)
INBOUND_SIDE = 9.0  # feet across from the rim: just outside the lane
MEET_IN = 14.0  # the point guard meets the ball this far in from the baseline
MEET_SIDE = 14.0  # and this far across from the rim, on the inbounder's side
MEET_READY = 3.0  # feet: left alone, the inbounder throws once the receiver is this close
COUNT_SECONDS = 5.0  # the inbounder must throw it in within this long of having it
FORCE_SECONDS = 4.0  # left alone with nobody open, he throws it in anyway at this count
SET_SECONDS = 0.75  # placeholder: out at his spot, he sets his feet this long before a throw


def _baseline(rim_or_spot: Point) -> tuple[float, float]:
    """(x of the nearer baseline, +1 if the court runs toward +x from it)."""
    return (0.0, 1.0) if rim_or_spot.x < court.HALF_LENGTH else (court.LENGTH, -1.0)


def inbound_spot(rim: Point, side: float) -> Point:
    """Where the inbounder stands: behind the baseline under `rim`, on `side` (+1 / -1 in y)."""
    x, toward = _baseline(rim)
    return Point(x - toward * INBOUND_BEHIND, rim.y + side * INBOUND_SIDE)


def meet_spot(spot: Point) -> Point:
    """Where the receiver comes to meet a throw-in from `spot`."""
    x, toward = _baseline(spot)
    side = 1.0 if spot.y >= court.WIDTH / 2 else -1.0
    return Point(x + toward * MEET_IN, court.WIDTH / 2 + side * MEET_SIDE)


def apply_inbound_call(state: GameState, cmd: SetInbounder) -> tuple[GameState, Event]:
    if cmd.slot is not None and cmd.slot not in range(1, 6):
        return state, CommandRejected(state.tick, repr(cmd), "inbounder must be slot 1-5")
    state = replace(state, inbound=state.inbound.set(cmd.team, cmd.slot))
    return state, InbounderSet(state.tick, str(cmd.team), cmd.slot)


def _inbound_pair(state: GameState, offense: Team, rim: Point) -> tuple[Player, Player]:
    """(inbounder, receiver): the team's chosen slot, else the player nearest the rim
    other than the primary handler; the primary receives (the secondary if the primary
    inbounds)."""
    slot = state.inbound[offense]
    if slot is None:
        first = primary(state, offense)
        inbounder = min((p for p in state.team(offense) if p.id != first),
                        key=lambda p: p.position.distance_to(rim))
    else:
        inbounder = state.player(f"{offense}-{slot}")
    return inbounder, state.player(receiver_for(state, offense, inbounder.id))


def dead_ball(state: GameState, tick_hz: int) -> GameState:
    """Hand a made basket to the other team: the ball drops under the rim it went through."""
    rim, offense = state.basket, state.offense.opponent
    inbounder, receiver = _inbound_pair(state, offense, rim)
    side = 1.0 if receiver.position.y >= rim.y else -1.0
    state = change_possession(state, offense, inbounder.id)
    arrival = state.tick + math.ceil(DROP_SECONDS * tick_hz)
    ball = BallDead(rim, rim, state.tick, arrival, inbounder.id, receiver.id,
                    inbound_spot(rim, side))
    return replace(state, ball=ball)


def resolve_inbound(state: GameState, tick_hz: int) -> tuple[GameState, list[Event]]:
    """Take the dead ball once it is in reach (out of the net, or off the floor if the
    inbounder is late); make a throw-in called early once he is out; call five seconds if
    he has held it that long."""
    ball = state.ball
    if isinstance(ball, BallDead) \
            and state.tick >= ball.launch_tick + math.ceil(REACH_SECONDS * tick_hz) \
            and state.player(ball.inbounder).position.distance_to(ball.end) <= PICKUP_RANGE:
        return replace(state, ball=BallOut(ball.inbounder, ball.receiver, ball.spot,
                                           state.tick, handed=ball.handed)), []
    if not isinstance(ball, BallOut):
        return state, []
    if ball.out is None and state.player(ball.inbounder).position.distance_to(ball.spot) <= SET_RANGE:
        ball = replace(ball, out=state.tick)
        state = replace(state, ball=ball)
    if ball.called is not None and is_set(state, tick_hz):
        return throw_in(state, Pass(ball.inbounder, ball.called), tick_hz)
    if count(state, tick_hz) >= COUNT_SECONDS:
        return five_seconds(state)
    return state, []


def autopilot_throw(state: GameState, tick_hz: int) -> Pass | None:
    """The autopilot inbounder's throw, once he is out at his spot: to the first open man
    once the receiver is at his spot; with nobody open, wait until FORCE_SECONDS, then the
    first open man or else the receiver anyway. None: hold it."""
    ball = state.ball
    if not is_set(state, tick_hz):
        return None
    ready = state.player(ball.receiver).position.distance_to(meet_spot(ball.spot)) <= MEET_READY
    forced = count(state, tick_hz) >= FORCE_SECONDS
    target = _open_man(state, ball, tick_hz) if ready or forced else None
    if target is None and forced:
        target = ball.receiver
    return None if target is None else Pass(ball.inbounder, target)


def count(state: GameState, tick_hz: int) -> float:
    """Seconds on the five-second count: the inbounder has had the ball this long, or,
    handed it at his spot by the referee, has been out there this long."""
    ball = state.ball
    start = ball.out if ball.handed else ball.since
    return 0.0 if start is None else (state.tick - start) / tick_hz


def five_seconds(state: GameState) -> tuple[GameState, list[Event]]:
    """The count ran out: the other team takes the ball out at the same spot."""
    ball = state.ball
    offense = state.offense.opponent
    inbounder = min(state.team(offense), key=lambda p: p.position.distance_to(ball.spot))
    to = receiver_for(state, offense, inbounder.id)
    violation = FiveSeconds(state.tick, ball.inbounder)
    state = change_possession(state, offense, inbounder.id)
    state = replace(state, ball=BallOut(inbounder.id, to, ball.spot, state.tick))
    return state, [violation, PossessionStarted(state.tick, str(offense), state.possession)]


def is_set(state: GameState, tick_hz: int) -> bool:
    """The inbounder holds the ball out of bounds at his spot, and has had SET_SECONDS
    there to set his feet: ready to throw it in."""
    ball = state.ball
    return isinstance(ball, BallOut) and ball.out is not None \
        and state.player(ball.inbounder).position.distance_to(ball.spot) <= SET_RANGE \
        and state.tick - ball.out >= SET_SECONDS * tick_hz


def _open_man(state: GameState, ball: BallOut, tick_hz: int) -> str | None:
    """The receiver, unless a defender would read that pass: then the first teammate
    nobody would read (None if nobody is open)."""
    mates = [ball.receiver, *(p.id for p in state.team(state.offense)
                              if p.id not in (ball.receiver, ball.inbounder))]
    return next((m for m in mates if lane_risk(state, ball.inbounder, m, tick_hz) is None),
                None)


def throw_in(state: GameState, cmd: Pass, tick_hz: int) -> tuple[GameState, list[Event]]:
    """The inbounder throws the ball in to any teammate (a pass a defender may read), once
    he is out at his spot; called before then, the throw waits for him (`BallOut.called`).
    The inbounder and the receiver head on to their spots; a steered receiver keeps the
    run he was pointed on, and catches it on the move."""
    ball = state.ball
    if not isinstance(ball, BallOut) or cmd.passer != ball.inbounder:
        return state, [CommandRejected(state.tick, repr(cmd), "passer does not hold the ball")]
    if not is_set(state, tick_hz):
        return replace(state, ball=replace(ball, called=cmd.receiver)), []
    thrown, event = launch_pass(replace(state, ball=BallHeld(ball.inbounder)), cmd, tick_hz)
    if not isinstance(thrown.ball, BallInFlight):
        return state, [event]
    thrown, jumped = jump_lane(thrown, tick_hz)
    running = cmd.receiver if ball.steered and cmd.receiver == ball.receiver else None
    going = {ball.inbounder, ball.receiver, cmd.receiver} - {running}
    players = tuple(replace(p, target=spot_for(thrown, p)) if p.id in going else p
                    for p in thrown.players)
    return (replace(thrown, players=players),
            [event, Inbounded(state.tick, ball.inbounder, cmd.receiver), *jumped])


def inbound_targets(state: GameState) -> GameState:
    """While the ball is dead: the inbounder goes to it, then out to his spot; the
    receiver comes back to meet it, unless he is steered to get open."""
    ball = state.ball
    if isinstance(ball, BallDead):
        go = {ball.inbounder: ball.end, ball.receiver: meet_spot(ball.spot)}
    elif isinstance(ball, BallOut):
        go = {ball.inbounder: ball.spot}
        if not ball.steered:
            go[ball.receiver] = meet_spot(ball.spot)
    else:
        return state
    players = tuple(replace(p, target=go[p.id]) if p.id in go else p for p in state.players)
    return replace(state, players=players)
