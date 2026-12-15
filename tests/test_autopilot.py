import random

from rogue_ball.sim.autopilot import DefensiveCoach
from rogue_ball.sim.commands import SetDefense
from rogue_ball.sim.setup import five_out_vs_man, new_possession
from rogue_ball.sim.state import Team


def test_coach_calls_once_per_own_defensive_possession():
    coach = DefensiveCoach(Team.AWAY, zone_rate=1.0)
    rng = random.Random(0)
    state = five_out_vs_man(Team.HOME)  # away defends
    assert coach.call(state, rng) == [SetDefense(Team.AWAY, "2-3 zone")]
    assert coach.call(state, rng) == []  # same possession: no second call


def test_coach_is_quiet_on_offense_and_skips_unchanged_calls():
    rng = random.Random(0)
    assert DefensiveCoach(Team.HOME, zone_rate=1.0).call(five_out_vs_man(Team.HOME), rng) == []
    man_coach = DefensiveCoach(Team.AWAY, zone_rate=0.0)
    state = five_out_vs_man(Team.HOME)
    assert man_coach.call(state, rng) == []  # already in man
    later = new_possession(new_possession(state, Team.AWAY), Team.HOME)
    assert man_coach.call(later, rng) == []
    assert man_coach.last_possession == later.possession
