"""Nail help: the off-ball defender one pass away sits toward the nail, the middle of the
free-throw line, so a drive to the middle runs into him.

While the ball is out on the perimeter in the half court, the man defense puts one
defender at the nail: the off-ball defender whose man is nearer the middle of the floor
than the ball and stands nearest the nail, within NAIL_REACH (one pass away toward the
middle: the slot or top man when the ball is on the wing). With the ball in the middle
there is no such man, and no nail help: the wings' defenders sit in the gaps (their sag,
sim/defense.py). He leaves
his spot on his man for the nail by the team's help call (`SHARE`): stay home keeps him
home, normal help sends him halfway, load up most of the way; and by his own awareness
(`defense.help_sense`): an unaware one stays nearer his man, an aware one nearer the nail.

The bump. A roll that runs by him is his to slow first (the Low Man entry: the nail
defender bumps or lightly tags the roller early, to kill his momentum; the low man is the
final tagger, sim/load.py). Where the roller's line to the rim passes within BUMP_REACH of
him (as he reads the roller, `defense.read_point`, by his awareness), and he gets to
that point no later than the roller does, he steps into it (`bump_spot`): bodies meet
there as anywhere else (sim/movement.py). Once the roller is by him, or the line runs
out of his reach, the spot is the nail again, so he is off his man only for the step.

That is all the call does. When the handler beats his man, the help episode
(sim/help.py) sends the cheapest helper, and the nail man is cheap: so he is the one who
stops the middle drive, by his own speed and awareness. The price is his own man: the
kick-out to him meets a longer closeout (sim/readiness.py).

Defenders with another job are not nail men: the ball's, the screener's (his coverage),
a rolling man's, and the load's low man and splitter (sim/load.py).
"""

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.defense import help_sense, read_point
from rogue_ball.sim.state import BallHeld, GameState, Help, Player, Scheme

NAIL_OUT = 13.75  # feet from the rim's centre to the nail: the free-throw line's middle
NAIL_REACH = 18.0  # feet: a man this near the nail is one pass away from the middle
OUT_FROM = NAIL_OUT + 4.0  # feet from the rim: the ball is out on the perimeter
SHARE = {Help.STAY_HOME: 0.0, Help.NORMAL: 0.5, Help.LOAD: 0.75}  # of the way to the nail
BUMP_REACH = 6.0  # placeholder feet: a step and an arm off where he stands, he bumps a roll


def nail(state: GameState) -> Point:
    """The nail of the rim the offense attacks."""
    rim = state.basket
    out = 1.0 if rim.x < court.LENGTH / 2 else -1.0
    return Point(rim.x + out * NAIL_OUT, rim.y)


def _busy(state: GameState) -> set[str]:
    """Defenders with another job off the ball: the load's low man and splitter."""
    loading = state.loading
    return set() if loading is None else {loading.low, loading.splitter} - {None}


def nail_defender(state: GameState) -> Player | None:
    """The defender at the nail now, if the call and the floor put one there."""
    defending = state.offense.opponent
    if state.transition or state.calls[defending] is not Scheme.MAN \
            or SHARE[state.calls.help(defending)] == 0.0 or not isinstance(state.ball, BallHeld):
        return None
    holder = state.player(state.ball.holder)
    if holder.position.distance_to(state.basket) < OUT_FROM:
        return None
    spot, busy = nail(state), _busy(state)
    ball_off = abs(holder.position.y - spot.y)  # the ball's distance off the middle

    def free(d: Player) -> bool:
        if d.assignment is None or d.assignment == holder.id or d.id in busy:
            return False
        man = state.player(d.assignment)
        return (not man.rolling and man.screen_for is None
                and abs(man.position.y - spot.y) < ball_off
                and man.position.distance_to(state.basket) > NAIL_OUT
                and man.position.distance_to(spot) <= NAIL_REACH)

    candidates = [d for d in state.team(defending) if free(d)]
    if not candidates:
        return None
    return min(candidates, key=lambda d: (state.player(d.assignment).position.distance_to(spot),
                                          d.id))


def bump_spot(state: GameState, d: Player) -> Point | None:
    """Where `d` bumps a roller going by: the point of the roller's line to the rim (where
    `d` reads him) nearest `d`, if it is within BUMP_REACH of him, still ahead of the
    roller, and `d` gets there no later than the roller does. None otherwise."""
    rim = state.basket
    for roller in state.team(state.offense):
        if not roller.rolling or roller.id == state.ball.holder:
            continue
        seen = read_point(state, d, roller)
        dx, dy = rim.x - seen.x, rim.y - seen.y
        length2 = dx * dx + dy * dy
        if length2 == 0.0:
            continue
        t = ((d.position.x - seen.x) * dx + (d.position.y - seen.y) * dy) / length2
        if not 0.0 < t < 1.0:
            continue
        spot = Point(seen.x + t * dx, seen.y + t * dy)
        step = d.position.distance_to(spot)
        if step <= BUMP_REACH and step / d.max_speed <= seen.distance_to(spot) / roller.max_speed:
            return spot
    return None


def nail_help(state: GameState) -> GameState:
    """Move the nail man's target his help call's share of the way to the nail, or onto a
    roll going by him (`bump_spot`)."""
    d = nail_defender(state)
    if d is None:
        return state
    target = bump_spot(state, d)
    if target is None:
        spot = nail(state)
        share = min(SHARE[state.calls.help(d.team)] * help_sense(d), 1.0)
        target = Point(d.target.x + (spot.x - d.target.x) * share,
                       d.target.y + (spot.y - d.target.y) * share)
    return replace(state, players=tuple(replace(p, target=target) if p.id == d.id else p
                                        for p in state.players))
