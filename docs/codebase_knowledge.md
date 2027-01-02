# codebase knowledge

Companion to [overview.md](overview.md) (the north star) and `working_plan.md` (not yet written).
Last updated: 2026-12-14.

## 1. current state

- Python 3.13 + pygame-ce, src layout (`src/rogue_ball/`), uv, pytest, ruff. The module map and progress log in [working_plan.md](working_plan.md) §2 and §6 are the current inventory; this section only records what is not obvious from them.
- **Tests run in parallel** (pytest-xdist; `-n auto` is in pyproject's addopts).
  - Inner loop: `uv run pytest -m "not slow"` (~2 s). Before a commit or merge, run everything (~27 s).
  - `slow` marks tests that play whole games.
  - Seed sweeps go through `cli.simulate_many(seeds, ticks, out_dir)`, one process per seed. Game-level tests and scratch measurements should use it, or a `ProcessPoolExecutor` over a top-level per-seed function, rather than looping seeds serially.
- `rogue_ball.sim` is headless and deterministic (seeded `random.Random`, frozen dataclasses); a test forbids pygame imports there. 20 Hz fixed step.
- Step order matters (see `sim/step.py`): commands → steal check → pass/shot resolution → loose-ball rebound (`resolve_rebound`) → dead-ball pickup / throw-in (`resolve_inbound`) → play step (`advance_play`) → vision memory → screens set → switches (a switching screener's defender shows past the screener on the ball's exit side before the set) → screens catch (hold) → swap-backs (`swap_back`; none while a help episode runs) → scheme targets (coverage targets inside man) → transition override (`get_back`, `press_break`) → the trap (`trap_the_ball`, sim/trap.py: a blitz of a ball screen or a called double; the trapper crowds, a tag goes behind; the trap duel is in onball.py) → help on a beaten drive and the rotation behind it (`help_the_ball`, which also returns events) → inbounder and receiver targets (`inbound_targets`) → lane-jumper override → shooting team's crashers and safeties (`send_to_glass`) → crashers to a loose ball (`crash_boards`) → movement (held players stand still; others detour around opponents' shoulders) → contact (`separate`: opponents pushed apart by weight) → facing. Anything that overrides a defender's target must run after `update_defense_targets` (see `lanes.chase_lane`); putting it inside `defense.py` creates an import cycle (setup → defense → lanes → setup).
- The court is continuous: possession changes in place (`possession.change_possession`), the new offense walks to its five-out spots, and the app never special-cases a reset. The new defense starts the break without men; `transition.get_back` deals them, and a matchup once made holds for the break (only a beaten ball defender or a drive at the rim hands the ball to another defender). Code that assumes the offense is in the half court should check `possession.in_frontcourt` / `settled`. A ball that is neither held nor in flight is `BallLoose` (a carom). `ball_position` treats every non-held ball as start→end over launch→arrival ticks.
- Perception as built: a cone of 150° for an average player, wider by awareness (`vision.half_angle`, VISION_K 0.3: 129° to 174° across the rating range; user, 2027-01-01); `vision.sees` and `pistols_heading` take the player; man defenders steer and face by `man_seen` (memory), refreshed only while in view; glance after 0.75 s. Lane reads use the same cone (must see the passer).
- Team calls that last until changed are small frozen dataclasses on `GameState` indexed by team: `glass` (`GlassCalls`), `inbound` (`InboundCalls`), `alignment` (`AlignmentCalls`) and `pace` (`PaceCalls`, push or pull; see `sim/breaks.py`). Each has a `Set…` command, an `…Set` event and a play-by-play line. An alignment is not a play: plays run out of it and never change it, and `possession.spot_for(state, p)` reads it on every reset.
- Ball states: `BallHeld`, `BallInFlight`, `BallShot`, `BallLoose`, and after a make `BallDead` (dropping through the net) and then `BallOut` (inbounder holding it, out of bounds; `since` is the tick the five-second count started). Code that asks "who has the ball" from `BallHeld` alone misses the inbounder. A `Pass` while the ball is `BallOut` goes to `inbound.throw_in` (step dispatches on the ball type). The sim never throws it in on its own: decisions are commands. The computer's throw comes from `autopilot.run_offense` (`inbound.autopilot_throw`), and the user's from the number keys. `lanes.lane_risk` is a what-if, "if `passer` had the ball", so it serves the holder and the inbounder alike.
- The computer's defensive coach (`autopilot.DefensiveCoach`) commits. It makes its full call once (`open`), then changes only for a reason: the other team changes pace (`rebreak`), the same kind of damage twice in the last MEMORY trips (`read_damage`), or a play burning a coverage within a possession (`read_play`). The scout files every defensive trip as `Defended(points, damage, shooter)`. `damage` is the first good look (≥ GOOD_LOOK), named mismatch / three / roller / downhill. `counter` walks the `answers` table for that kind and takes the first answer that changes a call to one whose record is no worse than the call in force. Its opening coverage draw is leaned by `coverage_lean` (the blitz, a 0.01 tendency, by `blitz_favour` to BLITZ_K); its opening call also picks up high a DANGEROUS_THREE shooter (`open_pickups`) and denies the off-ball man whose open three beats OWN_PAR by more than DENY_COST (`open_deny`). The `StyleCoach` calls its inbounder each own possession (`best_inbounder`: the best passer but the primary against a press, else the default). Since fix/computer-levers (2027-01-01) the computer issues every call the user can.
- Ice (`Coverage.ICE`, sim/defense.py). The handler's man (`ice_spot`) stands goal side of him, over to the screen side by both bodies' radii. On a side screen set from the middle (`baseline_drive`: handler wider than the lane, screener on his middle side) the big plays `ice_contain_spot`: below the screen in the screener's lane, as deep below the handler as the handler runs (`run_distance`, from his speed down the drive) while the big reacts and slides across to the baseline drive line (`time_to_run` capped at hips.SLIDE of his pace), never inside a stance cushion (STANCE_FLOOR) nor above the screen; past the rim's level he drops. Through the roll he holds it till a pass, a pickup, or the guard back in front on the drive (`guard_on_drive`), then takes the roll (`contain_roll`). At the top the big is `drop_spot` read ICE_FORCE away from the screen (hand-off and back-screen ice as before, but a roller off a hand-off on a side gets the containment spot: the roll does not remember its screen). `ice_contain_spot` imports hips.SLIDE inside the function: hips → shooting → … → defense is a cycle.
- The offensive coaches commit the same way. `StyleCoach` (alignment, pace) and `OffensiveCoach`'s glass call open with a draw, then change only when the call is `failing`: its trips since the last change sit FAILING_Z standard errors under a par (OWN_PAR per own trip; for glass nets `glass_par`, which is GLASS_PAR moved by how far this game's two offenses sit from the league, each shrunk toward OWN_PAR by PRIOR_POSSESSIONS; from `Scout.own` / `Scout.nets`). The change goes to the `replacement`: the best-leaned other option whose record is no worse. The par is absolute because a call that is the only one played is the team's whole record, so `Tally.lean` can't see it failing. Alignment and pace take turns. Plays are still a draw each trip.
- Handlers (`sim/handlers.py`): `GameState.handlers` holds each team's (primary, secondary) slots, set by `SetHandlers`. `primary` / `secondary` / `receiver_for` replace every hard-coded 1: `breaks.outlet_man(state, team)` and the inbound, five-second and shot-clock receivers. The user sets it from the calls menu, `/ o h` (`command_menu.py`); the computer's `StyleCoach` opens with `best_handlers` (autopilot). This is the coach layer of the layered AI: player-layer logic reads this call and doesn't override it. The player layer is `autopilot.holder_options` (each user command the holder may issue, priced in expected points, with the menu shaped by the handlers and outlet calls) and `choose` (softmax, sharpened by awareness). The numbers break (`attack`) and the picked-up/trapped branch still have their own rules. Between cadence ticks, `Computer.reader` (`Reader`) fires a moment (a catch, a beaten man, a teammate coming open) after the holder's reaction time plus `DECIDE_TIME`. `run_offense(moment=True)` then decides at once, with `surveying` holds; the cadence counts from `Reader.caught` (`since=`). `choose` picks a kind first (passes count as one option, at the best receiver), then the receiver. Tests that call `run_offense` directly get no moments. A pass is priced at the receiver's `catch_spot` (along his run, for the ball's flight), against `closed_out`: the defense after running at the catch for the flight plus the receiver's read. Off the ball, `off_ball` back-cuts a man whose defender lost sight of him (man only, after his reaction time, if the rim look beats his own, one at a time, and only into an empty paint: `_paint_taken`).
- The 2-3 zone (`defense.zone_2_3_targets`) reads the same levers as man: each spot's gap to the shooters is the man guard distance (`guard_distance`, `defender_pressure`), moved by the shot of the off-ball man in its area (`zone_give`, `zone_areas`, by `help_sense`). The shift toward the ball is ZONE_SHIFT x HELP_DEPTH, and each defender plays the ball where he reads it (`zone_read`). `zone_home` (one ball for all) is what help.py and closeout.py price with.
- `~/dev/tools/rer_init/` does not exist on this machine; layout follows uv's src default.
- Name: **rogue_ball**. Directory still `~/dev/rouge_ball` until renamed outside this session.

## 2. what the overview commits us to

| pillar | implication for code |
|---|---|
| strategy + statistical sim over physics | outcomes resolved by probability models, not ball physics. Positions/movement exist for *readability and spacing*, and feed probabilities (distance, contest, facing). |
| roster sampled from Basketball Reference | a data-ingest pipeline + a *generative* player model (synthetic players drawn from real distributions), not a database of real players. |
| coach + playbook | two modifier layers (stat bonuses) plus a library of *scripted plays* (Spain PnR, stagger, …) the sim can execute. |
| defense always has full menu | defensive scheme is a parameter (man/zone/box-and-1/double/hedge/drop/…); effectiveness modulated by coach + player profiles, not unlocked. |
| priorities | team-level sliders/toggles (crash O-boards vs. get back, etc.) feeding per-player decision weights. |
| real-time with pause | fixed-tick simulation; pause = stop ticking; player commands queued and applied at tick boundaries. |
| passing/play-calling > dribbling | player input is decision-level (call play, choose pass/shot/attack), not motor-level. |
| facing direction matters | each player has a heading + vision cone with a turn rate; back-cuts, help rotations, closeouts depend on it. |
| "technical UI first" | the first tracer bullet is render + input + tick loop on a court, before rules depth. |

Undecided in the overview: directional control vs. pure decision control (resolved §6: decisions only), and the roguelite meta-loop (runs, progression, failure) is not described at all.

## 3. domain knowledge: basketball statistical modelling

### 3.1 possession as the unit
- Games are ~95–105 possessions per team. A possession ends in: made FG, missed FG + defensive rebound, turnover, or free throws. Offensive rebounds extend it.
- Dean Oliver's **Four Factors** (eFG%, TOV%, ORB%, FT rate) explain most of team efficiency; they are a sensible validation target — a simulated season should reproduce realistic league distributions of all four.
- Points per possession (ORtg/100) is the headline calibration metric (~1.10–1.18 in the modern NBA).

### 3.2 shot quality is spatial
Expected value of a shot ≈ f(zone, shooter skill in that zone, contest distance, shot type: catch-and-shoot vs. off-dribble, shot clock). Standard zones: rim (0–3 ft), short (3–10), mid (10–16), long mid (16–3P), corner 3, above-break 3.
Court constants (NBA, feet): 94 × 50 full; 3P arc 23.75, corner 22; lane 16 wide; rim 4 ft in from baseline (centre 5.25 ft).

### 3.3 what Basketball Reference does and does not give us
Available per player-season (basic, per-100, advanced, shooting, play-by-play tables):
- volume/efficiency: FGA, 3PA, FTA, TS%, eFG%, USG%
- shot profile: %FGA and FG% by distance band, % assisted by zone, corner-3 share, dunks
- playmaking/defense: AST%, TOV%, STL%, BLK%, ORB%/DRB%, PF, fouls drawn
- physical: height, weight, position, age

**Not** on BBRef (lives in NBA.com tracking / Synergy): play-type frequencies and efficiency (PnR ball-handler/roll-man, spot-up, cut, iso), contest data, catch-and-shoot vs. pull-up splits, drives, defensive matchup data, speed/distance. Our sim needs some of these (PnR, cuts, closeouts) → they must be **derived or invented** from BBRef proxies (e.g. % assisted at rim → cutter/roller tendency; AST% + USG% → ball-handler). Flag as a modelling decision, not a data fact.

Access: Sports Reference rate-limits automated requests (historically ~20 req/min, violations → temporary ban) and its terms restrict scraping/redistribution. **Decided:** pull once, cache raw data locally (git-ignored), never ship it; ship only generated fictional players. Era/season selection deferred — not on the critical path for the basic game. Check current terms before building the scraper. Existing Python client: `basketball_reference_web_scraper` (verify maintenance status before adopting).

### 3.4 synthetic players ("sampling")
- Attributes are strongly correlated (height ↔ rim%, BLK%, 3PA rate; AST% ↔ USG%). Independent per-stat sampling produces nonsense players.
- Reasonable approaches, simplest first: (a) resample real player-seasons then jitter; (b) per-archetype multivariate normal on transformed stats; (c) Gaussian copula over empirical marginals. (b)/(c) give novel-but-plausible players and keep us clear of real names/likenesses.
- Small-sample stats (e.g. 3P% on 40 attempts) need shrinkage toward position/league priors before they are treated as skill.

### 3.5 rating layer
Raw stats are *outcomes* of skill × role × team context. The sim needs *skill* ratings (shooting by zone, finishing, passing vision, handle, on-ball D, help D, rebounding, speed, IQ/awareness → turn rate & read speed). We need an explicit, documented mapping stats → ratings, and the sim's output stats should round-trip back to roughly the input stats (core calibration test).

**As built (2026-12-15, `sim/profile.py`).** Each `Player` carries a frozen `Profile`.
- Skill ratings: `handle`, `on_ball_d`, `hands`, `passing`, `three`, `mid`, `finishing`, `rebounding`, `screening`.
- Mental ratings: `awareness`, `discipline`, `composure`, `motor`.
- Each rating is a league percentile in 0..1. Every player is at 0.5 until item 7 maps stats onto these ratings.
- Physical traits stay on `Player` in real units: body, `max_speed`, `acceleration`, `turn_rate`.
- `edge(a, b, k) = exp(k·(a−b))` gives the multiplier for one player against another; `tilt(r, k)` gives it against the league. At even ratings each mechanic returns exactly its base constant.
- **Rule (user):** calls set how often a contest happens (incidence); profiles set who wins it (odds); mismatches show up through odds, never through special-case rules.
- Where each rating is used (k is the multiplier's exponent; the exact use is in each module's docstring):

  | mechanic | module | inputs |
  |---|---|---|
  | pressure | defense | discipline |
  | on-ball duel | onball | handle, on_ball_d, hands, composure, discipline, motor, awareness, wingspan, burst |
  | lane read / steal | lanes | awareness (reaction, and the cone that must see the passer); discipline (the odds of a hand he jumps for, `jump_bar`); hands vs passing (CATCH 0.35, fit to NBA 7.38 stl/100); length in the geometry |
  | pass speed | passing | passing |
  | toss (long baseball pass) | passing | toss: the distance it is his usual pass from (`toss_from`) and its placement, continuous (2027-01-01) |
  | screen hold | screens | weight ratio, screening vs navigation (awareness, on_ball_d); ball screens talked through; the autopilot prices the same warning (`screens.warned`, `warned_at_handoff`) and the hold only where the screen catches him on his projected run (`screens.catches`: the sim's `walled`, round it by `over_spot` if he sees or knows of it; 2027-01-01) |
  | glance for his man; width of the sight cone | vision | awareness |
  | shot make | shooting | three / mid / finishing by zone; composure on contested shots |
  | rebound | rebounding | body weight, rebounding, motor |
  | sprint (push, get back) | breaks | motor |
  | readiness (contest, beaten odds) | readiness | awareness |
  | transition matchups (by cost) | transition | height, top speed (mismatch); lateness |
  | swap-back of crossed defenders | swaps | awareness |
  | help on a beaten drive (who, where) | help | top speed (who gets in front first); the left man's shooting rating |
  | help reaction (how soon a defender sees the drive) and rotation (who picks up the helper's man) | help | awareness (REACT_TIME 0.3 s ÷ tilt); top speed; the left man's shooting rating; the help call scales the cost of leaving |
  | trap duel (strip / split / pickup / contained) | onball | both defenders' duel odds (on-ball D, hands, size, readiness) vs the handler's |
  | who doubles, who tags behind a trap | trap | awareness (reaction); top speed; the left man's shooting rating |
  | post back-down (share of his run back kept; the computer prices who stops a post man by it, `back_down_give`) | post | braced mass (weight, strength), post vs on_ball_d; the duel on the block is the strip only |
  | computer's deny call (`open_deny`) | autopilot | the best off-ball three rating (open three vs OWN_PAR + DENY_COST) |
  | computer's inbounder call (`best_inbounder`) | autopilot | passing (against a full-court press only) |
  | computer's blitz lean (`coverage_lean`) | autopilot | the called handlers' drive beat vs the set man on them, or back-down (`stop_odds`), to BLITZ_K |

- Rosters: `setup.with_sampled_profiles(state, rng)` draws every rating independently from N(0.5, 0.15). The app does this by default; the CLI only with `--roster-seed`.

### 3.6 plays (X's and O's)
No open, machine-readable playbook dataset exists (searched 2026-12-14). Plays are coaching knowledge published as diagrams. Plan: **author our own play definitions as data** — roles (1–5), starting spots in court feet, ordered actions (screen, cut, pass, handoff, roll/pop) with triggers — using public diagrams as *reference only* (don't copy diagram art). Starter list: high PnR, Spain PnR, horns (+ horns stagger/flare), stagger/floppy, Chicago (pin-down → DHO), elevator, box/BLOB later.

Reference sources:
- FastModel play library (largest; coach-authored FastDraw diagrams): https://fastmodelsports.com/library/basketball
- The Basketball Action Dictionary — diagram of every ball-screen type: https://medium.com/thebasketballactiondictionary/a-diagram-of-every-type-of-ballscreen-pick-and-roll-ae26319a586e
- The Hoops Geek — horns variants, PnR defensive coverages: https://www.thehoopsgeek.com/basketball-plays/
- Coaching Toolbox — PnR plays, NBA sets: https://coachingtoolbox.net/plays/diagrams/basketball-plays-pick-and-roll-plays.html
- Coach's Clipboard — plays by family (horns, box, Euro, zone, BLOB/SLOB): https://www.coachesclipboard.net/BasketballPlays.html
- Hudl/Instat — 149 European pre-season set plays named by action sequence (useful naming taxonomy): https://www.hudl.com/blog/european-basketball-rehearsed-pre-season

As built (item 6): one TOML file per play in `src/rogue_ball/plays/`, read by `sim/plays.py` (`load_playbook()` returns a name → Play dict, in file order, which is also the F-key order). Format:

```toml
name = "high pick and roll"
[[steps]]
trigger = "start"                  # or {screen_set = 5} or {after = 0.9} (seconds since the previous step)
actions = [{do = "screen", role = 5, screen_for = 1, side = "right"}]   # side: left/right/behind
[[steps]]
trigger = {screen_set = 5}
actions = [{do = "use_screen", role = 1}]
```

Actions: `move`/`pop` (to = `[feet from rim, degrees]`, read with `spot_from_rim`, so a play runs at either end; +90 is the attacker's right at both ends; or to = `{ slot = n }`, that slot's spot in the current alignment). A play called out of a "<name> left" set runs mirrored (`RunningPlay.hand` = −1: screen sides swap, angles negate). The other actions: `screen`, `use_screen` (go 6 ft past the screener), `roll` (to the rim; his defender keeps tracking him). A play only moves players. Commands are never blocked during a play. A bad file raises `PlayError` naming the file and `steps[i].actions[j]`.

Playbook content is **not** on the tracer-bullet path; the first slice needs only one hard-coded action (a pass).

### 3.7 the low man (help-defense doctrine, researched 2027-01-01)

User, 2027-01-01: "Weak side corner defender becomes low man, look this up there should be
ample literature." Coaching sources agree on the concepts but give almost no distances;
the only hard numbers are the NBA rulebook's (16-ft lane, arm's length). [snippet] marks a
claim read from a search snippet (the site refused the fetch).

- Who: "the weak side defender lowest on the floor, closest to the basket", the first line
  of rim help (Cleaning the Glass, cleaningtheglass.com/how-do-nba-defensive-rotations-work).
  Usually the defender of the opposite corner or the weak-side dunker spot
  (medium.com/thebasketballactiondictionary/low-man-f3db4d20f4ea [snippet]).
- Where, ball below the free-throw line (wing or corner): one foot on or straddling the
  help-side line, the rim-to-rim line down the middle of the lane
  (coachesclipboard.net/BasicDefense.html); "at least one foot on the rim line" two passes
  away (breakthroughbasketball.com/defense/help-positioning [snippet]); pack line: below the
  line of the ball, on the help line, the two weak-side men an "I" on it
  (sites.google.com/ignatius.org/ignatiusbasketballdrillbook, pack-line-rotations).
- Where, ball above the free-throw line (the top): one foot in the lane, on his own side
  (coachesclipboard). No source treats both corners at once; each side's lowest sits there.
- Three seconds: no count while within arm's length of an offensive player (any one, not
  only his own) and guarding him; the count ends once he clears the lane
  (official.nba.com rule 10-VII / 12A; videorulebook.nba.com: the count is suspended on a
  drive). Low men work it in and out, about 2.9 s in (medium.com/the-basketball-dictionary/2-9
  [snippet]). So the spot is an in-out rhythm at the lane, not a fixed point.
- When he goes: early, "in position" before the driver; rotations are "reflexive and happen
  very quickly" (CTG; lowmanhelp.substack.com/p/the-blueprint-cracking-the-shell). He meets
  the drive on the strong-side block, "above, not below, the restricted area" (trap the box,
  medium low-man [snippet]); first job on a pick-and-roll is the roller
  (lowmanhelp.substack.com/p/the-blueprint-pick-and-roll-101). Nobody helps off the
  strong-side corner: help comes from the weak side (CTG).
- Behind him: sink and fill ("help the helper"): the nearest weak-side man sinks to the
  interior, the next fills toward the kick-out; on the skip to the corner it is an X-out,
  the top of the I taking the first pass (medium sink-and-fill [snippet]; lowmanhelp PnR 101).
  He stays in help until the ball is passed or the ball's man recovers, then closes out
  on an angle (pack line).
- Someone else: with the weak corner empty, the lowest weak-side defender (the dunker's
  or the big's) is the low man (medium low-man [snippet]); the side the ball moves away from
  supplies him, sometimes a strong-side man (lowmanhelp PnR 101).
- Sources differ on the dividing rule (free-throw line, or two passes away) and on rim line
  against one foot in the lane (Breakthrough: how aggressive the defense is).

In the sim (sim/lowman.py, 2027-01-01): the role is implied by the floor, not called. In
man, under normal and load help and in every coverage, the weak side's lowest defender
holds it (the weak corner's when filled, else the next lowest); the tagger holds it while
he tags a roll or a loose man (sim/load.py); with nobody free on a weak side, the weak-side
defender nearest the rim; with nobody on the weak side, the off-ball defender nearest it.
Under stay home only a defender off a man he reads as no shooter holds it or sinks
(`stays_home`, the `threat` read his sag takes); a shooter's defender stays home, face
guarding included (user, 2027-01-01; was none under stay home). A future
switch-everything scheme will have none. In the 2-3 the weak-side back-line
defender holds it. He takes it up after his reaction time (`recognized`, by awareness). His
spot is on the rim line with the ball below the free-throw line, one foot in the lane on
his side above it; with his three-second count up he holds the lane line level with the
rim and steps back in. His sag also reads his man's three (sim/defense.py `threat`). Help
leaves on the helper's read of the drive (sim/help.py `reads_beat`). On a loose drive
the low man rotates too (`rotate_low_man`, `Helping.low`): on his own read of it, at a
burst, to the drive's line HELP_FLOOR in front of the rim (the charge spot; at the driver
inside it), holding the job for the episode; geometry decides if he gets there first
(user, 2027-01-01: "rotate in the paint more aggressively"). The roller (sim/load.py,
user, 2027-01-01): the role holder tags him (`tagger`, by `Player.low_since`, since
load.py cannot import lowman), only when he reads the roll loose (no defender goal side
within COVER_REACH, a passing lane from the ball, both read by `read_point`) and worth
more than his own man (`worth`: the roll's open finish against the man's open shot x
`exposure` x `defender_pressure`, so a shooter lifting toward the ball pulls him back and
an undisciplined low man leaves early, conceding the roll through the existing passing).
The nail defender bumps a roll going by within BUMP_REACH (sim/nail.py `bump_spot`), then
goes back. The tag holds until the throw; on a skip to the low man's man the nail
defender joins the race (`scramble`): whoever reaches the catch first closes out. The computer's coach
answers rim damage by cross-matching its rim protector onto the worst shooter
(autopilot `_cross_match`, through SetMatchup).

## 4. architecture patterns relevant here

- **Sim core / presentation split.** Pure, headless, deterministic simulation (seeded RNG, no rendering imports) consumed by a thin renderer. This is what makes the sim testable with pytest and lets us run thousands of games for calibration. Non-negotiable regardless of stack.
- **Fixed timestep.** Sim ticks at a fixed rate (e.g. 10 Hz); renderer interpolates at display rate. Pause, slow-mo, fast-forward fall out for free.
- **Command queue.** UI produces commands (`CallPlay`, `Pass(to)`, `SetScheme`, …); sim consumes them at tick boundaries. Same path for AI and human → replayable.
- **Event log.** Every resolved decision (pass attempted, shot taken w/ probability + roll, turnover cause) emitted as a structured event. Serves debugging (per global "robust logging" rule), the play-by-play UI, box score, and calibration.
- **Agent decisions.** Per-player utility scoring over a small action set each tick (or each decision window), weighted by ratings, play role, coach, and team priorities. Plays = role assignments + target spots + triggers (state machine), not hand-animated sequences.
- **Perception.** Facing + vision cone + reaction delay determine what a defender "knows"; back-cut success is literally "cutter left the cone and defender's turn rate couldn't catch up".
- **Data model.** `@dataclass` for ratings, players, play definitions, game state (per python.md). Play/coach/scheme definitions as data files (TOML/YAML) → open/closed for new content.
- **Isometric rendering.** Sim in court coordinates (feet); single projection function to screen. Never store screen coords in sim state.

## 5. stack options (decision needed)

| option | pros | cons |
|---|---|---|
| Python sim + `pygame-ce` or `arcade` renderer | one language; uv/pytest per your conventions; numpy/pandas/scipy for the stat model | weaker distribution story, fewer UI widgets (menus, panels need building), perf ceiling irrelevant at 10 sprites |
| Python sim + web (TS, PixiJS/Phaser) frontend | best UI tooling, shareable in a browser | two languages, a serialization boundary from day one |
| Godot (GDScript/C#) | best 2D/iso tooling, UI nodes, export | stats pipeline would still be Python; sim tests outside pytest; diverges from your tool rules |

My lean: **Python everywhere for now** — data pipeline + sim core + `pygame-ce` renderer — because the hard, novel part is the statistical model, and your tooling/test conventions are Python. Keep the sim/render boundary clean so the frontend is replaceable later.

## 6. decisions (2026-12-14)

- **Stack:** Python everywhere — uv, pytest, headless sim core, `pygame-ce` renderer.
- **First tracer bullet:** isometric court + 10 sprites with facing, fixed-tick loop with pause/resume, one command (pass) flowing UI → sim → render.
- **Control model:** decisions only (call play; choose pass / shot / attack). Movement is AI/play-driven.
- **Meta-loop:** deferred until the core sim works.
- **Repo layout:** `uv init --package` src-layout (`src/rogue_ball/`, `tests/`).
- **Defense:** player makes defensive calls (scheme, coverage) for their team. Assumed: opponent AI uses the same command/scheme systems (symmetry; same code path).
- **v1 rules — minimal:** possession, pass, shot (make/miss), rebound, turnover, change of possession. Out of v1: fouls/FTs, shot clock, substitutions, fatigue, timeouts. (Interpretation of "minimal"; revisit in working_plan.)

## 7. open questions

1. Doc filename: global CLAUDE.md says `codebase_knowledge.md`, bootstrap skill says `codebase-knowledge.md`. Using underscore.
