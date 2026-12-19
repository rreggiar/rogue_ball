"""Low man: the defender two passes away, low on the weak side, sits with a foot in the
paint, so a drive or a roll to the rim meets him there.

While the ball is out on the perimeter in the half court, the man defense sends the
defender of each low man two passes away (his man below the free-throw line extended,
LOW_X, and TWO_PASSES or more from the ball: the weak corner, or both corners with the
ball at the top) to his low spot: the edge of the paint on his man's side (`low_spot`).
His plain sag (sim/defense.py) leaves him a step outside it; he goes his help call's
`SHARE` of the way from there: none under stay home, most of the way under normal help,
all of it under load up. By his own awareness (`defense.help_sense`): an unaware one
hugs his man, an aware one sits in the paint. By his pressure, as his sag is
(sim/defense.py): pressing keeps him tight to his man and thins the paint, packing sits
him in it. And by his man's shot from his spot (`leaving.shot_rating`, which prices every
help): off a poor shooter he sits in the paint, on a great one he stays home.

A drive at the rim (`transition.driving_at_rim`) keeps them there: while the handler
drives, every defender of a low man, the strong-side corner's included, holds or sinks to
his spot, wherever the ball is, instead of drifting back out to his man as the ball comes
inside. He goes back out on the kick, a closeout like any other.

That is all the call does. When the handler beats his man, the help episode
(sim/help.py) sends the cheapest helper, and the low man is often near enough to meet the
drive. The price is his man: the skip to him meets a long closeout (sim/readiness.py).

Defenders with another job are not low men: the ball's, the screener's (his coverage),
a rolling man's, the nail man (sim/nail.py), and the load's low man and splitter
(sim/load.py), who are already in the paint.
"""

from rogue_ball import court
from rogue_ball.court import Point
from rogue_ball.fastcopy import replace
from rogue_ball.sim.defense import NORMAL_PRESSURE, defender_pressure, help_sense
from rogue_ball.sim.leaving import shot_rating
from rogue_ball.sim.nail import OUT_FROM, _busy, nail_defender
from rogue_ball.sim.profile import AVERAGE
from rogue_ball.sim.state import BallHeld, GameState, Help, Player, Scheme
from rogue_ball.sim.transition import driving_at_rim

LOW_X = 14.0  # feet out from the baseline's rim line: below the free-throw line extended
TWO_PASSES = 28.0  # feet from the ball: his man is two passes away
LOW_OUT = 6.0  # feet out from the rim, along the baseline axis: the low spot
PAINT_IN = 7.0  # feet off the rim's line: a foot inside the paint (8 ft half-width)
SHARE = {Help.STAY_HOME: 0.0, Help.NORMAL: 0.8, Help.LOAD: 1.0}  # of the way to the spot


def low_spot(state: GameState, man: Player) -> Point:
    """The edge of the paint on `man`'s side, LOW_OUT up from the rim."""
    rim = state.basket
    out = 1.0 if rim.x < court.LENGTH / 2 else -1.0
    side = 1.0 if man.position.y >= rim.y else -1.0
    return Point(rim.x + out * LOW_OUT, rim.y + side * PAINT_IN)


def low_men(state: GameState) -> list[Player]:
    """The defenders in their low spots now, if the call and the floor put any there:
    with the ball out, those two passes away; on a drive, all whose man is low."""
    defending = state.offense.opponent
    if state.transition or state.calls[defending] is not Scheme.MAN \
            or SHARE[state.calls.help(defending)] == 0.0 or not isinstance(state.ball, BallHeld):
        return []
    holder = state.player(state.ball.holder)
    rim = state.basket
    drive = driving_at_rim(state)
    if not drive and holder.position.distance_to(rim) < OUT_FROM:
        return []
    nailed = nail_defender(state)
    busy = _busy(state) | ({nailed.id} if nailed is not None else set())

    def low(d: Player) -> bool:
        if d.assignment is None or d.assignment == holder.id or d.id in busy:
            return False
        man = state.player(d.assignment)
        return (not man.rolling and man.screen_for is None
                and abs(man.position.x - rim.x) <= LOW_X
                and (drive or man.position.distance_to(holder.position) >= TWO_PASSES)
                and man.position.distance_to(rim) > low_spot(state, man).distance_to(rim))

    return [d for d in state.team(defending) if low(d)]


def low_man_help(state: GameState) -> GameState:
    """Move each low man's target his share of the way to his low spot."""
    targets = {}
    for d in low_men(state):
        spot = low_spot(state, state.player(d.assignment))
        man = state.player(d.assignment)
        loose = (1.0 - defender_pressure(state, d)) / (1.0 - NORMAL_PRESSURE)
        off = (1.0 - shot_rating(state, man)) / (1.0 - AVERAGE)
        share = min(SHARE[state.calls.help(d.team)] * help_sense(d) * loose * off, 1.0)
        targets[d.id] = Point(d.target.x + (spot.x - d.target.x) * share,
                              d.target.y + (spot.y - d.target.y) * share)
    if not targets:
        return state
    return replace(state, players=tuple(replace(p, target=targets[p.id]) if p.id in targets
                                        else p for p in state.players))
