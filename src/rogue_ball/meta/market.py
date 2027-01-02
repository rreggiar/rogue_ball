"""What a winner may take from the club it just beat. Pure.

Everything moves by exchange or by joining, so nobody is ever in two clubs or in none: an added
player leaves the beaten club one short (it is out, so it plays no more), a swap trades two
players, and a coach trades places with the one he replaces.
"""

from dataclasses import dataclass, replace
from enum import StrEnum

from rogue_ball.meta.model import Club


class Rule(StrEnum):
    ADD = "add"  # one of theirs joins yours
    SWAP = "swap"  # one of theirs for one of yours


RULES = (Rule.ADD, Rule.ADD, Rule.SWAP)  # by round; nothing after the final


@dataclass(frozen=True)
class Pickup:
    """What `club` took from `beaten`, by person id: a player, or the coach, or (neither) a pass."""

    club: str
    beaten: str
    player: str | None = None
    leaves: str | None = None  # whom it gave for him, in a swap
    coach: str | None = None


def offers(rule: Rule, club: Club, beaten: Club) -> tuple[Pickup, ...]:
    """Every choice `club` has, passing first."""
    passing = Pickup(club.id, beaten.id)
    leaving = [None] if rule is Rule.ADD else [p.id for p in club.players]
    return (passing, replace(passing, coach=beaten.coach.id),
            *(replace(passing, player=p.id, leaves=leaves)
              for p in beaten.players for leaves in leaving))


def settle(pickup: Pickup, club: Club, beaten: Club) -> tuple[Club, Club]:
    """Both clubs after `pickup`."""
    if pickup.coach is not None:
        return replace(club, coach=beaten.coach), replace(beaten, coach=club.coach)
    if pickup.player is None:
        return club, beaten
    joins = beaten.player(pickup.player)
    ours = [p for p in club.players if p.id != pickup.leaves]
    theirs = [p for p in beaten.players if p is not joins]
    if pickup.leaves is not None:
        theirs.append(club.player(pickup.leaves))
    return replace(club, players=(*ours, joins)), replace(beaten, players=tuple(theirs))
