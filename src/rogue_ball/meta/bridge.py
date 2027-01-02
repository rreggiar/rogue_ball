"""The one way from the meta-game into the sim: a Matchup in, a GameResult out.

The coach reaches the sim only as ratings: each starter plays with his own ratings plus what
the coach adds (`effective_ratings`), set at tip-off. Nothing in the sim knows about clubs.
"""

import logging
import random
from dataclasses import asdict, fields, replace

from rogue_ball.box_score import BoxScore
from rogue_ball.meta.model import AVERAGE, Club, Coach, GameResult, Matchup, Person
from rogue_ball.session import Session
from rogue_ball.sim.autopilot import Computer
from rogue_ball.sim.periods import start_game
from rogue_ball.sim.profile import Profile
from rogue_ball.sim.setup import five_out_vs_man
from rogue_ball.sim.state import Body, GameState, Player, Team
from rogue_ball.sim.step import TICK_HZ

log = logging.getLogger(__name__)

COACH_K = 0.2  # placeholder: rating points a perfect coach (1.0) adds is half of this
COACH_RATINGS = {  # which of his players' ratings each coaching trait moves
    "communication": ("awareness", "composure"),
    "motor": ("motor",),
    "execution": ("screening", "moving", "passing"),
}
MAX_TICKS = 60 * 60 * TICK_HZ  # an hour of play: no real game gets near it (they run about 9 minutes)


def effective_ratings(person: Person, coach: Coach) -> dict[str, float]:
    """`person`'s ratings as he plays for `coach`. An average coach changes nothing."""
    out = dict(person.ratings)
    for trait, names in COACH_RATINGS.items():
        lift = COACH_K * (getattr(coach, trait) - AVERAGE)
        for name in names:
            out[name] = min(1.0, max(0.0, out.get(name, AVERAGE) + lift))
    return out


def _dressed(player: Player, person: Person, coach: Coach) -> Player:
    """The sim's player in `person`'s body, with his ratings. A rating the sim no longer has
    is left out; one he never had is average."""
    known = {f.name for f in fields(Profile)}
    ratings = {k: v for k, v in effective_ratings(person, coach).items() if k in known}
    body = person.physique
    return replace(player, profile=Profile(**ratings),
                   body=Body(body.height_in, body.weight_lb, body.wingspan_in),
                   max_speed=body.max_speed, acceleration=body.acceleration,
                   turn_rate=body.turn_rate)


def _seats(matchup: Matchup) -> dict[str, tuple[Club, Person]]:
    """Sim player id ("home-1") -> the club and person in that seat."""
    sides = ((Team.HOME, matchup.home, matchup.home_five),
             (Team.AWAY, matchup.away, matchup.away_five))
    return {f"{team}-{slot}": (club, club.player(person_id))
            for team, club, five in sides for slot, person_id in enumerate(five, start=1)}


def opening_state(matchup: Matchup) -> GameState:
    """The sim's state at tip-off, with the matchup's people on the floor."""
    seats = _seats(matchup)
    state = five_out_vs_man()
    players = tuple(_dressed(p, seats[p.id][1], seats[p.id][0].coach) for p in state.players)
    return start_game(replace(state, players=players), TICK_HZ)


def result_of(matchup: Matchup, state: GameState, box: BoxScore,
              forfeited_by: str | None = None) -> GameResult:
    """A finished game's result, its box score by person; or one a club forfeited."""
    if forfeited_by is None and (state.game is None or not state.game.final):
        raise ValueError("the game is not over")
    return GameResult(matchup.home.id, matchup.away.id, state.score.home, state.score.away,
                      state.tick, {person.id: asdict(box.line(seat))
                                   for seat, (_, person) in _seats(matchup).items()},
                      forfeited_by)


def session_for(matchup: Matchup, *, you_play_home: bool = False) -> Session:
    """The game at tip-off. The computer runs both sides, or only the away side."""
    sides = [Team.AWAY] if you_play_home else list(Team)
    return Session(opening_state(matchup), random.Random(matchup.seed),
                   [Computer(team) for team in sides], Team.HOME)


def names(matchup: Matchup) -> dict[str, str]:
    """Sim player id -> the name of the person in that seat, for the game log."""
    return {seat: person.name for seat, (_, person) in _seats(matchup).items()}


def simulate(matchup: Matchup) -> GameResult:
    """Play the whole game with the computer on both sides."""
    session = session_for(matchup)
    box = BoxScore()
    while not session.state.game.final:
        if session.state.tick >= MAX_TICKS:
            raise RuntimeError(f"game {matchup.seed} did not end in {MAX_TICKS} ticks")
        box = box.record_all(session.advance().events)
    result = result_of(matchup, session.state, box)
    log.info("%s %d, %s %d", result.home, result.home_points, result.away, result.away_points)
    return result
