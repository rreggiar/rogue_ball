"""How high things are above the floor, for drawing only (the sim is flat). Pure math.

The sim moves the ball along the floor; the renderer lifts it: a shot arcs from the
release up over the rim and drops into it, a miss falls off the rim to where it lands,
and a pass travels at chest height.
"""

from rogue_ball.sim.state import BallInFlight, BallLoose, BallShot, GameState

RIM_HEIGHT = 10.0  # feet
RELEASE_HEIGHT = 8.0  # feet: where a jump shot leaves the hand
ARC_PER_FOOT = 0.3  # feet of arc above the straight line, per foot of shot distance
MIN_ARC = 3.0  # feet: even a lay-up goes up and in
PASS_HEIGHT = 4.0  # feet
CAROM_BOUNCE = 2.0  # feet of extra rise as a miss comes off the rim


def _progress(state: GameState) -> float:
    ball = state.ball
    span = max(1, ball.arrival_tick - ball.launch_tick)
    return min(max((state.tick - ball.launch_tick) / span, 0.0), 1.0)


def ball_height(state: GameState) -> float:
    """Feet above the floor of the ball at this tick (0 for a held ball)."""
    ball = state.ball
    if isinstance(ball, BallShot):
        f = _progress(state)
        arc = max(MIN_ARC, ARC_PER_FOOT * ball.start.distance_to(ball.end))
        return RELEASE_HEIGHT + (RIM_HEIGHT - RELEASE_HEIGHT) * f + 4 * arc * f * (1 - f)
    if isinstance(ball, BallLoose):
        f = _progress(state)
        return RIM_HEIGHT * (1 - f) + 4 * CAROM_BOUNCE * f * (1 - f)
    if isinstance(ball, BallInFlight):
        return PASS_HEIGHT
    return 0.0
