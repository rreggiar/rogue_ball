"""Heading math and who-looks-where policy."""

import math

from rogue_ball.fastcopy import replace
from rogue_ball.sim.state import (
    BallAtLine,
    BallFreeThrow,
    BallHeld,
    BallInFlight,
    BallOut,
    GameState,
    Player,
    ball_position,
)
from rogue_ball.sim.vision import glance_after, pistols_heading, plays_man


def wrap_angle(a: float) -> float:
    """Map an angle to [-pi, pi)."""
    return (a + math.pi) % (2 * math.pi) - math.pi


def turn_toward(heading: float, target: float, max_delta: float) -> float:
    """Rotate `heading` toward `target` the short way round, by at most `max_delta`."""
    diff = wrap_angle(target - heading)
    if abs(diff) <= max_delta:
        return wrap_angle(target)
    return wrap_angle(heading + math.copysign(max_delta, diff))


def target_heading(state: GameState, player: Player) -> float:
    """At free throws everyone faces the rim: the shooter holds the ball, so watching it
    would have him look at himself. Ball-handler looks at the basket; an inbounder at his receiver. A man defender on the ball, or chasing his man off a screen (sim/chase.py), faces
    his man; off the
    ball he keeps ball and remembered man both in view ("pistols") if he can, else watches
    the man if he remembers him nearer the rim than himself (a wing ahead of him on the
    break, a cutter already past), else the ball. A defender who has lost his man for `glance_after` ticks turns to find him.
    Everyone else watches the ball. A pass in the air is watched where it is headed: eyes
    read the flight, so a defender sees the man it is thrown to if he turns that way in
    time (user log momentum.jsonl 4892: a pass flew past home-5 to the man behind him he
    had lost, and he guarded the stale spot till the catch)."""
    if isinstance(state.ball, BallAtLine | BallFreeThrow):
        return player.position.angle_to(state.basket)
    ball = state.ball.end if isinstance(state.ball, BallInFlight) else ball_position(state)
    holder = state.ball.holder if isinstance(state.ball, BallHeld) else None
    if holder == player.id and player.posting:
        return state.basket.angle_to(player.position)  # back to the basket (sim/post.py)
    if holder == player.id:
        return player.position.angle_to(state.basket)
    if isinstance(state.ball, BallOut) and state.ball.inbounder == player.id:
        return player.position.angle_to(state.player(state.ball.receiver).position)
    if plays_man(state, player):
        man = state.player(player.assignment).position
        if holder == player.assignment or player.chase is not None:
            return player.position.angle_to(man)  # on the ball, or chasing him off a screen
        if player.unseen_ticks >= glance_after(player):
            return player.position.angle_to(man)  # the glance finds him where he is now
        remembered = player.man_seen or man
        pistols = pistols_heading(player.position, ball, remembered)
        if pistols is not None:
            return pistols
        if remembered.distance_to(state.basket) < player.position.distance_to(state.basket):
            return player.position.angle_to(remembered)  # he is the threat to the rim
    return player.position.angle_to(ball)


def update_facing(state: GameState, dt: float) -> GameState:
    players = []
    for p in state.players:
        target = target_heading(state, p)
        heading = turn_toward(p.heading, target, p.turn_rate * dt)
        players.append(replace(p, heading=heading, target_heading=target))
    return replace(state, players=tuple(players))
