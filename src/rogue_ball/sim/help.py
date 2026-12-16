"""Help defense: stopping a ball that has beaten its man, at the cost of leaving another.

The ball is loose when its handler is driving at the rim (`transition.driving_at_rim`: a
drive, a rush), has got past his man (`beaten`: nearer the rim than his assigned defender)
and nobody is in front of him (no `onball.ball_defender`) or in his path to the rim
(`lane_covered`: a drop big or a man sagging in the paint is help already there). With
nobody on the ball yet, early in a break, the transition stopper and protector are the
help (sim/transition.py), so this does not fire.

One off-ball defender then meets the driver: at `meet_spot`, the farthest point on the
driver's line to the rim that he reaches HELP_LEAD seconds before the driver does (so he
is set when the driver arrives; never deeper than HELP_FLOOR). A defender who cannot beat
the driver to any point of his path, such as one trailing the play, cannot help. Once
there he is the ball's defender like any other (sim/onball.py): he duels the driver
(contains, is beaten, strips) and contests the finish.

Who helps is the cheapest, in seconds: his time to his meet spot, plus LEAVE_COST times
the rating his man shoots with from where he stands (three beyond the arc, mid inside it,
finishing at the rim). So a team helps off its non-shooters, and the driver's best kick-out
is the helper's man. The helper keeps his assignment: when the drive stops or the ball
moves, he recovers to his man, and a closeout at full tilt is an unset contest
(sim/readiness.py). That is the cost of help. Nobody rotates to the helper's man yet.

A helper who is in front of the ball (the ball defender, though not the driver's own man)
stays the helper until the drive is over.
"""

from dataclasses import replace

from rogue_ball.court import Point
from rogue_ball.sim.onball import ball_defender
from rogue_ball.sim.shooting import ZONE_SKILL, zone_of
from rogue_ball.sim.state import BallHeld, GameState, Player
from rogue_ball.sim.transition import driving_at_rim

HELP_FLOOR = 4.0  # feet from the rim: no help spot is deeper than this
HELP_LEAD = 0.25  # seconds the helper must be there before the driver, to be set
LANE_HALF = 3.0  # feet either side of the driver's line to the rim that count as his path
LEAVE_COST = 1.0  # seconds per rating point of the man he leaves (average shooter: 0.5 s)
STEP = 1.0  # feet between the points of the driver's path tried as meet spots


def beaten(state: GameState, holder: Player) -> bool:
    """The handler has a man and is nearer the rim than he is: he has got past him."""
    to_rim = holder.position.distance_to(state.basket)
    men = [d for d in state.team(holder.team.opponent) if d.assignment == holder.id]
    return bool(men) and all(d.position.distance_to(state.basket) > to_rim for d in men)


def in_lane(p: Point, holder: Point, rim: Point) -> bool:
    """`p` stands on the driver's path: between him and the rim, within LANE_HALF of it."""
    dx, dy = rim.x - holder.x, rim.y - holder.y
    length2 = dx * dx + dy * dy
    if length2 == 0.0:
        return False
    t = ((p.x - holder.x) * dx + (p.y - holder.y) * dy) / length2
    if not 0.0 < t <= 1.0:
        return False
    return abs((p.x - holder.x) * dy - (p.y - holder.y) * dx) / length2 ** 0.5 <= LANE_HALF


def lane_covered(state: GameState, holder: Player) -> bool:
    """A defender (not frozen) already stands in the driver's path: a drop big, a man
    sagging in the paint. The driver runs into him; nobody needs to leave a man."""
    return any(in_lane(d.position, holder.position, state.basket)
               for d in state.team(holder.team.opponent) if d.held_until <= state.tick)


def meet_spot(defender: Player, holder: Player, rim: Point) -> Point | None:
    """The farthest point on the driver's line to the rim that `defender` reaches HELP_LEAD
    before the driver does, or None if he beats him to none of it."""
    out = holder.position.distance_to(rim)
    depth = out - STEP
    while depth >= HELP_FLOOR:
        spot = Point(rim.x + (holder.position.x - rim.x) * depth / out,
                     rim.y + (holder.position.y - rim.y) * depth / out)
        driver = (out - depth) / holder.max_speed
        if defender.position.distance_to(spot) / defender.max_speed + HELP_LEAD <= driver:
            return spot
        depth -= STEP
    return None


def leave_cost(state: GameState, man: Player) -> float:
    """Seconds: what leaving `man` open costs, by the rating he shoots with from his spot."""
    zone = zone_of(state, man.id)[0]
    return LEAVE_COST * getattr(man.profile, ZONE_SKILL[zone])


def help_cost(state: GameState, defender: Player, spot: Point) -> float:
    run = defender.position.distance_to(spot) / defender.max_speed
    if defender.assignment is None:
        return run
    return run + leave_cost(state, state.player(defender.assignment))


def helper(state: GameState) -> tuple[Player, Point] | None:
    """Who helps on the loose ball now, and where; None if the ball is not loose or nobody
    can get in front of it."""
    if not isinstance(state.ball, BallHeld):
        return None
    holder = state.player(state.ball.holder)
    if not driving_at_rim(state) or not beaten(state, holder):
        return None
    guard = ball_defender(state)
    if guard is not None:
        if guard.assignment == holder.id:
            return None
        return guard, meet_spot(guard, holder, state.basket) or guard.position
    if lane_covered(state, holder):
        return None
    options = [(d, spot) for d in state.team(holder.team.opponent)
               if d.assignment != holder.id and d.held_until <= state.tick
               and (spot := meet_spot(d, holder, state.basket)) is not None]
    return min(options, key=lambda o: help_cost(state, *o), default=None)


def help_the_ball(state: GameState) -> GameState:
    """Send the helper (if any) to his meet spot; runs after the scheme and transition
    targets and overrides them."""
    help = helper(state)
    if help is None:
        return state
    d, spot = help
    return replace(state, players=tuple(replace(p, target=spot) if p.id == d.id else p
                                        for p in state.players))
