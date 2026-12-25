"""What a defender gives up by leaving his man: the price of every help decision.

Leaving a man costs LEAVE_COST seconds per point of the rating he shoots with from his
spot (three beyond the arc, mid inside it, finishing at the rim), less as he stands deep
beyond the arc where his shot falls off (a trailer at half court is no threat yet), scaled by
the team's help call: stay home makes it dear (help comes only off a poor shooter), load up cheap.

It costs that in full only if the ball can get to him at once: by his `exposure`
(sim/exposure.py), one pass away dear, two passes away cheap.
Half-court help and rotation (sim/help.py) and the break's rim protector and ball stopper
(sim/transition.py) weigh it against the run, so the call sets how often a man is left.
"""

from rogue_ball.sim.exposure import exposure
from rogue_ball.sim.shooting import DEEP_PENALTY, DEEP_THREE_FROM, OPEN_THREE, ZONE_SKILL, zone_of
from rogue_ball.sim.state import GameState, Help, Player

LEAVE_COST = 1.0  # seconds per rating point of the man he leaves (average shooter: 0.5 s)
LEAVE_SCALE = {Help.STAY_HOME: 3.0, Help.NORMAL: 1.0, Help.LOAD: 0.25}


def shot_rating(state: GameState, man: Player) -> float:
    """The rating `man` shoots with from his spot (three, mid or finishing), falling off
    deep beyond the arc as his shot does: a trailer at half court rates near nothing."""
    zone, distance, three = zone_of(state, man.id)
    reach = 1.0
    if three:
        deep = DEEP_PENALTY * max(0.0, distance - DEEP_THREE_FROM)
        reach = max(0.0, 1.0 - deep / OPEN_THREE[zone])
    return getattr(man.profile, ZONE_SKILL[zone]) * reach


def leave_cost(state: GameState, defender: Player) -> float:
    """Seconds: what leaving his man open costs, by his `shot_rating` and `exposure`, scaled
    by the team's help call. Nothing without a man."""
    if defender.assignment is None:
        return 0.0
    man = state.player(defender.assignment)
    call = state.calls.help(defender.team)
    return LEAVE_SCALE[call] * LEAVE_COST * shot_rating(state, man) * exposure(state, man)
