"""Fixed-timestep clock: turns variable frame time into a whole number of sim steps."""

from collections.abc import Iterable
from dataclasses import dataclass

from rogue_ball.sim.events import Event, TimeoutCalled

_EPS = 1e-9  # absorbs float drift so 60 frames of 1/60 s give exactly 1 s of steps


@dataclass
class FixedStepClock:
    step_seconds: float
    max_steps_per_frame: int = 5  # beyond this the backlog is dropped (e.g. after a stall)
    paused: bool = False
    _accumulated: float = 0.0

    def advance(self, elapsed: float) -> int:
        """Feed `elapsed` wall seconds; return how many sim steps to run now."""
        if self.paused:
            return 0
        self._accumulated += elapsed
        steps = int((self._accumulated + _EPS) // self.step_seconds)
        if steps > self.max_steps_per_frame:
            self._accumulated = 0.0
            return self.max_steps_per_frame
        self._accumulated = max(0.0, self._accumulated - steps * self.step_seconds)
        return steps

    @property
    def alpha(self) -> float:
        """Fraction of the way from the last sim step to the next, for render interpolation."""
        return min(self._accumulated / self.step_seconds, 1.0 - _EPS)

    def toggle_pause(self) -> None:
        self.paused = not self.paused


@dataclass
class MenuPause:
    """Holds `clock` still while a call menu is open; on close, puts it back as it was
    (a game paused before the menu stays paused)."""

    clock: FixedStepClock
    _was_paused: bool | None = None  # None: no menu open

    def menu(self, is_open: bool) -> None:
        """Tell it whether a menu is open now (call after every key)."""
        if is_open and self._was_paused is None:
            self._was_paused, self.clock.paused = self.clock.paused, True
        elif not is_open and self._was_paused is not None:
            self.clock.paused, self._was_paused = self._was_paused, None


def pause_on_timeout(clock: FixedStepClock, events: Iterable[Event]) -> bool:
    """A timeout, either team's, pauses the game, so the user can make his calls in it (the
    calls menu); he resumes it with the pause key. True if it did."""
    if any(isinstance(e, TimeoutCalled) for e in events):
        clock.paused = True
        return True
    return False
