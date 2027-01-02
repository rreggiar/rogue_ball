"""You, as a `Manager`: the computer's decisions, asked on screen."""

from collections.abc import Sequence
from dataclasses import replace

from rogue_ball.meta.manager import COMPOSITIONS, ComputerManager, small_to_big
from rogue_ball.meta.market import Pickup
from rogue_ball.meta.model import FIVE, Club, Coach, Person
from rogue_ball.meta.ui.prompt import ask
from rogue_ball.meta.ui.screens import (
    BACK,
    COACH,
    GO_ON,
    PASS,
    coach_screen,
    composition_screen,
    drafted_screen,
    leaving_screen,
    lineup_screen,
    pickup_screen,
    player_screen,
)


class HumanManager(ComputerManager):
    def composition(self) -> tuple[int, int, int]:
        return COMPOSITIONS[int(ask(composition_screen())) - 1]

    def draft_player(self, candidates: Sequence[Person], drafted: Sequence[Person]) -> Person:
        """A number looks at one, enter drafts him; only then are his ratings shown."""
        looking: int | None = None
        while (key := ask(player_screen(candidates, drafted, looking))) != GO_ON:
            looking = int(key) - 1
        ask(drafted_screen(candidates[looking]))
        return candidates[looking]

    def draft_coach(self, candidates: Sequence[Coach]) -> Coach:
        return candidates[int(ask(coach_screen(candidates))) - 1]

    def lineup(self, club: Club) -> tuple[str, ...]:
        """Asked only with a bench, from the computer's five. Slots go small to big."""
        best = super().lineup(club)
        if len(club.players) == FIVE:
            return best
        squad, starting = small_to_big(club.players), set(best)
        while (key := ask(lineup_screen(squad, starting))) != GO_ON:
            starting ^= {squad[int(key) - 1].id}
        return tuple(p.id for p in squad if p.id in starting)

    def pickup(self, club: Club, beaten: Club, offers: Sequence[Pickup]) -> Pickup:
        """A key looks, enter confirms; in a swap it then asks who leaves."""
        swap = any(o.leaves for o in offers)
        passing = Pickup(club.id, beaten.id)
        them = small_to_big(beaten.players)
        looking: Pickup | None = None
        while True:
            key = ask(pickup_screen(club, beaten, looking, swap))
            if key == COACH:
                looking = replace(passing, coach=beaten.coach.id)
            elif key == PASS:
                looking = passing
            elif key != GO_ON:
                looking = replace(passing, player=them[int(key) - 1].id)
            elif not (swap and looking.player):
                return looking
            elif (swapped := self._swap(club, beaten, looking)) is not None:
                return swapped

    def _swap(self, club: Club, beaten: Club, pick: Pickup) -> Pickup | None:
        """`pick` with who leaves for him, or None to go back."""
        yours = small_to_big(club.players)
        while (key := ask(leaving_screen(club, beaten, pick))) != GO_ON:
            if key == BACK:
                return None
            pick = replace(pick, leaves=yours[int(key) - 1].id)
        return pick
