"""What a player can see: a cone around the heading, wider the more aware he is.

The cone (`half_angle`) is VISION_HALF_ANGLE either side of his heading for an average
player, tilted by awareness (VISION_K): a more aware player picks up cutters, the ball and
screens further off his shoulder, so sooner. Facing still decides where it points (user,
2027-01-01: "wider by awareness")."""

import math

from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.profile import tilt
from rogue_ball.sim.state import GameState, Player, Scheme

VISION_HALF_ANGLE = math.radians(75)  # an average player's: 150 deg of useful view
# awareness widens it: 64.6 to 87.1 deg across the rating range (68.6 to 82.2 at 0.2 / 0.8).
# Bound: under 90 deg even at 1.0 (K < 2 ln(90/75) = 0.36), so nobody sees behind his
# shoulder line and pistols (`pistols_heading`) still gives up on a ball and man split wide.
VISION_K = 0.3
GLANCE_AFTER_TICKS = 15  # 0.75 s at 20 Hz: an average defender who lost his man turns to find him
READ_LAG = 0.15  # placeholder: seconds an average on-ball defender's read of his man's run lags it
READ_K = 2.0  # on_ball_d's tilt on that lag: 0.27 s at 0.2, 0.083 s at 0.8
SAME_RUN = 0.01  # ft/s: a read this close to his man's run is the run
READ_DT = 1.0 / 20  # seconds a tick (sim/step.py TICK_HZ)
AWARENESS_K = 1.0  # glance: 0.6x to 1.6x GLANCE_AFTER_TICKS across the rating range


def glance_after(player: Player) -> int:
    """Ticks without seeing his man before this defender turns to find him: sooner the more
    aware he is (the back-cut window)."""
    return max(1, round(GLANCE_AFTER_TICKS / tilt(player.profile.awareness, AWARENESS_K)))


def half_angle(player: Player) -> float:
    """Radians either side of his heading this player sees: wider the more aware he is."""
    return VISION_HALF_ANGLE * tilt(player.profile.awareness, VISION_K)


def bearing_off(player: Player, point: Point) -> float:
    """Unsigned angle (radians) between the player's heading and the direction to `point`."""
    a = player.position.angle_to(point) - player.heading
    return abs((a + math.pi) % (2 * math.pi) - math.pi)


def sees(player: Player, point: Point) -> bool:
    if player.position.distance_to(point) < 1e-9:
        return True
    return bearing_off(player, point) <= half_angle(player)


def pistols_heading(player: Player, ball: Point, man: Point) -> float | None:
    """Heading that keeps both ball and man in this player's view, or None if they are too
    far apart for his cone."""
    a_ball, a_man = player.position.angle_to(ball), player.position.angle_to(man)
    spread = (a_man - a_ball + math.pi) % (2 * math.pi) - math.pi
    if abs(spread) > 2 * half_angle(player):
        return None
    return a_ball + spread / 2


def plays_man(state: GameState, player: Player) -> bool:
    return (player.assignment is not None and player.team is not state.offense
            and state.calls[player.team] is Scheme.MAN)


def read_run(p: Player, man: Player) -> Point:
    """p's read of his man's run (`Player.man_run`) a tick on: it closes on the man's
    velocity with a lag of READ_LAG, shorter the better his on-ball D (READ_K). A slow
    read keeps sliding the way the man was going after he cuts."""
    share = min(1.0, READ_DT * tilt(p.profile.on_ball_d, READ_K) / READ_LAG)
    run, v = p.man_run, man.velocity
    if math.hypot(v.x - run.x, v.y - run.y) < SAME_RUN:
        return v
    return Point(run.x + (v.x - run.x) * share, run.y + (v.y - run.y) * share)


def update_memory(state: GameState) -> GameState:
    """Man defenders refresh `man_seen` and their read of his run (`read_run`) only while
    their man is in view, or rolling to the rim (the roll is what a screener's defender
    watches). A trapper (sim/trap.py) reads the run of the ball he traps instead: his
    eyes are on it."""
    trap = state.trapping
    players = []
    for p in state.players:
        if plays_man(state, p):
            man = state.player(p.assignment)
            seen = p.man_seen is None or man.rolling or sees(p, man.position)
            if trap is not None and trap.trapper == p.id:
                p = replace(p, man_run=read_run(p, state.player(trap.holder)))
            elif seen:
                p = replace(p, man_run=read_run(p, man))
            if seen:
                p = replace(p, man_seen=man.position, unseen_ticks=0)
            else:
                p = replace(p, unseen_ticks=p.unseen_ticks + 1)
        elif p.man_seen is not None:
            p = replace(p, man_seen=None, unseen_ticks=0)
        players.append(p)
    return replace(state, players=tuple(players))
