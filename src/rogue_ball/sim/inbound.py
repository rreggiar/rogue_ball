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

Where the ball is thrown in (NBA rule numbers; official.nba.com):
- after a made basket, from behind the baseline under that rim (rule 8-III.3), beside the
  lane (`inbound_spot`); also to start the 2nd-4th periods (rule 6-I.2, sim/periods.py);
- after a violation or a stop in play, from the boundary line nearest where it happened:
  out of bounds at the line nearest the spot (rule 10-I, `nearest_line_spot`); the shot
  clock on the sideline nearest where play stopped (rule 7-III); three seconds on the
  sideline at the free-throw line extended (rule 10-VI, `free_throw_line_spot`); the
  backcourt at the midcourt line (rule 10-IX, `midcourt_spot`); a timeout called in live
  play on the sideline nearest the ball (rule 5-VII.4, sim/timeouts.py); late in the game
  after a timeout, at the 28-ft hash in the frontcourt if the team chooses (rule 5-VI.7,
  `hash_spot`); five seconds at the same spot (rule 10-III.2).
A sideline inbounder stands INBOUND_BEHIND out past the sideline (court.SIDELINE_APRON);
his receiver comes to meet the ball MEET_OFF the line, a few feet up the floor
(`meet_spot`): the default alignment for a sideline throw-in; there are no sideline plays.
A throw-in from the frontcourt (or at midcourt) gives the offense its frontcourt (rule
8-III.5: it may not go back), except in the last two minutes (sim/bounds.py).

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
from rogue_ball.sim.lanes import jump_lane, lane_risk, throw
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
PICKUP_RANGE = 2.5  # feet: the inbounder picks the ball up from this close: about a man's
# reach to a ball on the floor (sim/hands.py), so he can bend for one at a teammate's feet
SET_RANGE = 0.5  # feet: he throws it in once this close to his spot
INBOUND_BEHIND = 2.0  # feet out past the line (within court.BASELINE_APRON / SIDELINE_APRON)
INBOUND_SIDE = 9.0  # feet across from the rim: just outside the lane
MEET_IN = 14.0  # the point guard meets the ball this far in from the baseline
MEET_SIDE = 14.0  # and this far across from the rim, on the inbounder's side
MEET_OFF = 12.0  # placeholder: a sideline throw-in's receiver meets it this far off the line
MEET_UP = 6.0  # and this far up the floor from it
MEET_FRONTCOURT = 3.0  # feet: a frontcourt receiver stays at least this far past half court
SIDELINE_FROM_BASELINE = 3.0  # feet: a sideline spot is never in the corner past this
HASH_FROM_BASELINE = 28.0  # the hash mark: the late-game throw-in line (rule 5-VI.7)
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


def on_sideline(spot: Point) -> bool:
    """A throw-in from `spot` is taken over a sideline, not a baseline."""
    return spot.y < 0.0 or spot.y > court.WIDTH


def sideline_spot(at: Point, rim: Point | None = None) -> Point:
    """Out of bounds over the sideline nearer `at`, level with it; given `rim`, no nearer
    that rim's baseline than the free-throw line extended (the limit on a sideline throw-in
    in rules 10-IV and 10-XIII)."""
    x = min(max(at.x, SIDELINE_FROM_BASELINE), court.LENGTH - SIDELINE_FROM_BASELINE)
    if rim is not None:
        base, toward = _baseline(rim)
        if (x - base) * toward < court.FREE_THROW_LINE_FROM_BASELINE:
            x = base + toward * court.FREE_THROW_LINE_FROM_BASELINE
    y = -INBOUND_BEHIND if at.y < court.WIDTH / 2 else court.WIDTH + INBOUND_BEHIND
    return Point(x, y)


def nearest_line_spot(at: Point) -> Point:
    """Out of bounds over the line nearest `at` (rule 10-I): a sideline, or a baseline,
    beside the lane there as after a make (the backboard's support stands behind it)."""
    to_side = min(at.y, court.WIDTH - at.y)
    to_base = min(at.x, court.LENGTH - at.x)
    if to_side <= to_base:
        return sideline_spot(at)
    rim = court.LEFT_RIM if at.x < court.HALF_LENGTH else court.RIGHT_RIM
    spot = inbound_spot(rim, 1.0 if at.y >= rim.y else -1.0)
    return Point(spot.x, at.y) if abs(at.y - rim.y) > INBOUND_SIDE else spot


def free_throw_line_spot(rim: Point, at: Point) -> Point:
    """On the sideline nearer `at`, at `rim`'s free-throw line extended (rule 10-VI)."""
    base, toward = _baseline(rim)
    return sideline_spot(Point(base + toward * court.FREE_THROW_LINE_FROM_BASELINE, at.y))


def midcourt_spot(at: Point) -> Point:
    """On the sideline nearer `at`, at the midcourt line (rule 10-IX)."""
    return sideline_spot(Point(court.HALF_LENGTH, at.y))


def hash_spot(basket: Point, at: Point) -> Point:
    """On the sideline nearer `at`, at the 28-ft hash in the frontcourt of the team
    attacking `basket` (rule 5-VI.7)."""
    base, toward = _baseline(basket)
    return sideline_spot(Point(base + toward * HASH_FROM_BASELINE, at.y))


def meet_spot(spot: Point, basket: Point) -> Point:
    """Where the receiver comes to meet a throw-in from `spot` by the team attacking
    `basket`. Behind a baseline: MEET_IN up the floor and MEET_SIDE across, on the
    inbounder's side. Over a sideline: MEET_OFF in from the line, MEET_UP ahead of the ball
    toward the frontcourt; in the frontcourt, MEET_UP back toward half court instead (he
    comes to the ball facing the rim), but never into the backcourt."""
    if not on_sideline(spot):
        x, toward = _baseline(spot)
        side = 1.0 if spot.y >= court.WIDTH / 2 else -1.0
        return Point(x + toward * MEET_IN, court.WIDTH / 2 + side * MEET_SIDE)
    base, toward = _baseline(basket)
    along = (spot.x - base) * toward  # feet from the offense's baseline
    half = court.HALF_LENGTH
    if along >= half:  # the backcourt, or the midcourt line: ahead into the frontcourt
        along -= MEET_UP
    else:  # the frontcourt: back up toward half court, staying in it
        along = min(along + MEET_UP, half - MEET_FRONTCOURT)
    y = MEET_OFF if spot.y < 0.0 else court.WIDTH - MEET_OFF
    return Point(base + toward * along, y)


def apply_inbound_call(state: GameState, cmd: SetInbounder) -> tuple[GameState, Event]:
    if cmd.slot is not None and cmd.slot not in range(1, 6):
        return state, CommandRejected(state.tick, repr(cmd), "inbounder must be slot 1-5")
    state = replace(state, inbound=state.inbound.set(cmd.team, cmd.slot))
    return state, InbounderSet(state.tick, str(cmd.team), cmd.slot)


def inbound_pair(state: GameState, offense: Team, near: Point) -> tuple[Player, Player]:
    """(inbounder, receiver): the team's chosen slot, else the player nearest `near` (the
    rim after a make, the spot after a timeout) other than the primary handler; the
    primary receives (the secondary if the primary inbounds)."""
    slot = state.inbound[offense]
    if slot is None:
        first = primary(state, offense)
        inbounder = min((p for p in state.team(offense) if p.id != first),
                        key=lambda p: p.position.distance_to(near))
    else:
        inbounder = state.player(f"{offense}-{slot}")
    return inbounder, state.player(receiver_for(state, offense, inbounder.id))


def dead_ball(state: GameState, tick_hz: int) -> GameState:
    """Hand a made basket to the other team: the ball drops under the rim it went through."""
    rim, offense = state.basket, state.offense.opponent
    inbounder, receiver = inbound_pair(state, offense, rim)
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
    meet = meet_spot(ball.spot, state.basket)
    ready = state.player(ball.receiver).position.distance_to(meet) <= MEET_READY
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
    nobody would read (None if nobody is open). A throw-in that must go into the
    frontcourt (`GameState.frontcourt`, sim/bounds.py) goes only to a man MEET_FRONTCOURT
    past half court."""
    mates = [ball.receiver, *(p.id for p in state.team(state.offense)
                              if p.id not in (ball.receiver, ball.inbounder))]
    if state.frontcourt == state.possession:
        mates = [m for m in mates if _past_half(state, state.player(m).position) >= MEET_FRONTCOURT]
    return next((m for m in mates if lane_risk(state, ball.inbounder, m, tick_hz) is None),
                None)


def _past_half(state: GameState, at: Point) -> float:
    """Feet `at` lies past half court into the offense's frontcourt (sim/bounds.py has the
    same measure; it imports this module)."""
    toward = -1.0 if state.basket.x < court.HALF_LENGTH else 1.0
    return (at.x - court.HALF_LENGTH) * toward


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
    thrown, event = throw(replace(state, ball=BallHeld(ball.inbounder)), cmd, tick_hz)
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
        go = {ball.inbounder: ball.end, ball.receiver: meet_spot(ball.spot, state.basket)}
    elif isinstance(ball, BallOut):
        go = {ball.inbounder: ball.spot}
        if not ball.steered:
            go[ball.receiver] = meet_spot(ball.spot, state.basket)
    else:
        return state
    players = tuple(replace(p, target=go[p.id]) if p.id in go else p for p in state.players)
    return replace(state, players=players)
