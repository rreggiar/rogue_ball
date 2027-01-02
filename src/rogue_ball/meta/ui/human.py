"""You, as a `Manager`: the computer's decisions, asked on screen."""

from collections.abc import Sequence

from rogue_ball.meta.manager import COMPOSITIONS, ComputerManager
from rogue_ball.meta.model import Coach, Person
from rogue_ball.meta.ui.prompt import ask
from rogue_ball.meta.ui.screens import (
    GO_ON,
    coach_screen,
    composition_screen,
    drafted_screen,
    player_screen,
)


class HumanManager(ComputerManager):
    """The lineup is still the computer's: with five players it only sets the slots, small to
    big. Choosing it comes with the bench (M4)."""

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
