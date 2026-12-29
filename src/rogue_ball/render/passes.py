"""How a pass is drawn: along the line it was thrown, from hands to hands. Pure math, no
pygame.

The sim flies a pass in a straight line from where the passer let it go to the spot it was
led to (`BallInFlight.start` / `.end`), and the receiver runs to meet it there
(sim/passing.py). The renderer draws that line (`flight_point`): the ball leaves the
passer's hands and finishes in the catcher's, the few feet between hands and line closed
in the first and last part of the flight, so the ball never bends after a man who moves.
(Drawn between the two men's chests as they are on screen, as it was before passes were
led, the ball curved after a passer still running and a receiver running onto it.) It
follows the ball state at the visual time (`shown_ball`): a ball still in the passer's
hands until the throw tick, and still in the air until the catch tick, so neither end is
cut a tick short. It rises over that line, or dips under it, by the sim's own flight for
its pass type (sim/pass_types.py `lift`): a chest pass nearly flat, a long overhead pass
hanging high.
"""

from rogue_ball.court import Point
from rogue_ball.render.figure import Joint
from rogue_ball.sim.pass_types import lift
from rogue_ball.sim.state import Ball, BallHeld, BallInFlight, GameState
from rogue_ball.sim.step import TICK_HZ

LOFT_PER_FOOT = 0.03  # feet of loft at mid-flight per foot of pass


def shown_ball(prev: GameState, cur: GameState) -> Ball:
    """The ball as it is between `prev` and `cur` on screen. A change of hands lands on
    `cur.tick`, the end of the interval, so across a throw the ball is still held, and
    across a catch (or a steal) it is still in the air."""
    if isinstance(prev.ball, BallHeld) and isinstance(cur.ball, BallInFlight):
        return prev.ball
    if isinstance(prev.ball, BallInFlight) and isinstance(cur.ball, BallHeld):
        return prev.ball
    return cur.ball


def pass_progress(ball: BallInFlight, now: float) -> float:
    """0 at the throw .. 1 at the catch, at visual tick `now`."""
    span = max(1, ball.arrival_tick - ball.launch_tick)
    return min(max((now - ball.launch_tick) / span, 0.0), 1.0)


def pass_point(src: Joint, dst: Joint, f: float) -> Joint:
    """The ball `f` of the way from the passer's hands `src` to the receiver's `dst`."""
    x = src.at.x + (dst.at.x - src.at.x) * f
    y = src.at.y + (dst.at.y - src.at.y) * f
    loft = LOFT_PER_FOOT * src.at.distance_to(dst.at) * 4 * f * (1 - f)
    return Joint(Point(x, y), src.z + (dst.z - src.z) * f + loft)


def flight_point(ball: BallInFlight, src: Joint, dst: Joint, f: float) -> Joint:
    """The ball `f` of the way along its thrown line `start`..`end`: it leaves the passer's
    hands `src` and is in the catcher's `dst` at the catch, the gap to the line at either
    end fading (cubed) so the middle of the flight is the line itself; lifted off the
    hands-to-hands line by its flight's arc."""
    start, end = ball.start, ball.end
    lead, late = (1 - f) ** 3, f ** 3
    x = (start.x + (end.x - start.x) * f
         + (src.at.x - start.x) * lead + (dst.at.x - end.x) * late)
    y = (start.y + (end.y - start.y) * f
         + (src.at.y - start.y) * lead + (dst.at.y - end.y) * late)
    seconds = (ball.arrival_tick - ball.launch_tick) / TICK_HZ
    return Joint(Point(x, y), src.z + (dst.z - src.z) * f + lift(ball.pass_type, f, seconds))
