"""How a pass is drawn: hand to hand, never to an empty spot. Pure math, no pygame.

The sim flies a pass in a straight line from where the passer stood to where the receiver
stood at the throw (`BallInFlight.start` / `.end`), then puts it in the receiver's hands
on `arrival_tick`, wherever he has run to by then. Drawn as is, a pass to a cutter lands
on an empty spot and the ball jumps several feet into his hands at the catch.

So the renderer draws the ball between the two players as they are on screen: it leaves
the passer's chest and arrives at the receiver's chest, moving `pass_progress` of the way
from one to the other, with a little loft. It follows the ball state at the visual time
(`shown_ball`): a ball still in the passer's hands until the throw tick, and still in the
air until the catch tick, so neither end is cut a tick short.
"""

from rogue_ball.court import Point
from rogue_ball.render.figure import Joint
from rogue_ball.sim.state import Ball, BallHeld, BallInFlight, GameState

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
