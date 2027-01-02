# meta-game plan

Design: [20270101_game_design.md](20270101_game_design.md). North star: [overview.md](overview.md).
Branch `feature/meta-game`, from `main` 14cc332. Status: **M1 to M3 done** (2027-01-01; M3 on `feature/playable-run`); **M4a growth and M4b pickups and bench
done** on `feature/growth`; next M4c trust, M4d tuning.
Kept apart from `working_plan.md`, which the sim branches edit concurrently.

## 1. what exists, and what the meta-game stands on

| need | already there | missing |
|---|---|---|
| play a game | `session.Session`: actions in, events out | a caller that starts it with a given matchup and takes the result |
| game end | `sim/periods.py`: 4 x 2:00 quarters, overtime, `state.game.final` | the app does nothing at the final buzzer |
| players | `sample_profile(rng, slot)`, `sample_body(rng, slot)` | identity: a name, a position, a life longer than one game |
| usage | `box_score.BoxScore`, folded from events | usage off the box score (screens, defense); the event log has some of it |
| computer team | `autopilot.Computer`, same levers as the user | coach identity. `feature/coach-archetypes` has one, unmerged; it measured no change in strength |
| scouting | the pause screen shows all ten players' ratings; the computer reads true three ratings (`open_pickups`) | anything hidden, so scouting has nothing to reveal yet |
| bench | none: five players, no substitutions, fatigue or fouling out | - |
| coach, trust | none in the sim | - |
| venues | one arena | four more |

## 2. measurements that shape the design

Computer v computer, full games, sampled rosters, every home rating shifted (96 games a row, 16 workers):

| home shift, all ratings | home win rate (se) | margin (sd) |
|---|---|---|
| 0 | .48 (.05) | +0.0 (9.0) |
| +.05 | .70 (.05) | +2.5 (8.2) |
| +.10 | .70 (.05) | +4.4 (9.3) |
| +.15 (one rating SD) | .71 (.05) | +6.1 (9.5) |

The margins rise steadily and are the better guide; the win rates are too noisy to rank the shifts.
Sampled teams' mean ratings have sd .029, so the gap between two random teams has sd .041.

1. **Random teams are nearly equal.** A typical first-round gap is worth about 2 points against a
   game-to-game sd of 9. Drafting for fit will matter less than the design wants unless teams are
   sampled with more spread, or growth is large.
2. **A game is mostly luck at this length.** Five straight wins: 3% at even odds, 17% at .70.
   That is for the computer playing your side; how much you add by playing is unmeasured.
   Levers: bigger talent gaps, longer games, or a series. Playtest before choosing.
3. **The whole bracket can be simulated for real.** A game took 9-17 s on one core (slower under load).
   Round 1 has seven other games, 1-2 minutes of one core, while yours is being played.
   So no abstract "team strength" formula: every result comes from the sim, under the same rules.

## 3. structure

```
src/rogue_ball/meta/
  model.py       Person (name, position, profile, body), Coach, Club (five, coach, trust), frozen
  generate.py    draft candidates, computer clubs, names
  tournament.py  bracket, rounds, advancing
  growth.py      box score + result -> rating changes; trust
  market.py      picks from the beaten team; later the trade window
  scouting.py    what a club knows about its next opponent
  manager.py     Manager protocol: every decision between games; ComputerManager
  run.py         RunState and its transitions; save / load JSON
  bridge.py      the way into the sim: Matchup -> Session -> GameResult
  cli.py         rogue-ball-run: a whole run headless
  ui/            pygame screens between games
```

Rules, each enforced by a test:

- **Independence.** Only `bridge.py`, `generate.py` (the samplers) and `ui/court.py` (the app's window)
  import the rest of the game.
  Nothing in `sim/` changes or imports `meta`. Sim retunes change results, not this code.
- **Parity.** You and the computer make between-game decisions through the same `Manager` methods
  with the same legal options and the same scouting report.
- **Coach and trust reach the sim only as ratings.** At tip-off the bridge computes each player's
  effective `Profile`: his own, plus coach, plus trust. This follows "calls set incidence, profiles set
  success" and needs no sim change. First mapping, for you to correct:

  | source | ratings moved |
  |---|---|
  | trust / communication | awareness, composure |
  | coach: motor | motor |
  | coach: play execution | screening, moving, passing |
  | coach: scouting | none; widens the scouting report |

  As built: `bridge.COACH_RATINGS`, scaled by `COACH_K` 0.2 (placeholder). These hold all game. The
  bonuses you want **during certain plays or defenses** need the sim to apply them as calls change: a
  small hook there, to agree with the sim work before M4. Trust is not built yet.
- **Saved results, not replays.** A run is its seed, decisions and recorded results. The sim is
  changing, so re-simulating an old game would not reproduce it.

## 4. the run

Sixteen teams, four rounds, then the swarm. That matches your five venues exactly:

| game | venue |
|---|---|
| round of 16 | outdoor court |
| quarterfinal | high school |
| semifinal | college |
| final (the other side's champion) | NBA |
| the swarm's robots | cyber |

Draft -> [scout -> play -> growth -> pick from the beaten team -> results] x 4 -> robots. A loss ends the run.

- **Draft.** Choose a composition (2 guards, 2 wings, 1 big, ...), then sampled players for it. Positions
  sample from existing slots: guard 1-2, wing 3, big 4-5.
- **Computer clubs** are generated on demand: 0.16 ms for a team's ratings, so no
  pre-populated library is needed. A viability filter rejects bad fives.
- **Bench.** `Club.players` holds five or more; a manager names the starting five before each game.
  Without substitutions in the sim, a bench is choice between games, not during them.
- **The swarm team** uses the same levers and legal ratings. Its "complete scouting" is literal: it
  simulates candidate fives and opening calls against the finalist and takes the best.

## 5. steps (tracer bullet first)

Each is its own commit series with tests, and ends in something you can run.

| step | builds | done when |
|---|---|---|
| M1 (done) | model, generate, bridge | two generated clubs play a full game from the CLI; same seed, same result |
| M2 (done) | bracket, `ComputerManager`, run, save/load | **tracer:** `rogue-ball-run --seed 7` plays all 16 teams to a champion; a saved run resumes |
| M3 (done) | play your own game: app hook, plain text screens for draft, bracket and result | you can win or lose a run by playing it |
| M4a (done) | growth from the box score, and its screen | ratings move by how he did against expectation |
| M4b (done) | pickups from the beaten club, bench, lineup | you can add, hire, swap and choose who starts |
| M4c | trust | pickups cost something |
| M4d | tuning | measured over many brackets: winners improve, and the final is harder than round 1 |
| QL | quarter length study (user, 2027-01-01; aiming for about 3 minutes, 2 for now): how often the better club wins, against quarter length | the shortest quarter that meets a target win rate is known, with its error; outline below |
| M5 | scouting, computer adjustments from the report | hidden ratings are revealed by coach skill, for both sides |
| M6 | the swarm team | its optimizing beats an unoptimized version of itself, measured |
| M7 | story, sub-instance drift, venues, final UI look | - |
| later | trade window, coach archetypes, bench | - |

**QL, quarter length study.** To run later, before quarter length is settled; best after M4, which changes
the gaps between clubs.

- **Vary** `sim/periods.PERIOD_SECONDS` (now 120), e.g. 2, 3, 4, 6 and 12 minutes. Late-game windows already
  scale with it. It is a module constant, so each length needs its own processes or a small sim change.
- **Hold** the matchups: the same drafted clubs at every length, each pair played home and away.
  "Better" is the higher mean effective rating; also report win rate by size of gap, since one
  pooled figure depends on which clubs were drawn.
- **Sample:** a win rate near .6 has se .05 at 96 games and .025 at 400. Use margins as well: they
  are less noisy than wins.
- **Expect** (estimate, not measured): if possessions are independent, the margin's mean grows with length and
  its sd with the square root, so today's 58% becomes about 61% at 4 minutes, 64% at 6, 69% at 12.
- **Open:** the target win rate that makes a length viable (user).

**Contact with the sim branches:** M3 pulled the game loop in `app.py` out of `main()` into `app.play`. M5 needs the pause screen to mask unscouted
ratings, and the computer's reads to use the report instead of true ratings; that second part is a sim
change to hand to the sim work. M7 venues touch `render/arena.py` and `render/floor.py`. All else is new files.

## 6. decisions (user, 2027-01-01)

1. **Coach:** bonuses and scouting, mainly team communication and awareness during certain plays and
   defenses. He does not limit your calls.
2. **Between runs:** nothing carries over for now. Still to be decided.
3. **Who wins:** talent x strategy. Past some gap, more talent wins more often than not.
4. **Growth:** ratings can fall after a win, to be tuned. Every decrease comes with small increases in
   orthogonal skills: what he does when the first one fails (a missed shot is rebounded, a stopped
   drive is passed out of). Table below.
5. **Bench:** 2-3 players. Add or swap is undecided; leaning add in the first two rounds, swap later.
   Adding one in each of the first two rounds gives exactly seven: five and a bench of two.
   Built (2027-01-01, constants in `market.RULES`): add, add, then swap one for one after the semifinal; the
   beaten club's coach may be taken instead of a player.

Open: the fallback table (drafted below, for the user to correct); what carries over (2); add or swap (5).

**Fallbacks (M4, draft).** When the left rating falls, the right one rises a little. It runs one way: the
fallback of a fallback is its own row. Rows marked * are the user's or confirmed by the user (2027-01-01); the rest extend the rule.

| falls | because | rises |
|---|---|---|
| three, mid, moving * | the shot misses | rebounding |
| finishing * | the drive is stopped | passing |
| post | the move is walled off | passing |
| confidence | he turns the shot down | passing |
| composure | the pressure gets to him | passing |
| handle * | he can't beat his man | top speed |
| passing | the lane is shut | handle |
| toss | the long one isn't there | passing |
| screening | the screen doesn't hold, so he slips it | finishing |
| rebounding | they get the board | motor (getting back) |
| on_ball_d | he is beaten | contest (from behind) |
| contest | the shot goes up clean | rebounding |
| hands | he misses the steal | on_ball_d |
| discipline * | he gambles | top speed |
| awareness * | he reads it late | top speed |
| motor * | he can't outrun it | awareness |
| strength (sim branches) | he is outmuscled | awareness |

Top speed is `Physique.max_speed`, not a rating (user: "I meant movement speed", where the draft said
`moving`, the sim's shooting on the move).

Passing is the fallback of five ratings and rebounding of four, while three, mid, moving, post, toss, screening,
confidence, composure and discipline are nobody's. Unless box score growth raises those, clubs drift toward passing and
rebounding over a run: measure it in M4. A rating the sim gains later needs a row (test it).

## 7. progress

**M1-M2, 2027-01-01.** `uv run rogue-ball-run --seed 7` drafts 16 clubs and plays the bracket to a
champion, every game in the sim. `--rounds N` stops early, `--resume` goes on from the save, and a new
run refuses to write over an old one. Seed 7 stopped after two rounds and resumed gave the same save
file as played straight through. 12 new tests; full suite 1544 passed.

- Every club, yours included, is run by `ComputerManager`, which takes the best overall rating on offer.
- **Talent spread** (40 drafted fields): each player has a quality added to all his ratings
  (`QUALITY_SD` 0.10). Club means have sd .040, up from .029. The median first-round gap is .042.
- **Talent does not yet decide enough** (decision 3). At about 42 points of margin per rating point
  (fitted to section 2), the better club wins an estimated 58% of first-round games. Winning 75% takes a gap near
  .14. Growth and picks (M4) should open gaps over the rounds; widen the draft in M4 if they do not.
- The pool is centred .10 below the league (`QUALITY_MEAN`), because best-of-three drafting lifts clubs by
  that much and the sim is tuned for an average of .50.

**M3, 2027-01-01** (`feature/playable-run`). `uv run rogue-ball-run --play --seed 7`: draft by number key,
then tip-off, game and results each round until you lose or win.

- `app.main()` is split: it sets up, then `app.play(session, ...)` runs the loop. Trial merge with
  `play/latest` (2027-01-01): no conflicts, and the tournament tests pass on the merged code.
- The round's other games are simulated in the background while you play yours.
- Saved after the draft and after each round. Quitting a game forfeits it, whatever the score (user,
  2027-01-01); quitting between games loses nothing. A crash is not a forfeit: it goes back to the tip-off.
- **The draft suggests, without numbers** (user, 2027-01-01): a spider plot per candidate with four axes,
  skill, talent, physical and motor (`outline.GROUPS`), each his rank among prospects of his position. A
  number key looks, enter drafts, then his ratings are shown. The computer drafts from the same outline.
- **W at tip-off wins the game, for testing** (user, 2027-01-01): the computer plays it over until you win one,
  so growth and pickups follow from a real box score.
- Your slots are set small to big; you choose who starts once you have a bench. On the floor and in the play
  feed, players are still shown by number, not name.
- Not checked: a full game played by a person. The tests hand the window a real game with two seconds left.

**M4a and M4b, 2027-01-01** (`feature/growth`). After a win: results, how your players grew, a pickup from
the club you beat, and your five if you have a bench.

- **Growth** (`growth.py`). Six ratings show in the box score (`expect.py`): three, finishing, mid (by free
  throws), rebounding, passing, hands. Each moves by usage x surprise against what the sim's players with his
  ratings do, fitted to 304 games and checked on 288 others at 2- and 3-minute quarters. Counts are per tick,
  so nothing assumes the quarter length. Refit with `scripts/fit_growth.py` when the sim's odds change.
- Every rating of everyone who played also gains .005 a win. The bench does not grow.
- **Gap: twelve ratings can only rise.** The box score does not speak for handle (better handlers turn it over
  more, having the ball more), on_ball_d, or the rest, so their fallback rows never fire, and **top speed has never
  risen**. They need showings from the game's events: drives beaten and stopped, screens, contests.
- **Pickups** (`market.py`). People move and are never copied, so old results still find everyone. A club
  keeps its name when its coach leaves. The computer takes whatever lifts its best five most, which is almost
  always a player: a coach moves ratings too little (`COACH_K`), and scouting counts for nothing yet.
- **Measured, four whole tournaments of real games** (seeds 1-4): the field starts at .48-.51; champions
  went from .48-.58 to .59-.66, and the clubs they beat in the final ended at .60-.65. So the final is harder than
  round 1. Of a champion's gain of .08-.11, growth gave about .02 and pickups the rest. Both finalists gain
  alike, so this does not widen the gap between them. Four runs only; M4d needs many more.
