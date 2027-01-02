"""Run a tournament: headless, the computer running every club, or with --play your own."""

import argparse
import logging
from pathlib import Path
from statistics import fmean

from rogue_ball.meta.run import (
    RunState,
    computer_managers,
    load,
    new_run,
    play_round,
    save,
    simulate_all,
    take_pickups,
)
from rogue_ball.meta.tournament import ROUNDS

log = logging.getLogger(__name__)


def label(state: RunState, club_id: str) -> str:
    """'Otis Vance's club'."""
    return f"{state.club(club_id).name}'s club" + (" *you*" if club_id == state.yours else "")


def talent(state: RunState, club_id: str) -> str:
    """Its players' mean overall rating, as it is now."""
    return f"({fmean(p.overall for p in state.club(club_id).players):.2f})"


def round_lines(state: RunState, index: int) -> list[str]:
    """A round's results, with each club's talent until pickups change who it has."""
    current = index == len(state.rounds) - 1 and len(state.pickups) <= index

    def side(club_id: str) -> str:
        return label(state, club_id) + (f" {talent(state, club_id)}" if current else "")
    return [f"{ROUNDS[index]}:"] + [
        f"  {side(g.home)} {g.home_points}, {side(g.away)} {g.away_points}"
        for g in state.rounds[index]]


def pickup_lines(state: RunState, index: int) -> list[str]:
    """Who took whom after round `index`. Empty if no one has picked yet."""
    names = {x.id: x.name for c in state.clubs for x in (c.coach, *c.players)}
    lines = []
    for p in state.pickups[index] if index < len(state.pickups) else ():
        took = (f"coach {names[p.coach]}" if p.coach else names[p.player] if p.player
                else "no one")
        lines.append(f"  {label(state, p.club)} takes {took}"
                     + (f" for {names[p.leaves]}" if p.leaves else ""))
    return lines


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
        print("\n".join(round_lines(state, index) + pickup_lines(state, index)))
    for _ in range(args.rounds):
        if state.champion is not None:
            break
        if state.pickups_due:
            state = take_pickups(state, managers)
            save(state, path)
            print("\n".join(pickup_lines(state, len(state.rounds) - 1)), flush=True)
        state = play_round(state, managers, lambda games: simulate_all(games, args.workers))
        save(state, path)
        print("\n".join(round_lines(state, len(state.rounds) - 1)), flush=True)
    if state.champion is not None:
        print(f"champion: {label(state, state.champion)} {talent(state, state.champion)}")
    log.info("run -> %s", path)
    return state


def main() -> None:
    run()
