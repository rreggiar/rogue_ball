"""A run you play: draft, then tip-off, game, results and pickups each round until you lose or
win."""

import logging
import multiprocessing
from concurrent.futures import Executor, ProcessPoolExecutor, wait
from dataclasses import replace
from pathlib import Path

import pygame

from rogue_ball.meta.bridge import simulate
from rogue_ball.meta.model import GameResult, Matchup
from rogue_ball.meta.run import (
    RunState,
    computer_managers,
    new_run,
    play_round,
    save,
    stream,
    take_pickups,
)
from rogue_ball.meta.ui import court
from rogue_ball.meta.ui.human import HumanManager
from rogue_ball.meta.ui.prompt import Quit, ask, draw
from rogue_ball.meta.ui.screens import (
    WIN,
    growth_screen,
    results_screen,
    tip_off_screen,
    winning_screen,
)

log = logging.getLogger(__name__)

TRIES = 8  # games the test key plays at once, looking for one you win


def play_tournament(seed: int, state: RunState | None, path: Path, workers: int) -> RunState | None:
    """Go on from `state`, or draft a new run. Saves after the draft, after each round and
    after each pickup. Quitting between games loses nothing; quitting a game forfeits it. None if
    you quit before the draft was done."""
    seed = state.seed if state else seed
    managers = computer_managers(seed)
    yours = state.yours if state else next(iter(managers))
    managers[yours] = HumanManager(stream(seed, "manager", yours))
    court.open_window()
    try:
        if state is None:
            state = new_run(seed, managers)
            save(state, path)
        while state.alive and state.champion is None:
            if state.pickups_due:  # from the round just played, or the one a save stopped at
                state = take_pickups(state, managers)
                save(state, path)
            round_index = len(state.rounds)
            log_path = path.with_name(f"{path.stem}-round-{round_index + 1}.jsonl")
            state = play_round(state, managers,
                               lambda games, i=round_index, p=log_path: _play(games, yours, i, p, workers))
            save(state, path)
            ask(results_screen(state))
            if state.alive and len(state.changes) == len(state.rounds):
                ask(growth_screen(state))
    except Quit:
        log.info("left the run; --resume goes on from %s", path if state else "nothing yet")
    finally:
        pygame.quit()
    return state


def _play(games: tuple[Matchup, ...], yours: str, round_index: int, log_path: Path,
          workers: int) -> tuple[GameResult, ...]:
    """Your game in the window while the others are simulated behind it."""
    mine = next(g for g in games if g.home.id == yours)  # you are always home (run.matchups)
    others = [g for g in games if g is not mine]
    # spawn: a forked copy of a process with a window open is not safe
    with ProcessPoolExecutor(min(workers, max(1, len(others))) + TRIES,
                             mp_context=multiprocessing.get_context("spawn")) as pool:
        rest = {g.seed: pool.submit(simulate, g) for g in others}
        try:
            if ask(tip_off_screen(round_index, mine)) == WIN:
                result = _win(mine, pool)
            else:
                result = court.play_game(mine, log_path)
        except Quit:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        return tuple(result if g is mine else rest[g.seed].result() for g in games)


def _win(mine: Matchup, pool: Executor) -> GameResult:
    """For testing what follows a win: the computer plays your game over, TRIES at a time,
    until you win one. A real game, so growth has a real box score to read."""
    draw(pygame.display.get_surface(), winning_screen())
    pygame.display.flip()
    tries = 0
    while True:
        games = [pool.submit(simulate, replace(mine, seed=f"{mine.seed}-win-{tries + i}"))
                 for i in range(TRIES)]
        tries += TRIES
        while wait(games, timeout=0.1).not_done:
            pygame.event.pump()  # the window still answers the desktop
        for game in games:
            if game.result().winner == mine.home.id:
                log.info("won with the test key, from %d games", tries)
                return game.result()
