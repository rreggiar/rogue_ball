"""Carrying: the computer brings its ball up with the user's lever, the Steer.

The sim never runs a ball-handler anywhere himself (sim/passing.py `caught_run`,
sim/possession.py `change_possession`): where he dribbles is his handler's call. The user
steers with the keys (rogue_ball/steering.py). The computer, a handler with nobody at the
keys, brings it up: while its team is in transition, or its handler is in the backcourt,
and he stands with a live dribble more than CARRY_FROM feet from his alignment spot, it
points him at the spot; once he would pull up within ARRIVE of it, it lets go (a stop) and his
on-ball play takes over. Any other decision for him (a drive, a pass, a pull back) ends
the carry. Inside a settled half court a computer handler stands where he caught it, as a
user's does, until his play moves him.

Steering pointed at the rim runs to the drive's stop and otherwise to the lines (sim/
driving.py `steer_target`), past the spot either way, so the stop is what lands him on it.
"""

from dataclasses import dataclass

from rogue_ball.sim.commands import Command, Steer
from rogue_ball.sim.possession import in_frontcourt, spot_for
from rogue_ball.sim.state import BallHeld, GameState, Player, Team

CARRY_FROM = 6.0  # feet from his spot: a standing handler farther than this is carried
ARRIVE = 2.0  # feet: this close to the spot he has brought it up
STANDING = 1.0  # feet: a handler whose target is this near him is going nowhere


@dataclass
class Carry:
    """One team's carry: the handler it is bringing up, if any."""

    team: Team
    carrying: str | None = None

    def command(self, state: GameState, decided: list[Command]) -> Steer | None:
        """This tick's steer for the carry, given what the team's on-ball play `decided`."""
        holder = _handler(state, self.team)
        if holder is None or decided or holder.id != self.carrying:
            self.carrying = None
        if holder is None or decided:
            return None
        spot = spot_for(state, holder)
        if self.carrying is not None:
            if holder.pull_up.distance_to(spot) <= ARRIVE:  # he pulls up on it
                self.carrying = None
                return Steer(holder.id, 0.0, 0.0)
            return _toward(holder, spot)
        if not _bringing_up(state, holder) or holder.position.distance_to(spot) <= CARRY_FROM:
            return None
        if holder.position.distance_to(holder.target) > STANDING:
            return None  # on a run of his own (a drive, a pull back): not ours to redirect
        self.carrying = holder.id
        return _toward(holder, spot)


def _handler(state: GameState, team: Team) -> Player | None:
    """`team`'s ball-handler with a live dribble, not committed to a shot or a hand-off."""
    ball = state.ball
    if not (state.offense is team and isinstance(ball, BallHeld)) or ball.picked_up \
            or ball.shot_at is not None or ball.handoff_to is not None:
        return None
    return state.player(ball.holder)


def _bringing_up(state: GameState, holder: Player) -> bool:
    return state.transition or not in_frontcourt(state, holder)


def _toward(holder: Player, spot) -> Steer:
    return Steer(holder.id, spot.x - holder.position.x, spot.y - holder.position.y)
