"""How a win changes the players who won it (docs/meta_plan.md section 6).

Usage sets how far a rating can move and how he did against expectation sets which way
(`Showing`). What falls passes a little to its fallback: what he does when the first thing
fails. The win itself lifts everyone who played a little, in everything: for what the box
score cannot see (screening, awareness, discipline), it is the only way up.
"""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import replace

from rogue_ball.meta.model import Change, Person, Showing

# Placeholders, in rating points (0..1), to be tuned over many brackets (M4d).
STEP = 0.03  # the move for one standard deviation of surprise at full usage
MOST_SURPRISE = 2.0  # standard deviations: one wild game counts no further
WIN_LIFT = 0.005  # every rating of everyone who played, for the win
FALLBACK_SHARE = 1 / 3  # of a fall, what its fallback gains
SPEED_PER_RATING = 2.0  # ft/s of top speed for a full rating point of gain
MOST_SPEED = 0.25  # ft/s a player can gain in one run

SPEED = "max_speed"  # the one fallback that is his body's, not a rating

# When a rating falls: why (short: it goes in a narrow column), and what rises. One way: a fallback's own fall is its own row.
FALLBACKS = {
    "three": ("misses go to the glass", "rebounding"),
    "mid": ("misses go to the glass", "rebounding"),
    "moving": ("misses go to the glass", "rebounding"),
    "finishing": ("stopped, he passes out", "passing"),
    "post": ("walled off, he passes", "passing"),
    "confidence": ("turns it down, passes", "passing"),
    "composure": ("pressured, he passes", "passing"),
    "handle": ("can't shake him, so runs", SPEED),
    "passing": ("lanes shut, he keeps it", "handle"),
    "toss": ("nothing long, so short", "passing"),
    "screening": ("slips the screen", "finishing"),
    "rebounding": ("they board, he runs back", "motor"),
    "on_ball_d": ("beaten, contests behind", "contest"),
    "contest": ("shots go up, he boards", "rebounding"),
    "hands": ("no steal, stays in front", "on_ball_d"),
    "discipline": ("gambles, then chases", SPEED),
    "awareness": ("reads late, then chases", SPEED),
    "strength": ("outmuscled, so reads it", "awareness"),  # a rating the sim branches add
    "motor": ("can't outrun it, reads", "awareness"),
}


def changes(person: Person, showings: Iterable[Showing], speed_gained: float = 0.0,
            ) -> tuple[Change, ...]:
    """What a win does to `person`. `speed_gained` is the top speed this run already gave him."""
    moves = defaultdict(float, dict.fromkeys(person.ratings, WIN_LIFT))
    why = dict.fromkeys(person.ratings, "a win")
    for s in showings:
        surprise = max(-MOST_SURPRISE, min(MOST_SURPRISE, s.surprise))
        move = STEP * s.usage * surprise
        if abs(move) > WIN_LIFT:
            why[s.rating] = "better than expected" if move > 0 else "worse than expected"
        moves[s.rating] += move
    for rating, move in list(moves.items()):  # a copy: a fallback's gain sets off no other
        if move < 0:
            because, fallback = FALLBACKS[rating]
            gain = -move * FALLBACK_SHARE * (SPEED_PER_RATING if fallback == SPEED else 1)
            if gain > abs(moves[fallback]):
                why[fallback] = because
            moves[fallback] += gain
    return tuple(Change(person.id, trait, amount, why[trait])
                 for trait, move in moves.items()
                 if (amount := _allowed(person, trait, move, speed_gained)))


def _allowed(person: Person, trait: str, move: float, speed_gained: float) -> float:
    """As much of `move` as the trait has room for."""
    if trait == SPEED:
        return max(0.0, min(move, MOST_SPEED - speed_gained))
    now = person.ratings[trait]
    return min(1.0, max(0.0, now + move)) - now


def grown(person: Person, moved: Iterable[Change]) -> Person:
    """`person` after his `moved` changes."""
    ratings, body = dict(person.ratings), person.physique
    for c in moved:
        if c.trait == SPEED:
            body = replace(body, max_speed=body.max_speed + c.amount)
        else:
            ratings[c.trait] += c.amount
    return replace(person, ratings=ratings, physique=body)
