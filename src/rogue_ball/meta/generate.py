"""New players and coaches, drawn from the sim's own samplers."""

import random
from dataclasses import asdict

from rogue_ball.meta.model import AVERAGE, Coach, Person, Physique, Position
from rogue_ball.sim.profile import RATING_SD, sample_profile
from rogue_ball.sim.setup import sample_body

SLOTS = {Position.GUARD: (1, 2), Position.WING: (3,), Position.BIG: (4, 5)}  # lineup slots he is drawn from

# Placeholder: one player's quality, added to all his ratings. The sim's sampler alone makes
# random teams nearly equal (docs/meta_plan.md section 2); talent has to decide more games.
QUALITY_SD = 0.10
# Taking the best of three lifts a drafted club about .10 over the pool, so the pool sits that
# far under the league: the field then plays at the average the sim is tuned for.
QUALITY_MEAN = -0.10

FIRST = ("Abel Amari Andre Bo Cal Cedric Cole Dante Darius Dez Eli Emeka Felix Gio Hank Idris Isaac "
         "Jalen Jonas Kofi Lamar Leo Luca Malik Marcus Mateo Miles Nico Omar Otis Paolo Quincy Rafa "
         "Reggie Rome Sam Silas Tariq Theo Tomas Uriah Vic Wes Xavier Yusuf Zeke")
LAST = ("Abara Banks Bell Boone Cardenas Cole Cross Diallo Dorsey Easley Fontaine Frost Gaines Grady "
        "Hale Holloway Ibarra Jessup Katz Kovac Lane Lark Mbaye Mercer Moss Nash Novak Okoro Ortega "
        "Pace Pruitt Quarles Reyes Rhodes Sato Shaw Stokes Tate Toure Underhill Vance Vega Ward "
        "Whitlock Yates Zeller")


def _clip(x: float) -> float:
    return min(1.0, max(0.0, x))


def new_name(rng: random.Random) -> str:
    return f"{rng.choice(FIRST.split())} {rng.choice(LAST.split())}"


def new_player(rng: random.Random, person_id: str, position: Position) -> Person:
    slot = rng.choice(SLOTS[position])
    quality = rng.gauss(QUALITY_MEAN, QUALITY_SD)
    ratings = {k: _clip(v + quality) for k, v in asdict(sample_profile(rng, slot)).items()}
    kind = sample_body(rng, slot)
    physique = Physique(**asdict(kind.body), max_speed=kind.max_speed,
                        acceleration=kind.acceleration, turn_rate=kind.turn_rate)
    return Person(person_id, new_name(rng), position, ratings, physique)


def prospects(position: Position, count: int = 500) -> list[Person]:
    """The same `count` players every time: what a draft candidate is measured against."""
    rng = random.Random(f"prospects/{position}")
    return [new_player(rng, f"prospect-{i}", position) for i in range(count)]


def new_coach(rng: random.Random, coach_id: str) -> Coach:
    communication, motor, execution, scouting = (
        _clip(rng.gauss(AVERAGE, RATING_SD)) for _ in range(4))
    return Coach(coach_id, new_name(rng), communication, motor, execution, scouting)
