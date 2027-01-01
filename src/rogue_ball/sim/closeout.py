"""The closeout is a read (user, 2026-12-31: "closers either stop short or run the shooter
off the line depending on their read of opponent ability and their own judgement level").

When the ball goes to his man (thrown to him, or in his hands before he has dribbled) in
the half court, out past the layup's reach (sim/shooting.py SHORT_WITHIN: his shot there
is a jumper), with a man defender more than CLOSING_FROM off him, that defender is
closing out (`Player.closing`). He runs the closeout as before (sim/defense.py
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


def lean(state: GameState, defender: Player, man: Player, at: Point, rng: random.Random) -> float:
    """His lean to fly (> 0) or stop short (module docstring)."""
    p = defender.profile
    shooter = man.profile.three - man.profile.handle
    shooter += rng.gauss(0.0, READ_NOISE / tilt(p.awareness, JUDGE_K))
    turn = -CLOSEOUT_ANGLE * help_side(state, defender, man)
    run = defender.position.distance_to(short_spot(state, defender, man, at, turn))
    late = run / defender.max_speed - time_left(state, man)
    return shooter + LATE_K * late + GAMBLE_LEAN * (AVERAGE - p.discipline)


def flown(defender: Player, man: Player) -> bool:
    """A flyer is by his man: level with him, no longer closing on him."""
    by = defender.body.radius + man.body.radius + FLY_CLEAR + FLOWN_SLACK
    return defender.position.distance_to(man.position) <= by and closing_speed(defender, man) <= 0.0


def _read(state: GameState, d: Player, to: tuple[str, Point] | None,
          rng: random.Random) -> Player:
    """`d` with his closeout started, read, flown by or ended this tick."""
    if to is None or d.assignment != to[0] or state.transition \
            or state.calls[d.team] is not Scheme.MAN:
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


def read_closeouts(state: GameState, rng: random.Random) -> tuple[GameState, list[Event]]:
    """Each defender's closeout this tick: started, read, flown by or ended (module
    docstring)."""
    to = ball_to(state)
    defending = state.offense.opponent
    players = tuple(_run_on(state, p, _read(state, p, to, rng)) if p.team is defending else p
                    for p in state.players)
    return replace(state, players=players), []
