"""The closeout is a read (user, 2026-12-31: "closers either stop short or run the shooter
off the line depending on their read of opponent ability and their own judgement level").

When the ball goes to his man (thrown to him, or in his hands before he has dribbled) in
the half court, out past the layup's reach (sim/shooting.py SHORT_WITHIN: his shot there
is a jumper), with his closer more than CLOSING_FROM off him, that defender is closing
out (`Player.closing`). His closer (`closer_for`) is his man defender, or in a zone the
defender who steps out to the ball where it is caught (sim/defense.py `zone_on_ball`):
the zone and the low man close out by the same read (user, 2026-12-31: "yes, zone and low
man close out by the same read"; the low man was already a man defender closing out). He runs the closeout as before (sim/defense.py
`closeout_spot`) until he has read it, after his reaction time (sim/reaction.py: awareness),
and then commits to how he arrives (`Player.closeout`):

- stop short (SHORT): balanced at arm's length on his closeout line (sim/defense.py
  `short_spot`), braking in chop steps (`chop`: he plans his stop at a share of his
  braking, so he starts sooner). He takes away the drive and concedes a contested look. Set within his hand's
  reach, he is a man a shot fake can sell (sim/fake.py).
- run him off the line (FLY): at the shooter's shoulder on the side he takes away, aiming
  past it (`fly_spot`), so he plans no stop: his hand is at the shot as he goes by, the
  drive beats a man carrying his run (sim/readiness.py, sim/onball.py), a fake sells a man
  who cannot stop short of the shooter even more (sim/fake.py, "carried"), and a shooter
  who rises into his run is met (sim/contact_fouls.py). Once by (FLOWN) he guards him as
  any man.

His read (`lean`) weighs the shooter as he reads him, his three against his handle (which
hurts more: the shot or the drive), read off by noise that a poor judge (low awareness)
reads wider, JUDGE_K; how late he is, his run to the short spot against the time the
shooter needs before his shot can go up (flight left and his gather, sim/gather.py),
LATE_K: a man who cannot get there in time can only run at the shot; and his discipline,
GAMBLE_LEAN: a gambler flies. He flies if it leans past 0. No odds table: the read picks
the spot, and the geometry of the run there does the rest, for both teams alike.

The closeout ends when his man no longer has the ball coming or in his hands, or has put
it on the floor (the on-ball duel takes over)."""

import logging
import random

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.defense import (
    CLOSEOUT_ANGLE,
    CLOSING_FROM,
    FLOWN,
    FLY,
    FLY_CLEAR,
    SHORT,
    catch_point,
    fly_spot,
    fly_through,
    help_side,
    short_spot,
    zone_on_ball,
)
from rogue_ball.sim.events import Event
from rogue_ball.sim.fake import closing_speed
from rogue_ball.sim.gather import expected_gather, gathering_left
from rogue_ball.sim.profile import AVERAGE, tilt
from rogue_ball.sim.reaction import reaction_ticks
from rogue_ball.sim.shooting import SHORT_WITHIN
from rogue_ball.sim.state import BallHeld, BallInFlight, GameState, Player, Scheme

log = logging.getLogger(__name__)

HZ = 20  # sim ticks a second (sim/step.py TICK_HZ)
READ_NOISE = 0.15  # placeholder: SD of an average judge's read of a shooter's three less his handle
JUDGE_K = 2.0  # awareness: the noise x2.7 for the least aware, x0.37 for the most
LATE_K = 0.3  # placeholder: lean to fly per second he would arrive short after the shot can go up
GAMBLE_LEAN = 0.3  # placeholder: lean to fly per point of discipline under average
FLOWN_SLACK = 1.5  # placeholder feet past the bodies' clearance a flyer going away from his man is by him


def ball_to(state: GameState) -> tuple[str, Point] | None:
    """(the man, where he has it) while the ball is thrown to a man or in his hands before
    he has dribbled; else None."""
    ball = state.ball
    if isinstance(ball, BallInFlight) and ball.receiver is not None:
        return ball.receiver, ball.end
    if isinstance(ball, BallHeld) and not ball.dribbled:
        return ball.holder, state.player(ball.holder).position
    return None


def time_left(state: GameState, man: Player) -> float:
    """Seconds until `man`'s shot can go up: the pass still in the air and his gather."""
    ball = state.ball
    if isinstance(ball, BallInFlight):
        return max(0, ball.arrival_tick - state.tick) / HZ + expected_gather(state, man.id)
    return gathering_left(state, HZ)


def lean(state: GameState, defender: Player, man: Player, at: Point,
         rng: random.Random | None) -> float:
    """His lean to fly (> 0) or stop short (module docstring); with no `rng`, his expected
    lean (the read without its noise)."""
    p = defender.profile
    shooter = man.profile.three - man.profile.handle
    if rng is not None:
        shooter += rng.gauss(0.0, READ_NOISE / tilt(p.awareness, JUDGE_K))
    turn = -CLOSEOUT_ANGLE * help_side(state, defender, man)
    run = defender.position.distance_to(short_spot(state, defender, man, at, turn))
    late = run / defender.max_speed - time_left(state, man)
    return shooter + LATE_K * late + GAMBLE_LEAN * (AVERAGE - p.discipline)


def flown(defender: Player, man: Player) -> bool:
    """A flyer is by his man: level with him, no longer closing on him."""
    by = defender.body.radius + man.body.radius + FLY_CLEAR + FLOWN_SLACK
    return defender.position.distance_to(man.position) <= by and closing_speed(defender, man) <= 0.0


def closer_for(state: GameState, man_id: str, at: Point) -> str | None:
    """Who closes out on `man_id` catching at `at`: his man defender, or in a zone the one
    who steps out to the ball there; None in other schemes."""
    defending = state.offense.opponent
    scheme = state.calls[defending]
    if scheme is Scheme.MAN:
        return next((d.id for d in state.team(defending) if d.assignment == man_id), None)
    if scheme is Scheme.ZONE_2_3:
        return zone_on_ball(state, state.team(defending), at)
    return None


def _taken(state: GameState, d: Player, man_id: str) -> bool:
    """A teammate of `d` is already closing out on `man_id`."""
    return any(p.id != d.id and p.closing is not None and p.closing[0] == man_id
               for p in state.team(d.team))


def _read(state: GameState, d: Player, to: tuple[str, Point] | None, closer: str | None,
          rng: random.Random | None) -> Player:
    """`d` with his closeout started, read, flown by or ended this tick. `closer`: who
    closes out on the ball's man now (`closer_for`); a zone closer keeps his closeout
    once started, as the ball's flight shifts the zone."""
    zone = state.calls[d.team] is Scheme.ZONE_2_3
    mine = to is not None and (d.assignment == to[0] if not zone
                               else (d.closing is not None and d.closing[0] == to[0])
                               or (d.id == closer and not _taken(state, d, to[0])))
    if to is None or not mine or state.transition \
            or state.calls[d.team] not in (Scheme.MAN, Scheme.ZONE_2_3):
        return replace(d, closing=None, closeout=None) if d.closing is not None else d
    man_id, at = to
    if d.closing is not None and d.closing[0] != man_id:
        d = replace(d, closing=None, closeout=None)
    if d.closing is None:
        if d.position.distance_to(at) <= CLOSING_FROM \
                or at.distance_to(state.basket) <= SHORT_WITHIN:
            return d
        return replace(d, closing=(man_id, state.tick))
    man = state.player(man_id)
    if d.closeout is None and state.tick - d.closing[1] >= reaction_ticks(d, HZ):
        read = FLY if lean(state, d, man, at, rng) > 0.0 else SHORT
        log.debug("tick %d %s closes out on %s: %s", state.tick, d.id, man_id,
                  "flying" if read == FLY else "short")
        return replace(d, closeout=read)
    if d.closeout == FLY and flown(d, man):
        return replace(d, closeout=FLOWN)
    return d


def _run_on(state: GameState, was: Player, d: Player) -> Player:
    """A flyer runs on through the shooter's shoulder (sim/defense.py `fly_through`, the
    waypoint after his target); his route is dropped when he is by or the closeout ends."""
    if d.closeout == FLY:
        man = state.player(d.closing[0])
        at = catch_point(state, man)
        turn = -CLOSEOUT_ANGLE * help_side(state, d, man)
        return replace(d, route=(fly_through(d, fly_spot(state, d, man, at, turn)),))
    if was.closeout == FLY:
        return replace(d, route=())
    return d


def read_closeouts(state: GameState,
                   rng: random.Random | None) -> tuple[GameState, list[Event]]:
    """Each defender's closeout this tick: started, read, flown by or ended (module
    docstring); with no `rng`, each read is the expected one (`lean`)."""
    to = ball_to(state)
    defending = state.offense.opponent
    closer = closer_for(state, *to) if to is not None else None
    players = tuple(_run_on(state, p, _read(state, p, to, closer, rng)) if p.team is defending
                    else p for p in state.players)
    return replace(state, players=players), []


def read_by(state: GameState, tick: int) -> GameState:
    """`state` at `tick`, the ball where it is now, with its closeouts as they stand then:
    started now, and each closer committed at his own reaction time, if that comes by
    `tick`, to his expected read (`read_closeouts` with no rng). How a look is priced
    against the sim's own closeouts (sim/autopilot.py `defended`)."""
    state, _ = read_closeouts(state, None)
    reads = sorted({d.closing[1] + reaction_ticks(d, HZ) for d in state.team(state.offense.opponent)
                    if d.closing is not None and d.closeout is None})
    for t in reads:
        if t > tick:
            break
        state, _ = read_closeouts(replace(state, tick=max(t, state.tick)), None)
    return replace(state, tick=tick)
