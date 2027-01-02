# meta-game plan

Design: [20270101_game_design.md](20270101_game_design.md). North star: [overview.md](overview.md).
Branch `feature/meta-game`, from `main` 14cc332. Status: **draft for review, no code yet** (2027-01-01).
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
  bridge.py      THE ONLY module that imports the sim: Matchup -> Session -> GameResult
  cli.py         rogue-ball-run: a whole run headless
  ui/            pygame screens between games
```

Rules, each enforced by a test:

- **Independence.** Only `bridge.py` (and `generate.py`, for the samplers) imports `rogue_ball.sim`.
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
- **Roster stays at five**, so a pick is a swap until the sim has substitutions.
- **The swarm team** uses the same levers and legal ratings. Its "complete scouting" is literal: it
  simulates candidate fives and opening calls against the finalist and takes the best.

## 5. steps (tracer bullet first)

Each is its own commit series with tests, and ends in something you can run.

| step | builds | done when |
|---|---|---|
| M1 | model, generate, bridge | two generated clubs play a full game from the CLI; same seed, same result |
| M2 | bracket, `ComputerManager`, run, save/load | **tracer:** `rogue-ball-run --seed 7` plays all 16 teams to a champion; a saved run resumes |
| M3 | play your own game: app hook, plain text screens for draft, bracket and result | you can win or lose a run by playing it |
| M4 | growth, swaps, trust | measured over many brackets: winners improve, and the final is harder than round 1 |
| M5 | scouting, computer adjustments from the report | hidden ratings are revealed by coach skill, for both sides |
| M6 | the swarm team | its optimizing beats an unoptimized version of itself, measured |
| M7 | story, sub-instance drift, venues, final UI look | - |
| later | trade window, coach archetypes, bench | - |

**Contact with the sim branches:** M3 needs the game loop in `app.py` pulled out of `main()` into a
function that takes a matchup and returns a result. M5 needs the pause screen to mask unscouted
ratings, and the computer's reads to use the report instead of true ratings; that second part is a sim
change to hand to the sim work. M7 venues touch `render/arena.py` and `render/floor.py`. All else is new files.

## 6. open decisions

1. **Your coach.** You make the calls in a game, so is your coach only bonuses and scouting, or does he
   limit what you can call (playbook, coverages)?
2. **Between runs.** `overview.md` says roguelite; the design doc describes full erasure. Does anything carry over?
3. **Luck.** Should the better team usually win (wider talent, longer games), or are upsets the point?
4. **Growth.** Design doc: ratings move with wins and track usage. Can a heavily used player who plays badly
   get worse after a win?
5. **Swaps.** How many players per win? Proposal: one player or the coach. Trust falls with each newcomer.
6. **Design doc text.** Lines 22-31 repeat the story paragraphs, with one sentence spliced into another. Clean up?
