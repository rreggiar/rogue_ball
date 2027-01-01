"""Pass launch and arrival. A better passer (sim/profile.py) throws a crisper ball:
PASS_SPEED for an average one, so less time for a defender to read the lane.

A pass is thrown where the passer reads the receiver will be (`lead_spot`): along his run
for the ball's flight. An aware passer reads all of the run; a less aware one less of it
(`read_share`), so his ball arrives behind a cutter. The throw lands off its aim by a
placement error that grows with the pass's length and shrinks with the passer's passing
(`placement_sd`), and grows on a pass out of a stand under pressure (sim/stall.py
`harried`). The ball flies to where it was thrown, not to the man, so a defender
reads the real flight line (sim/lanes.py).

While it is in the air the receiver goes to where it comes down (`meet_the_ball`), unless
he is led in stride on a run at the rim. On arrival the receiver catches it if it comes down within his reach (`catch_reach`: his
wingspan and hands). A ball behind a running man is caught reaching back: his run stops
and he is not shot-ready. Beyond his reach it is loose (BallLoose `passed_by`): it flies on
past him as it was going and falls, bounces and rolls (`missed_path`, sim/ball_path.py);
whoever's hand it comes to first has it (sim/rebounding.py), and if it touches the floor
over a line it is out off the passing team.

How it is thrown (sim/pass_types.py) sets how long it flies and how high: a chest pass
inside its reach (`thrown_as`), an overhead pass beyond it, a long baseball toss from as
far as his toss rating makes it his usual pass (`toss_from`: only the few with a high one
throw it on a court's length), unless he reads that a defender would get a hand to it and
throws another (sim/lanes.py `throw`). His toss rating places the toss too (`thrown_sd`). His release speed is his passing,
and a little his strength (his weight): a quick small guard whips it about as hard as a
big man throws it."""

import math
import random

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.ball_path import BALL_RADIUS, BallPath, falling
from rogue_ball.sim.carom import comes_down
from rogue_ball.sim.commands import Pass
from rogue_ball.sim.events import CommandRejected, Event, PassCaught, PassMissed, PassStarted
from rogue_ball.sim.pass_types import STYLES, PassType, flight_seconds, height, reach
from rogue_ball.sim.profile import edge, tilt
from rogue_ball.sim.stall import harried
from rogue_ball.sim.state import BallHeld, BallInFlight, BallLoose, Body, GameState, Player

# An average passer's ball speed. Radar on elite U19 players' push passes (Li, Knjaz &
# Rupcic 2021, Int J Environ Res Public Health 18:700) measured 42.4 +- 4.3 km/h fresh,
# 38.6 ft/s, as the ball reached the target; 35 flew a measured median 33.5 ft/s after
# the whole-tick rounding (24 computer games, 2026-12-28), a 20-ft pass 0.08 s late.
PASS_SPEED = 40.0  # feet per second, for an average passer
PASSING_K = 0.3  # 34 ft/s for the worst passer, 47 for the best
STRENGTH_K = 0.15  # placeholder: speed x (weight / average) ** this: -2% at 192 lb, +2% at 252
TOSS_SKILL = 0.8  # placeholder: a specialist's toss rating (2.5% of sampled players), the reference for TOSS_FROM
TOSS_FROM = 55.0  # placeholder feet: a TOSS_SKILL man throws the toss this far or more (`toss_from`)
TOSS_K = 3.0  # toss: TOSS_FROM / edge(toss, TOSS_SKILL, this): 41 ft at 0.9, 74 at 0.7, 135 at average
TOSS_TOUCH = 1.5  # toss: its placement error / edge(toss, TOSS_SKILL, this): x0.86 at 0.9, x1.16 at 0.7
AT_THE_RIM = 2.0  # feet: a run that gains at least this on the rim is a run at it
LEAD_K = 1.0  # awareness: an average passer reads all of the run, the least aware 0.61 of it
LEAD_PASSES = 3  # refinements of the lead: the flight depends on how far ahead it is thrown
PLACEMENT = 0.04  # placeholder: feet of placement error (sd, each axis) per foot of pass, average passer
PLACEMENT_K = 1.0  # passing: the sd x1.65 for the worst passer, x0.61 for the best
CATCH_REACH = 3.0  # placeholder feet: how far off him an average man can still catch the ball
HANDS_K = 0.5  # hands: catch reach x0.78 worst .. x1.28 best
RUNNING = 5.0  # ft/s: a man this fast is on a run, and a ball behind it is caught reaching back
BEHIND = 1.0  # feet behind him, along his run, that a ball must come down to be reached back for
AVERAGE_WINGSPAN = Body().wingspan_in
AVERAGE_WEIGHT = Body().weight_lb


def pass_speed(passer: Player) -> float:
    """Feet per second he releases a chest pass at."""
    strength = (passer.body.weight_lb / AVERAGE_WEIGHT) ** STRENGTH_K
    return PASS_SPEED * tilt(passer.profile.passing, PASSING_K) * strength


def toss_from(passer: Player) -> float:
    """Feet from which the long baseball pass is his usual pass: TOSS_FROM for a specialist
    (TOSS_SKILL), nearer the better his toss, farther the worse, beyond a court's length for
    an average man: the toss stays rare because high ratings are (user, 2027-01-01: the
    rating is continuous, no threshold)."""
    return TOSS_FROM / edge(passer.profile.toss, TOSS_SKILL, TOSS_K)


def thrown_as(passer: Player, distance: float) -> PassType:
    """The pass he throws over `distance` unless he reads a reason not to: a chest pass
    inside its reach, overhead beyond it, the toss from his `toss_from`."""
    if distance <= reach(PassType.CHEST, pass_speed(passer)):
        return PassType.CHEST
    if distance >= toss_from(passer):
        return PassType.TOSS
    return PassType.OVERHEAD


def throwable(passer: Player, distance: float) -> list[PassType]:
    """The pass types he would throw over `distance`: a chest pass only inside its reach
    (beyond it, a line drive harder than he throws one), the toss only from his
    `toss_from`, a touch pass (bounce, lob) only with the passing it takes
    (`Style.skill`)."""
    def would(kind: PassType) -> bool:
        if passer.profile.passing < STYLES[kind].skill:
            return False
        if kind is PassType.CHEST:
            return distance <= reach(PassType.CHEST, pass_speed(passer))
        if kind is PassType.TOSS:
            return distance >= toss_from(passer)
        return distance <= STYLES[kind].longest
    return [kind for kind in PassType if would(kind)]


def pass_seconds(passer: Player, distance: float, kind: PassType | None = None) -> float:
    """Seconds his pass over `distance` is in the air (`kind` by default `thrown_as`)."""
    kind = kind or thrown_as(passer, distance)
    return flight_seconds(kind, distance, pass_speed(passer))


def flight_ticks(seconds: float, tick_hz: int) -> int:
    """Whole ticks for a flight of `seconds`: at least one."""
    return max(1, math.ceil(seconds * tick_hz))


def _reject(state: GameState, cmd: Pass) -> str | None:
    ids = {p.id for p in state.players}
    if cmd.passer not in ids or cmd.receiver not in ids:
        return "unknown player"
    if not (isinstance(state.ball, BallHeld) and state.ball.holder == cmd.passer):
        return "passer does not hold the ball"
    if state.ball.shot_at is not None:
        return "passer is gathering to shoot"
    if cmd.receiver == cmd.passer:
        return "cannot pass to self"
    if state.player(cmd.receiver).team is not state.player(cmd.passer).team:
        return "receiver is not a teammate"
    return None


def read_share(passer: Player) -> float:
    """How much of a receiver's run the passer reads: all of it for an average passer."""
    return min(1.0, tilt(passer.profile.awareness, LEAD_K))


def usual_pass(state: GameState, passer: Player, mate: Player) -> PassType:
    """The pass he throws to `mate` unless he reads a reason not to: `thrown_as` for the
    distance to where he leads him, not to where he stands (a man running at him is led
    nearer, a man running away farther)."""
    near = thrown_as(passer, passer.position.distance_to(mate.position))
    return thrown_as(passer, passer.position.distance_to(lead_spot(state, passer, mate, near)))


def lead_spot(state: GameState, passer: Player, mate: Player,
              kind: PassType | None = None) -> Point:
    """Where the passer throws to `mate`: along his run toward his target, at his current
    speed, for the ball's flight, as much of it as the passer reads (`read_share`). A man
    standing catches it where he stands. A man running at a spot nearer than he can stop
    (`Player.pull_up`: a spacing spot sliding along with him) is led to where he comes to
    rest, as much of the way as the passer reads (not a man running at the rim, who
    finishes on the run, `at_the_rim`): thrown at the spot, it lands behind a man
    who slides past it (user log leadPasses.jsonl, tick 7573: led 1.4 ft, he ran on 5 ft,
    the ball rolled over the sideline). Led for the flight of a `kind` pass (by default
    his `usual_pass`)."""
    kind = kind or usual_pass(state, passer, mate)
    share = read_share(passer)
    speed = math.hypot(mate.velocity.x, mate.velocity.y) * share
    if not speed:
        return mate.position
    left = mate.position.distance_to(mate.target)
    rest = mate.pull_up
    if mate.position.distance_to(rest) > left and not at_the_rim(state, mate):
        return Point(mate.position.x + (rest.x - mate.position.x) * share,
                     mate.position.y + (rest.y - mate.position.y) * share)
    at = mate.position
    for _ in range(LEAD_PASSES):
        flight = pass_seconds(passer, passer.position.distance_to(at), kind)
        at = short_of(mate.position, mate.target, max(left - speed * flight, 0.0))
    return at


def short_of(start: Point, to: Point, by: float) -> Point:
    """`by` feet from `to`, on the side `start` comes from (sim/driving.py's, which this
    module cannot import: driving leads back here through the defense)."""
    a = to.angle_to(start)
    return Point(to.x + by * math.cos(a), to.y + by * math.sin(a))


def placement_sd(passer: Player, distance: float) -> float:
    """Feet of placement error (sd, along each axis) on a pass of `distance` feet."""
    return PLACEMENT * distance / tilt(passer.profile.passing, PLACEMENT_K)


def thrown_sd(passer: Player, distance: float, kind: PassType) -> float:
    """Feet of placement error on a `kind` pass of `distance` feet: his `placement_sd`, times
    the type's own (`Style.placement`: an overhead pass or a toss is harder to place than a
    chest pass), over his passing for a touch pass (`Style.touch`), and for a toss over his
    toss against a specialist's (TOSS_TOUCH)."""
    style = STYLES[kind]
    sd = placement_sd(passer, distance) * style.placement / tilt(passer.profile.passing, style.touch)
    if kind is PassType.TOSS:
        sd /= edge(passer.profile.toss, TOSS_SKILL, TOSS_TOUCH)
    return sd


def catch_reach(receiver: Player) -> float:
    """How far off him `receiver` can still catch the ball: his length and his hands."""
    length = receiver.body.wingspan_in / AVERAGE_WINGSPAN
    return CATCH_REACH * length * tilt(receiver.profile.hands, HANDS_K)


def launch_pass(state: GameState, cmd: Pass, tick_hz: int, rng: random.Random | None = None,
                kind: PassType | None = None) -> tuple[GameState, Event]:
    """Put the ball in flight at state.tick, or reject the command. Thrown as `kind` (by
    default his `usual_pass`) at the lead (`lead_spot`), off it by the
    placement error when `rng` is given; without one, where the passer means to throw it
    (what a defense or a decision reads ahead of the throw)."""
    reason = _reject(state, cmd)
    if reason is not None:
        return state, CommandRejected(state.tick, repr(cmd), reason)
    passer = state.player(cmd.passer)
    receiver = state.player(cmd.receiver)
    start = passer.position
    kind = kind or usual_pass(state, passer, receiver)
    end = lead_spot(state, passer, receiver, kind)
    if rng is not None:
        sd = thrown_sd(passer, start.distance_to(end), kind) * harried(state, passer, tick_hz)
        end = Point(end.x + rng.gauss(0.0, sd), end.y + rng.gauss(0.0, sd))
    distance = start.distance_to(end)
    arrival = state.tick + flight_ticks(pass_seconds(passer, distance, kind), tick_hz)
    ball = BallInFlight(cmd.passer, cmd.receiver, start, end, state.tick, arrival,
                        pass_type=kind)
    event = PassStarted(state.tick, cmd.passer, cmd.receiver, round(distance, 2), arrival,
                        kind.value)
    return replace(state, ball=ball), event


def at_the_rim(state: GameState, p: Player) -> bool:
    """He is running at the rim he attacks, in the frontcourt: a cut, a roll, a curl."""
    rim = state.basket
    frontcourt = (p.position.x < court.HALF_LENGTH) == (rim.x < court.HALF_LENGTH)
    return frontcourt and p.target.distance_to(rim) < p.position.distance_to(rim) - AT_THE_RIM


def caught_run(state: GameState, p: Player) -> Player:
    """The catcher's run after the catch: a run at the rim goes on (a cutter finishes it
    instead of heading back out); any other pulls up from where he catches it
    (`Player.pull_up`). With the ball, where he goes is his handler's call, the user's keys or the computer's (sim/carrying.py)
    (user, 2026-12-23: the handler should no longer run himself to his alignment spot)."""
    if at_the_rim(state, p):
        return replace(p, route=())
    return replace(p, target=p.pull_up, route=())


def run_spot(p: Player, seconds: float) -> Point:
    """Where `p`'s run takes him in `seconds`: on along his heading at his current speed,
    no farther than his target. Not a straight run to the target: a man carried off his
    line (round a body, `movement.detour`) is going where he is heading."""
    speed = math.hypot(p.velocity.x, p.velocity.y)
    if not speed:
        return p.position
    run = min(speed * seconds, p.position.distance_to(p.target))
    return Point(p.position.x + p.velocity.x / speed * run,
                 p.position.y + p.velocity.y / speed * run)


def meet_the_ball(state: GameState, tick_hz: int) -> GameState:
    """While a pass is in the air (after every other job has set targets), its receiver
    goes to where it comes down and waits for it there, unless he is running at the rim
    and his run takes him within his reach of it when it gets there: a cutter or roller led
    in stride runs on, to finish it. He tracks the lob as it comes: checked every tick on
    the line he is really on (`run_spot`, his heading), the moment that line will not get
    him there he breaks off his cut for the ball. Checked on a straight run to his
    waypoint, a man pushed wide round a defender ran on to it and turned too late (seed 7
    tick 1156, 96 games on 3512948, 2026-12-29: led 2.4 ft off his rim spot, carried 3.8 ft
    wide of it round away-4, sent to the ball with 0.45 s left and 6.6 ft to go, missed by
    9.3)."""
    ball = state.ball
    if not isinstance(ball, BallInFlight):
        return state
    receiver = state.player(ball.receiver)
    left = max(0, ball.arrival_tick - state.tick) / tick_hz
    if at_the_rim(state, receiver) \
            and run_spot(receiver, left).distance_to(ball.end) <= catch_reach(receiver):
        return state
    players = tuple(replace(p, target=ball.end, route=()) if p.id == receiver.id else p
                    for p in state.players)
    return replace(state, players=players)


def behind_him(receiver: Player, at: Point) -> bool:
    """A ball at `at` is behind `receiver`'s run: he is running and it is BEHIND feet or
    more back along it."""
    v = receiver.velocity
    speed = math.hypot(v.x, v.y)
    if speed < RUNNING:
        return False
    along = ((at.x - receiver.position.x) * v.x + (at.y - receiver.position.y) * v.y) / speed
    return along <= -BEHIND


def reached_back(p: Player) -> Player:
    """A catch reaching back for a ball behind him: his run is over; he pulls up
    (`Player.pull_up`)."""
    return replace(p, target=p.pull_up, route=())


def velocity(ball: BallInFlight, frac: float, seconds: float) -> tuple[float, float, float]:
    """The pass's velocity (ft/s) `frac` of the way through its `seconds` of flight."""
    run = ball.start.distance_to(ball.end) / seconds
    a = math.atan2(ball.end.y - ball.start.y, ball.end.x - ball.start.x)
    df = 0.01
    rise = (height(ball.pass_type, min(frac + df, 1.0), seconds)
            - height(ball.pass_type, max(frac - df, 0.0), seconds)) \
        / ((min(frac + df, 1.0) - max(frac - df, 0.0)) * seconds)
    return run * math.cos(a), run * math.sin(a), rise


def missed_path(ball: BallInFlight, rim: Point, tick_hz: int) -> BallPath:
    """A pass nobody caught: on from where it came to the receiver, at its height and
    velocity there, falling, bouncing and rolling to rest or out of bounds."""
    seconds = max(1, ball.arrival_tick - ball.launch_tick) / tick_hz
    z = height(ball.pass_type, 1.0, seconds)
    arcs, out = falling(0.0, ball.end.x, ball.end.y, max(z, BALL_RADIUS),
                        *velocity(ball, 1.0, seconds))
    return BallPath(rim, tuple(arcs), 0.0, out, tick_hz)


def rolled(ball: BallInFlight, rim: Point, tick: int, tick_hz: int) -> BallLoose:
    """A pass nobody caught, loose on its path (`missed_path`); `end` and `arrival_tick`:
    where and when an average man could first take it (sim/carom.py `comes_down`)."""
    path = missed_path(ball, rim, tick_hz)
    down, end = comes_down(path)
    return BallLoose(ball.end, end, tick, tick + down, passed_by=ball.passer, path=path,
                     thrown_tick=ball.launch_tick)


def resolve_flight(state: GameState, tick_hz: int) -> tuple[GameState, list[Event]]:
    """Complete a pass whose arrival tick has been reached: caught within the receiver's
    reach (his run after it is `caught_run`; a ball behind his run is `reached_back` for),
    loose beyond it. His gather runs from the catch (sim/gather.py)."""
    ball = state.ball
    if not (isinstance(ball, BallInFlight) and state.tick >= ball.arrival_tick):
        return state, []
    receiver = state.player(ball.receiver)
    off = receiver.position.distance_to(ball.end)
    if off > catch_reach(receiver):
        missed = PassMissed(state.tick, ball.passer, ball.receiver, round(off, 2))
        return replace(state, ball=rolled(ball, state.basket, state.tick, tick_hz)), [missed]
    back = behind_him(receiver, ball.end)
    caught = PassCaught(state.tick, ball.passer, ball.receiver)
    after = reached_back(receiver) if back else caught_run(state, receiver)
    players = tuple(after if p.id == ball.receiver else p for p in state.players)
    held = BallHeld(ball.receiver, caught=state.tick, reached_back=back)
    return replace(state, ball=held, players=players), [caught]
