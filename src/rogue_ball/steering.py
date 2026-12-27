"""Free control of the ball-handler with h / j / k / l or the arrows. Pure; no pygame.

Directions are on the screen, as vim reads them: h left, j down, k up, l right (the arrows
the same); two keys held together go diagonally. The court is drawn isometrically
(render/iso.py: screen x follows court x + y, screen y follows court x - y), so each screen
direction is a diagonal on the court.

Control follows the ball: whoever on the user's team holds it with a live dribble, or,
while the ball is out, the inbound's receiver getting open; steered through the throw, he
keeps the keys on the catch. Otherwise keys
held through a change of hands (a pass, a shot and its rebound, a hand-off) or through a
picked-up dribble steer nobody until they are let go: the receiver does not inherit the
passer's run, and the sim is not sent steers it must refuse (user, 2026-12-22: "the
tooltip freaking out when steering is used and all the rejections"). Keys first pressed
while a pass is in the air to a teammate are his: they steer him from the catch (user,
2026-12-24: "I hit move ... but need to hit again").
"""

from dataclasses import dataclass

from rogue_ball.sim.commands import Command, HandOff, Pass, Shoot, Steer
from rogue_ball.sim.state import BallHeld, BallInFlight, BallOut, GameState, Team

STEER_KEYS: dict[str, tuple[float, float]] = {  # key -> court direction of that screen move
    "h": (-1.0, -1.0),  # left
    "j": (1.0, -1.0),  # down
    "k": (-1.0, 1.0),  # up
    "l": (1.0, 1.0),  # right
    "left": (-1.0, -1.0),
    "down": (1.0, -1.0),
    "up": (-1.0, 1.0),
    "right": (1.0, 1.0),
}

RELEASES = (Pass, Shoot, HandOff)  # commands that give the ball up: no steer goes with them


@dataclass(frozen=True)
class Control:
    """Who the keys are moving: `steering` the handler they run, or `held_over` when keys
    held through a change of hands wait to be let go."""
    steering: str | None = None
    held_over: bool = False


def steer_direction(held: set[str]) -> tuple[float, float]:
    """The court direction of the steering keys held; (0, 0) for none (or opposites)."""
    dx = sum(STEER_KEYS[k][0] for k in held if k in STEER_KEYS)
    dy = sum(STEER_KEYS[k][1] for k in held if k in STEER_KEYS)
    return dx, dy


def _handler(state: GameState, team: Team) -> str | None:
    """`team`'s man to steer, if any: its ball-handler with a live dribble, or its
    inbound's receiver."""
    ball = state.ball
    if (isinstance(ball, BallHeld) and not ball.picked_up
            and state.player(ball.holder).team is team):
        return ball.holder
    if isinstance(ball, BallOut) and state.player(ball.receiver).team is team:
        return ball.receiver
    return None


def steer_command(state: GameState, team: Team, held: set[str],
                  control: Control) -> tuple[Steer | None, Control]:
    """The Steer to send this frame and the control after it: a direction while keys are
    held, one stop when they are let go, else nothing (module docstring)."""
    dx, dy = steer_direction(held)
    return steer_toward(state, team, dx, dy, bool(held), control)


def steer_toward(state: GameState, team: Team, dx: float, dy: float, keys: bool,
                 control: Control) -> tuple[Steer | None, Control]:
    """`steer_command` for a direction (dx, dy) on the court and whether any steering
    control is held (`keys`), from keys or a stick."""
    holder = _handler(state, team)
    ball = state.ball
    if isinstance(ball, BallInFlight) and ball.receiver == control.steering:
        return None, control  # thrown to the man he steers: the keys carry on at the catch
    if (isinstance(ball, BallInFlight) and keys and control == Control()
            and state.player(ball.receiver).team is team):
        return None, Control(steering=ball.receiver)  # pressed fresh in the air: his on the catch
    if holder is None or (control.steering not in (None, holder)) or control.held_over:
        return None, Control(held_over=keys)  # nobody to steer, or keys held over a change
    if (dx, dy) == (0.0, 0.0):
        stop = Steer(holder, 0.0, 0.0) if control.steering == holder else None
        return stop, Control()
    return Steer(holder, dx, dy), Control(steering=holder)


def queue_steer(pending: list[Command], steer: Steer | None) -> list[Command]:
    """`pending` with `steer` replacing any Steer still waiting for the sim's next step.
    The screen runs faster than the sim: a tap's go and its stop can both land before
    the step, and the latest must win (keeping the first sent a tap to the sideline).
    A pending pass, shot or hand-off gives the ball up first, so no steer goes with it."""
    rest = [c for c in pending if not isinstance(c, Steer)]
    if any(isinstance(c, RELEASES) for c in rest):
        return rest
    if steer is None:
        return pending
    return rest + [steer]
