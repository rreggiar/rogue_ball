"""Free control of the ball-handler with h / j / k / l (experimental, `--steer`). Pure; no pygame.

Directions are on the screen, as vim reads them: h left, j down, k up, l right; two keys
held together go diagonally. The court is drawn isometrically (render/iso.py: screen x
follows court x + y, screen y follows court x - y), so each screen direction is a
diagonal on the court. Control follows the ball: whoever on the user's team holds it.
"""

from rogue_ball.sim.commands import Command, Steer
from rogue_ball.sim.state import BallHeld, GameState, Team

STEER_KEYS: dict[str, tuple[float, float]] = {  # key -> court direction of that screen move
    "h": (-1.0, -1.0),  # left
    "j": (1.0, -1.0),  # down
    "k": (-1.0, 1.0),  # up
    "l": (1.0, 1.0),  # right
}


def steer_direction(held: set[str]) -> tuple[float, float]:
    """The court direction of the steering keys held; (0, 0) for none (or opposites)."""
    dx = sum(STEER_KEYS[k][0] for k in held if k in STEER_KEYS)
    dy = sum(STEER_KEYS[k][1] for k in held if k in STEER_KEYS)
    return dx, dy


def steer_command(state: GameState, team: Team, held: set[str], was_steering: bool) -> Steer | None:
    """The Steer to send this frame: a direction while keys are held, one stop when they are
    let go, else nothing. Only `team`'s ball-handler with the ball in his hands is steered."""
    ball = state.ball
    if not (isinstance(ball, BallHeld) and state.player(ball.holder).team is team):
        return None
    dx, dy = steer_direction(held)
    if (dx, dy) == (0.0, 0.0):
        return Steer(ball.holder, 0.0, 0.0) if was_steering else None
    return Steer(ball.holder, dx, dy)


def queue_steer(pending: list[Command], steer: Steer | None) -> list[Command]:
    """`pending` with `steer` replacing any Steer still waiting for the sim's next step.
    The screen runs faster than the sim: a tap's go and its stop can both land before
    the step, and the latest must win (keeping the first sent a tap to the sideline)."""
    if steer is None:
        return pending
    return [c for c in pending if not isinstance(c, Steer)] + [steer]
