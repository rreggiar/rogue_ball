"""Made baskets: the ball drops through the net and the other team throws it in.

On a make the ball is dead (BallDead): it falls through the net to the floor under the rim.
Each team chooses its inbounder by slot (`SetInbounder`); by default it is the player
nearest the rim other than the point guard, and the point guard receives (the 2 if the 1
inbounds). The inbounder takes the ball as soon as it is in reach, out of the net if he is
under it (BallOut), steps out behind the baseline beside the lane and throws it in to the
receiver, who comes back toward the ball to meet it. Nobody can shoot, drive or pass a dead
ball; the defense uses the time to get back (sim/transition.py).
"""

import math
from dataclasses import replace

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim.commands import SetInbounder
from rogue_ball.sim.events import CommandRejected, Event, Inbounded, InbounderSet
from rogue_ball.sim.passing import flight_ticks
from rogue_ball.sim.possession import change_possession, spot_for
from rogue_ball.sim.state import BallDead, BallInFlight, BallOut, GameState, Player, Team

DROP_SECONDS = 0.8  # a ball falls the 10 ft from the rim to the floor in about 0.8 s
REACH_SECONDS = 0.45  # by then it has fallen below 7 ft: in reach of a player under the rim
PICKUP_RANGE = 1.5  # feet: the inbounder picks the ball up from this close
SET_RANGE = 0.5  # feet: he throws it in once this close to his spot
INBOUND_BEHIND = 2.0  # feet behind the baseline (within court.BASELINE_APRON)
INBOUND_SIDE = 9.0  # feet across from the rim: just outside the lane
MEET_IN = 14.0  # the point guard meets the ball this far in from the baseline
MEET_SIDE = 14.0  # and this far across from the rim, on the inbounder's side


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
    other than the point guard; the point guard receives (the 2 if the 1 inbounds)."""
    slot = state.inbound[offense]
    if slot is None:
        receiver = state.player(f"{offense}-1")
        inbounder = min((p for p in state.team(offense) if p.id != receiver.id),
                        key=lambda p: p.position.distance_to(rim))
        return inbounder, receiver
    return state.player(f"{offense}-{slot}"), state.player(f"{offense}-{1 if slot != 1 else 2}")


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
    inbounder is late); throw it in once out at the spot."""
    ball = state.ball
    if isinstance(ball, BallDead) \
            and state.tick >= ball.launch_tick + math.ceil(REACH_SECONDS * tick_hz) \
            and state.player(ball.inbounder).position.distance_to(ball.end) <= PICKUP_RANGE:
        return replace(state, ball=BallOut(ball.inbounder, ball.receiver, ball.spot)), []
    if isinstance(ball, BallOut) \
            and state.player(ball.inbounder).position.distance_to(ball.spot) <= SET_RANGE:
        inbounder = state.player(ball.inbounder)
        catch = state.player(ball.receiver).position
        arrival = state.tick + flight_ticks(inbounder.position.distance_to(catch), tick_hz)
        thrown = BallInFlight(inbounder.id, ball.receiver, inbounder.position, catch,
                              state.tick, arrival)
        players = tuple(replace(p, target=spot_for(p))
                        if p.id in (inbounder.id, ball.receiver) else p
                        for p in state.players)
        return (replace(state, ball=thrown, players=players),
                [Inbounded(state.tick, inbounder.id, ball.receiver)])
    return state, []


def inbound_targets(state: GameState) -> GameState:
    """While the ball is dead: the inbounder goes to it, then out to his spot; the
    receiver comes back to meet it."""
    ball = state.ball
    if isinstance(ball, BallDead):
        go = {ball.inbounder: ball.end, ball.receiver: meet_spot(ball.spot)}
    elif isinstance(ball, BallOut):
        go = {ball.inbounder: ball.spot, ball.receiver: meet_spot(ball.spot)}
    else:
        return state
    players = tuple(replace(p, target=go[p.id]) if p.id in go else p for p in state.players)
    return replace(state, players=players)
