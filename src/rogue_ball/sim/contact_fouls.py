"""Fouls from contact: a whistle is a contact the bodies made, judged by who ran into whom.

No zone rate stands in for contact. Two contacts are judged, each from the bodies as they
move (positions, velocities, acceleration, hips, wingspan); the referees (sim/referees.py)
then call or miss each, and a missed one plays on.

On the shot (`shot_fouls`; sim/shooting.py prices it into the shot's odds and rolls it at the
release). While the shooter is in the air after the release (`air_window`: the fall of his
jump, sqrt(2h / g)), he carries on at his run and each defender carries on at his, braking at
his acceleration (not at all off his feet: a man who bit on a fake goes where his jump takes
him). If the defender's body meets the shooter's inside the window, his hit (`hit_speed`) is
their closing speed then, no more than his own run into him: a man running with the shooter
does not hit him. The foul is the hit, 1 - exp(-speed / FOUL_SPEED), x his
discipline (FOUL_K) and, near the rim, the shooter's finishing (DRAW_K: taking the contact,
not avoiding it). A man who went straight up in his space, or who stopped in time, has no
speed into him: verticality, clean, however close he is. The shooter's own run into a man
is not the defender's foul. So a reckless closeout, the help arriving late at the rim and a
man off his feet foul; a set man does not.

On the drive (`body_fouls`, from the bodies' runs into each other after they move, before
sim/contact.py pushes them apart). When the holder's body meets a defender's, each one's
hit (`hit_speed`: their closing speed, no more than his own run into the other) past leaning (LEAN: what his own steering adds in a tick, the push of two
bodies already in contact) is a hit, and who was where decides whose:

- the defender set (below STANDING, hips squared to the holder within SET_FACING, feet
  outside the restricted area): the holder ran into him. A charge, 1 - exp(-hit /
  CHARGE_SPEED) of the holder's hit: an offensive foul, the ball over where it happened
  (sim/shot_clock.py `dead_ball_turnover`), thrown in from the sideline nearest it. Not a team foul (the NBA counts no offensive
  foul toward the penalty).
- the defender moving into the holder (his own hit): a blocking foul, 1 - exp(-hit /
  BLOCK_SPEED) x discipline. On a man gathering a shot it is a shooting foul: two free
  throws, three on a three (the shot does not go up). Off the shot, a personal foul
  (sim/common_fouls.py `personal_foul`: free throws in the bonus, else the offense keeps it).
- anything else (a set man in the restricted area, a man giving ground, a man posting up
  backing into his defender, which sim/post.py plays): play on; the contact is all there is.

One whistle a tick at most: the hardest hit. Reach-ins (a hand into the handler's body on
a strip) wait for the strip to be a hand path (sim/onball.py): the hook is here, a hand
envelope meeting the body before the ball.

FOUL_SPEED, BLOCK_SPEED and CHARGE_SPEED are fit to the NBA's free-throw rate and charges
(docs/working_plan.md, "Fouls from contact").
"""

import logging
import math
import random

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.sim import referees
from rogue_ball.sim.common_fouls import personal_foul
from rogue_ball.sim.events import CallMissed, Charge, Event, ShootingFoul
from rogue_ball.sim.fouls import send_to_line
from rogue_ball.sim.inbound import sideline_spot
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.shot_clock import dead_ball_turnover
from rogue_ball.sim.state import BallHeld, GameState, Player

log = logging.getLogger(__name__)

GRAVITY = 32.17  # feet per second squared
FOUL_SPEED = 12.0  # ft/s: a body meeting the shooter this fast fouls 1 - 1/e (fit: working_plan)
FOUL_K = 1.0  # discipline: x1.65 for the least disciplined defender ... x0.61 the most
DRAW_K = 0.5  # finishing, near the rim: x0.78 ... x1.28
BLOCK_SPEED = 195.0  # ft/s: bodies bump all trip long; nearly all of it is let go (fit)
CHARGE_SPEED = 265.0  # ft/s: likewise for the holder running into a set man (fit)
STANDING = 3.0  # ft/s: a defender slower than this is set (sim/screens.py STANDING)
SET_FACING = math.radians(60)  # his hips this near square to the holder: set to take him


def air_window(vertical_in: float) -> float:
    """Seconds from the top of a jump of `vertical_in` inches to the floor."""
    return math.sqrt(2.0 * (vertical_in / 12.0) / GRAVITY)


def _toward(p: Player, at: Point) -> float:
    """His speed toward `at`, ft/s (negative: away)."""
    d = p.position.distance_to(at)
    if d == 0.0:
        return 0.0
    return (p.velocity.x * (at.x - p.position.x) + p.velocity.y * (at.y - p.position.y)) / d


def hit_speed(gap: float, his_run: float, other_run: float, brake: float,
              window: float) -> float:
    """His hit, ft/s: a man running `his_run` at another (who runs `other_run` back at him),
    braking at `brake`, meets him once the `gap` (feet to go) closes, inside `window`
    seconds; his hit is the closing speed then, but no more than his own run (the rest is
    the other man running into him). 0 if they do not meet while he still runs at him."""
    closing = his_run + other_run
    if his_run <= 0.0 or closing <= 0.0:
        return 0.0
    t = 0.0
    if gap > 0.0:
        if brake == 0.0:
            t = gap / closing
        else:
            disc = closing * closing - 2.0 * brake * gap
            if disc < 0.0:
                return 0.0
            t = (closing - math.sqrt(disc)) / brake
    if t > window:
        return 0.0
    return max(0.0, min(his_run, closing) - brake * t)


def shot_fouls(state: GameState, shooter_id: str, window: float,
               finish: float) -> dict[str, float]:
    """Each defender's odds of fouling the shot from the state at its release, the shooter
    in the air for `window` seconds after it (see the module docstring), the shot `finish`
    of the way from a jumper (0) to a finish (1): only those whose body meets his."""
    shooter = state.player(shooter_id)
    draw = tilt(shooter.profile.finishing, DRAW_K) ** finish
    odds = {}
    for d in state.team(shooter.team.opponent):
        gap = d.position.distance_to(shooter.position) - d.body.radius - shooter.body.radius
        brake = 0.0 if d.aloft_until > state.tick else d.acceleration
        hit = hit_speed(gap, _toward(d, shooter.position), _toward(shooter, d.position),
                        brake, window)
        if hit > 0.0:
            p = (1.0 - math.exp(-hit / FOUL_SPEED)) * tilt(d.profile.discipline, -FOUL_K) * draw
            odds[d.id] = min(1.0, p)
    return odds


def _set(defender: Player, holder: Player, rim: Point) -> bool:
    """Standing, hips square to the holder, outside the restricted area: his spot is his."""
    speed = math.hypot(defender.velocity.x, defender.velocity.y)
    off = math.remainder(defender.squared - defender.position.angle_to(holder.position), math.tau)
    return (speed < STANDING and abs(off) <= SET_FACING
            and defender.position.distance_to(rim) > court.RESTRICTED_AREA_RADIUS)


def body_hits(moved: GameState, tick_hz: int) -> list[tuple[str, str, float]]:
    """The holder's contacts this tick, from `moved` (the bodies after they moved, before
    they are pushed apart): (call, defender, odds) for each defender whose body overlaps his
    with a hit past leaning; call is referees.CHARGE or referees.BLOCKING_FOUL."""
    ball = moved.ball
    if not isinstance(ball, BallHeld):
        return []
    holder = moved.player(ball.holder)
    if holder.posting:
        return []
    hits = []
    for d in moved.team(holder.team.opponent):
        if d.position.distance_to(holder.position) >= d.body.radius + holder.body.radius:
            continue
        his, theirs = _toward(holder, d.position), _toward(d, holder.position)
        if _set(d, holder, moved.basket):
            hit = hit_speed(0.0, his, theirs, 0.0, 0.0) - holder.acceleration / tick_hz
            if hit > 0.0:
                hits.append((referees.CHARGE, d.id, 1.0 - math.exp(-hit / CHARGE_SPEED)))
            continue
        hit = hit_speed(0.0, theirs, his, 0.0, 0.0) - d.acceleration / tick_hz
        if hit > 0.0:
            p = (1.0 - math.exp(-hit / BLOCK_SPEED)) * tilt(d.profile.discipline, -FOUL_K)
            hits.append((referees.BLOCKING_FOUL, d.id, min(1.0, p)))
    return hits


def body_fouls(moved: GameState, state: GameState, rng: random.Random,
               tick_hz: int) -> tuple[GameState, list[Event]]:
    """The holder's contacts this tick (`body_hits` of `moved`), the hardest first: rolled,
    then looked at by the crew; `state` is the tick after the bodies were pushed apart."""
    hits = sorted(body_hits(moved, tick_hz), key=lambda h: -h[2])
    for call, defender, odds in hits:
        if rng.random() >= odds:
            continue
        holder = state.ball.holder
        a, b = state.player(holder).position, state.player(defender).position
        at = Point((a.x + b.x) / 2, (a.y + b.y) / 2)
        look = referees.whistle(state, call, at, (holder, defender), rng)
        x, y = round(at.x, 1), round(at.y, 1)
        offender = holder if call == referees.CHARGE else defender
        if not look.called:
            log.debug("tick %d %s missed on %s by %s", state.tick, call, offender, look.ref)
            return state, [CallMissed(state.tick, call, offender, look.ref, x, y)]
        log.debug("tick %d %s: %s on %s", state.tick, call, offender, holder)
        if call == referees.CHARGE:
            state, started = dead_ball_turnover(state, a, sideline_spot(a))
            return state, [Charge(state.tick, holder, defender, look.ref, x, y), started]
        if state.ball.shot_at is not None:
            shots = 3 if court.is_three_point(a, state.basket) else 2
            return send_to_line(state, holder, shots, tick_hz), [
                ShootingFoul(state.tick, holder, defender, look.ref, x, y)]
        return personal_foul(state, state.player(holder), state.player(defender), tick_hz)
    return state, []
