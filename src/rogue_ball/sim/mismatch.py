"""Mismatches: what a man's body and speed buy him against the defender guarding him.

A mismatch is priced in seconds, the same currency as being late to a man, so a matchup
choice can weigh the two (sim/transition.py `matchup_cost`): HEIGHT_COST a inch the man has
on his defender, SPEED_COST a ft/s of top speed. Two defenders are *crossed* when trading
men would take at least CROSSED off their summed misfit (a guard on a big and the big on
a guard). Misfit is the mismatch plus the inches a defender has on his man (`misfit`): a
big on a guard is wasted out there, away from the screener and the rim he should be on,
even when the guard is no quicker. A crossed pair takes any chance to switch back: a
screen between their men (sim/defense.py `switch_on_screens`), their men's paths crossing,
or both men out of the action (sim/swaps.py).
"""

from rogue_ball.sim.state import Player

HEIGHT_COST = 1.0 / 6.0  # seconds per inch the man has on his defender (half a foot: 1 s)
SPEED_COST = 0.25  # seconds per ft/s of top speed the man has on his defender
CROSSED = 0.5  # seconds of mismatch a trade must save: three inches, or two ft/s


def mismatch(defender: Player, man: Player) -> float:
    """Seconds: the inches and top speed `man` has on `defender`."""
    return HEIGHT_COST * max(0.0, man.body.height_in - defender.body.height_in) \
        + SPEED_COST * max(0.0, man.max_speed - defender.max_speed)


def misfit(defender: Player, man: Player) -> float:
    """Seconds: the mismatch, plus the inches `defender` has on `man` at the same price."""
    return mismatch(defender, man) \
        + HEIGHT_COST * max(0.0, defender.body.height_in - man.body.height_in)


def crossed(a: Player, x: Player, b: Player, y: Player) -> bool:
    """`a` guarding `x` and `b` guarding `y` would each rather have the other's man."""
    return misfit(a, x) + misfit(b, y) - misfit(a, y) - misfit(b, x) >= CROSSED
