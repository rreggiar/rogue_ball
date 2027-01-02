"""Run a tournament: headless, the computer running every club, or with --play your own."""

import argparse
import logging
from pathlib import Path

from rogue_ball.meta.run import (
    RunState,
    computer_managers,
    load,
    new_run,
    play_round,
    save,
    simulate_all,
)
from rogue_ball.meta.tournament import ROUNDS

log = logging.getLogger(__name__)


def label(state: RunState, club_id: str) -> str:
    """'Otis Vance's club (.61)': the coach's name and the players' mean overall rating."""
    club = state.club(club_id)
    talent = sum(p.overall for p in club.players) / len(club.players)
    return f"{club.coach.name}'s club ({talent:.2f})" + (" *you*" if club_id == state.yours else "")


def round_lines(state: RunState, index: int) -> list[str]:
    return [f"{ROUNDS[index]}:"] + [
        f"  {label(state, g.home)} {g.home_points}, {label(state, g.away)} {g.away_points}"
        for g in state.rounds[index]]


def run(argv: list[str] | None = None) -> RunState | None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--save", type=Path, help="default: runs/run-SEED.json")
    parser.add_argument("--resume", action="store_true", help="go on from the save")
    parser.add_argument("--rounds", type=int, default=len(ROUNDS), help="stop after this many")
    parser.add_argument("--workers", type=int, default=8, help="games played at once")
    parser.add_argument("--play", action="store_true",
                        help="draft your club and play its games in the window")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    path = args.save or Path(f"runs/run-{args.seed}.json")
    if path.exists() and not args.resume:
        parser.error(f"{path} exists: --resume it, or give another --save")
    state = load(path) if args.resume else None
    if args.play:
        from rogue_ball.meta.ui.tour import play_tournament  # pygame: only when you play
        return play_tournament(args.seed, state, path, args.workers)
    managers = computer_managers(state.seed if state else args.seed)
    state = state or new_run(args.seed, managers)
    save(state, path)
    for index in range(len(state.rounds)):
        print("\n".join(round_lines(state, index)))
    for _ in range(args.rounds):
        if state.champion is not None:
            break
        state = play_round(state, managers, lambda games: simulate_all(games, args.workers))
        save(state, path)
        print("\n".join(round_lines(state, len(state.rounds) - 1)), flush=True)
    if state.champion is not None:
        print(f"champion: {label(state, state.champion)}")
    log.info("run -> %s", path)
    return state


def main() -> None:
    run()
