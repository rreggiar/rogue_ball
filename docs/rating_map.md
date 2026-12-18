# Rating map and representation audit (2026-12-17)

Base: main 4710954 (after the catch gather). Branches with the measuring tools:
`feature/act-bench` (`src/rogue_ball/bench.py`, `scripts/act_bench.py`) and
`feature/matched-pairs` (`src/rogue_ball/pairs.py`, `scripts/matched_pairs.py`).

## Thesis, restated

The sim makes basketball out of acts: contain, fight a screen, close out, contest, help,
pass, shoot, rebound. Each act is decided by the rating a scout would name for it, plus the
body, inside the shape a coach's call gives it. The act's outcome then has to cost what it
costs on a real floor: a blow-by is expensive, a held drive is cheap.

A realistic spread of game outcomes is not evidence for this. A 12-minute game is about 31
trips a side and swings sd ~14 xP/100 on the sim's own randomness alone (within one
roster, sd 9-13), as in the NBA, where team quality explains only ~5% of one game's
defense. We validate in three layers, in this order:

1. **Act**: does the rating move the act? Act bench: one rating on one player at
   0.2 / 0.5 / 0.8, everyone else average, 2000 reps.
2. **Consequence**: is the act's outcome priced like basketball? Trip value by outcome.
3. **Game**: how much reaches points allowed? Matched pairs, ±0.15 on one rating for five
   players, 300-400 pairs for se 0.5/100.

## What we found

### Layer 1: the acts (act bench)

| Act | Strong | Weak | None |
|---|---|---|---|
| Containment (beaten per drive) | on_ball_d (.84 / .62 / .37), handle, discipline | speed, acceleration, motor (**inverted**) | wingspan, awareness |
| Pickup | on_ball_d (.11 / .31 / .57), handle | | |
| Screen hold | awareness (28 / 21 / 15 ticks), screening | weight | on_ball_d, speed, acceleration |
| Closeout from 12 ft | nothing: every closer arrives ~3.2 ft off; p(make) .25-.27 | discipline, acceleration | on_ball_d, motor |
| Closeout from 20 ft | acceleration, awareness (via readiness); p(make) moves ~2 pts | speed, wingspan | on_ball_d, motor |
| Drive the closeout | on_ball_d, discipline | speed, acceleration, motor (**inverted**) | awareness, wingspan |

The code survey agrees. In code, on_ball_d enters three things: beaten odds, pickup odds
and contain pace. Awareness enters about 13. No defender skill enters the shot contest
(reach, position and readiness only). Inside 2 ft the dunk pulls every body type 60-100%
of the way to 0.99, whatever its finishing. Passing only sets ball speed (±4.6%/sd).

### Layer 2: consequences (56 computer games, 3501 trips)

| Trip | Share | xP | pts |
|---|---|---|---|
| all | 1.00 | 1.110 | 1.108 |
| no drive | .17 | 0.995 | 1.082 |
| drive held (no beat, no pickup) | .23 | 1.118 | 1.104 |
| defender beaten at least once | .58 | 1.148 | 1.127 |
| pickup, never beaten | .06 | 1.079 | 1.005 |

Duels are common, but **a beat is worth about +0.03 xP over a held drive** and about
+0.07 over a pickup. A strong act times a near-zero consequence gives a small game effect.

#### Does the defense behind the beat explain it? No.

960 computer games, 54,352 half-court drives. Each team's five got a random
{-0.15, 0, +0.15} shift on every defensive rating per game. y = xP of the rest of the trip
from the drive on; se clustered by game.

- A beat is worth **+0.018 ± .005** over a held drive in every context: drop +.018,
  hedge +.012, switch +.022, zone +.008; stay home +.003, load up +.014; weakest helpers'
  tercile +.024, strongest +.010. With all controls and interactions, beaten +.018 ± .005
  and no interaction differs from 0 by more than 1.4 se.
- **Unhelped beats are worth no more** (xP 1.116, against 1.107 helped; help came on 32%).
  So the help is not absorbing the beat.
- A pickup does cost: −.089 ± .007.
- What follows a beat (next shot within 3 s): held 37% / beaten 35%; at the rim 28% /
  32%; p .49 / .54. **The beaten driver does not get downhill to a better shot**. The
  absorber is the beat itself (freeze length, recovery, the driver's decision lag), not
  the defense behind it.

#### What follows a beat (trace: 240 games, 6,934 half-court beats, every 0.1 s for 2.5 s)

| t (s) | 0 | 0.5 | 1.0 | 1.5 | 2.0 |
|---|---|---|---|---|---|
| driver still has the ball | 1.00 | .78 | .50 | .31 | .25 |
| driver ft from the rim (median) | 22.3 | 19.3 | 16.1 | 14.6 | 11.2 |
| driver ft/s (median) | 7.2 | 11.1 | 8.8 | 6.3 | 4.8 |
| driver contained again | .21 | .23 | .33 | .42 | .47 |
| beaten defender: separation ft | 2.8 | 3.7 | 5.1 | 4.5 | 3.8 |
| beaten defender goal side | .87 | .19 | .23 | .30 | .42 |
| defenders in the lane ahead | 2.1 | 1.4 | 1.3 | 1.5 | 1.6 |
| low man ft off the rim | 6.4 | 6.4 | 6.4 | 6.3 | 5.7 |
| a helper has left his man | .01 | .07 | .30 | .32 | .20 |

- The driver's first decision: pass 67%, shoot 20%, keep driving 13%, at a median 0.85 s,
  about 17 ft out. Shots within 2.5 s: 37% of beats, 29% at the rim, mean p .52.
- **Beats are shallow and far out**: 22 ft from the rim. The driver tops out near
  11 ft/s and is past his man by about 5 ft at best.
- **A beat does not free the driver**: 21% are still under contain pace at the beat, and
  a third are contained again within 1 s.
- **The bot gives the beat back**: it passes before the help commits. The low man
  stays home at 6.4 ft, and a helper has left his man on only about 30% of beats. So the
  kick-out is not open, and the drive is never finished.
- A frozen defender gives no ground on contact (contact.py `_shares`), so he is a wall
  at the beat. But by 0.5 s only 19% are still goal side, so he is not the main absorber.

#### Fixing the absorbers (fix/beat-frees-driver, fix/keep-driving-when-loose)

1. **A beat frees the driver** (sim/onball.py, sim/contact.py, sim/help.py).
   - A beat clears the driver's contain. Under a show (hedge, blitz) he is still held,
     as before.
   - The driver and the frozen man he beat do not collide. This is not "the defender gives
     ground": that made the driver shove him ahead, still goal side, and help never came.
   - Removing the wall exposed that help went only if the helper could arrive 0.25 s early
     (set). A helper who can reach the path no later than the driver is now sent, and
     arrives unset. The slow-big test went 8 → 5 of 20 drives open with help, against 16
     with help kept home.
   - Trace, 240 games: contained at the beat 21% → 1%; driver at 0.5 s 11.1 → 12.6 ft/s;
     help engaged at 1 s 30% → 38%.
2. **The bot keeps a loose drive going** (sim/autopilot.py `loose_drive_value`).
   - Logged first: 14,194 decisions within 2.5 s of a beat. The first comes at 0.4 s,
     about 16 ft out.
   - Holding (keep driving) was priced at REST_PAR 1.060 whatever the beat. A pass to the
     other handler was priced at the same rest. The tie went to the softmax: hold 41%, pass
     34%, drive 13%, shoot 11%.
   - The near-random choice is a natural experiment. Kept going vs passed realized the
     same, except where the drive's estimated end look (`closed_in`) was in its top 40%:
     there keeping going was +0.05 to +0.09.
   - The estimate is overconfident: estimates 0.4–1.7 realized 1.04–1.21, a slope of 0.13.
     So keeping a loose drive going is priced at 0.984 + 0.133 × estimate, floored at rest.
   - A/B on the same 240 seeds: realized after a beat 1.109 → 1.133 (all), 1.132 → 1.185
     (loose); kept going 45% → 62% when loose.
   - Not clock-discounted: late in the clock (4–8 s) holding is overpriced, 0.95 against
     0.82 realized (n 257).
3. **Computer v computer, 128 games, both fixes:**
   - xP/trip 1.105 → 1.118 (se 0.006); pts/trip 1.089 → 1.115 (se 0.014).
   - Half-court xP 1.057 → 1.079; off-drive shots 1.145 → 1.205 xP.
   - Refit: OWN_PAR 1.11 → 1.12 (measured 1.118), GOOD_LOOK 1.23 → 1.24. REST_PAR, GLASS_PAR
     (0.088), TRIP_SD (0.509) and GLASS_SD (0.709) are unchanged within noise.
4. **Re-measured (same seeds, before → after):**
   - Beat value, 960 games, ~53k half-court drives: beaten minus held +0.017 → +0.045
     (regression, se clustered by game: +0.018 ± .005 → +0.048 ± .006).
     - Unhelped beats: +0.023 → +0.069.
     - Helped beats: −0.011 → −0.013. Help still covers, and it came on 19% → 26% of
       drives.
     - By start distance: 8 ft +0.016 → +0.076; 16 ft +0.042 → +0.055; 24 ft +0.014 → +0.038.
   - on_ball_d in games, 600 matched pairs per arm, xP allowed per 100 for a whole team:
     - +0.15: −1.10 ± .58 → −0.74 ± .57.
     - −0.15: +1.52 ± .56 → +1.74 ± .56.
     - No change within noise.
   - Why it hasn't moved: on the act bench, ±0.15 on_ball_d moves the beat odds by about
     0.12 a duel. At ~0.05 a beat and ~0.09 a pickup over held, with 1.4 drives a trip, that
     is about 1–2 per 100. That is the size measured. on_ball_d can only matter as much as
     a beat and a pickup are worth. A beat now pays where nobody helps; where help comes,
     the help pays.

### Layer 3: the game (matched pairs and pooled regression, 4800 games)

Effect per +0.1 of team-mean rating on xP allowed per 100 (pooled, possession-level, se
clustered by team-game):

| on_ball_d | awareness | hands | motor | discipline |
|---|---|---|---|---|
| −1.16 ± .17 | −1.69 ± .17 | −1.89 ± .17 | −0.41 ± .17 | −0.21 ± .17 |

- At the sampled team-mean spread (sd 0.067), all five together move a defense by about
  ±1.9/100. The NBA spread is ~±2.5. **The total is near right; the distribution is not.**
  hands, mostly through lane steals, outweighs on_ball_d.
- motor, wingspan and awareness also change the team's own offense (a placebo check on
  points the *other* team allowed), so they are not clean defensive levers.
- Physical traits: the paired run gives max_speed −0.55 ± .63 per ft/s, against about −6
  from regression on sampled rosters. Speed and wingspan travel with size in the sampler,
  so the earlier claim that "bodies matter twice as much as skill" was mostly confounding.
- Paired games diverge within 1-30 s: one random stream feeds everything. So pairing only
  removes roster noise (about 2× precision).

### Rim contest (feature/rim-contest, 2026-12-17)

User: contested rim shots too easy; help and competent low men should contest and block.
NBA 2022-23, shots 0-4 ft from the play-by-play: FG .654, blocked 9.7%; layups .609 /
11.3%; dunks 18% of attempts, .899 / 4.4%.

| 0-4 ft, 256 games | Before | After |
|---|---|---|
| FG | .639 | .635 |
| Blocked | 4.6% | 8.3% |
| Dunk share / FG | 87% / .636 | 22% / .846 |
| Set defender in front within 3 ft: FG / blocked | .499 / 8.5% | .452 / 15.0% |
| Nearest defender contest < .4 → .6+ (blocked) | none (no rating) | 10.2% → 15.1% |

- **The dunk erased finishing.** Any player who cleared the rim was a .99 shooter before
  the contest, so 87% of rim shots were "dunks". Now the dunk needs an open rim: the
  nearest contest takes it away and the shot is a finish (finishing rating).
- **A contest rating** (verticality, hand up in time; bigs lean high): it scales how much a
  defender's contest costs the shot (CONTEST_K 0.8) and times his blocks (BLOCK_K 1.0,
  replacing awareness, which unburdens awareness).
- **Blocks** x3 (BASE_BLOCK 0.6) with a per-man ceiling MAX_BLOCK 0.5 (the old lift
  exponential let a big block a guard with certainty). A two's full contest eases to 0.62
  (threes keep 0.55, the user's spec), since blocks now carry part of a rim contest.
- **Posterize** (user): a contested big may still dunk through the man: ~2% for an average
  big on a big, ~14% for an elite finisher with 8 in of jump reach over a guard (cap 0.3).
- Game effect, 600 matched pairs, xP allowed per 100: contest +0.15 −1.73 ± .53, −0.15
  +2.31 ± .56 (on_ball_d +0.15 in the same games: −1.08 ± .57). It is now the largest
  single defensive lever measured by pairs.
- Pars refit: REST_PAR 1.07, OWN_PAR 1.11, GOOD_LOOK 1.23, GLASS_PAR 0.10 (blocks make
  more loose balls). Threes .36 (NBA .360).
- Still short: rim FG .635 v .654; dunks blocked 3% v 4%; 5-9 ft blocked 5% v 12% (NBA
  describes many blocked layups at 5-9 ft).

### Offensive three seconds (feature/three-seconds, 2026-12-17)

User: the computer sits in the paint holding the ball. NBA rule 10 VII, offense only
(sim/three_seconds.py). Before the rule (user log): 7 of 60 half-court lane stays over 3 s,
6 the computer's, 5 with the ball, up to ~7 s.

| Computer v computer, 128 games x 12 min | No rule | Rule (CLEAR_AFTER 1.0) |
|---|---|---|
| Holder in the lane (share of half-court ticks held) | .324 | .17 |
| Offense men in the lane per tick | 1.20 | .66 |
| Stays > 3 s a team-game: with the ball / off it | .05 / .94 | 0 / 0 |
| Calls a team-game | - | .36 |
| Pts a trip (measure.py) | 1.134 | 1.119 |

- **Count**: runs while the offense holds or passes the ball in its frontcourt; resets on
  stepping out, a shot, a loose or dead ball. A man gathering his shot is not called; no
  "dribbles in to shoot" allowance. A call is a dead-ball turnover where the ball is.
- **Off the ball** (`clear_the_lane`): at `clear_after` = CLEAR_AFTER / tilt(discipline,
  0.5) (1.28 to 0.82 s) a man steps out to the nearest lane exit, dropping a roll, cut or
  stale screen. **With the ball**, the computer moves it on at the same count (shoot or
  pass, as off a dead dribble). The user's count shows beside the number from 1 s.
- **Too many calls**: NBA 2019-22 runs 0.06-0.09 offensive calls a team per 48 min (Kaggle
  play-by-play); the sim's .36 a 12-min team-game is ~20x. Calls are men already sent out
  who cannot get through a paint packed with help: 43% of the step-out ticks against a
  defender (12% his own man), 5.5 ft/s mean against 15+ open. CLEAR_AFTER 1.5 / 1.0 / 0.5:
  .78 / .36 / .29 calls; picking a defender-free exit changed nothing (.36). Left open:
  how bodies move through a crowd (contact), and defensive three seconds (not modeled:
  it would cut the rim protection the user wants more of; NBA 0.16 a team per 48).
- Geometry moved out of the lane: elbows 15.0 -> 15.5 ft (0.05 ft inside), horns' 4
  likewise, Spain's back-screener staged at (12, 55 deg) beside the lane, not under the big.
  Spain's edge over plain PnR: drop +4.84, hedge +4.12, switch +1.00 xP per 100.
- Spec changes (tests): a driver contained all the way runs out of lane time short of the
  rim; a stalled driver must pull back out of the lane in time; a cutter catches within
  2 s; against a switch Spain's back screen is not set in time (the edge is kept).
- Pars unchanged: OWN_PAR measured 1.105, hold priced 1.057 realized 1.033, GLASS_PAR
  0.106, TRIP_SD 0.53, GLASS_SD 0.74 (within noise of 0.48 / 0.70 previous fits: kept).

### Blind contact (feature/blind-contact, 2026-12-17)

User: do defenders who are not looking at a man still slow him? They did: contact
(sim/contact.py) ignored facing, so a help man watching the ball walled a cutter as well as
one squared up to him. Now a defender who cannot see the offensive man he touches (`sees`)
gives all the overlap, and the man slides past keeping BLIND_KEEP 0.7 of his speed into
him (the user's "minor penalty"). A screened defender stays planted; a screener gets no
bump (his contact is the screen: without that exemption he shoved the guard's defender
off the pick before setting it, and plain PnR's roller lead against hedge rose 5.3 -> 9.3,
erasing Spain's edge).

| Computer v computer, 128 games | Before | After |
|---|---|---|
| Three-second calls a team-game | .36 | .26 |
| Step-out ticks against a defender who cannot see him | 20% | 11% |
| Pts a trip (measure.py) | 1.119 | 1.116 (se .014) |

- Roller lead (tests' `_roller_lead`), plain / Spain: drop 1.65 / 6.56, hedge 5.33 / 8.59,
  switch -1.00 / -0.99 (main: 1.65 / 6.48, 5.33 / 9.45, -1.53 / -1.77).
- Awareness, 600 matched pairs, xP allowed per 100, +0.15 / -0.15: main -3.07 / +2.44,
  branch -2.14 / +2.71 (each ± .61-.63): no measurable change in its leverage.
- Pars unchanged: OWN_PAR measured 1.117, hold priced 1.057 realized 1.059, GLASS_PAR
  0.089, TRIP_SD 0.52, GLASS_SD 0.73.
- The remaining step-out contact is mostly defenders who see him (legal guarding
  position). Defensive three seconds (not modeled) is the NBA's answer to paint camping.

### Finishing off the catch (feature/offense-rating-map, 2026-12-17)

User: the computer passed up layups for corner threes, and the offense rewards only elite
shooters. In their game the computer kicked out 5 times from inside 5 ft with no defender
within 4 ft. In 32 computer games, decisions within 5 ft of the rim with no defender within
4 ft: 56% shot. Two faults in pricing the shot, one in the gather:

1. **Facing.** The holder turns to the rim while he gathers (`target_heading`; 101 of 107
   shots in the user's game left squared up), but the shot was priced at his heading on
   the catch: a man with his back to the rim 3 ft from it saw his layup at x0.4. Now
   priced as turned for the gather (`turned`). Open shots taken: 56% -> 89%.
2. **Stopped dead.** A catch off a pass stood the shooter for the gather (0.4-0.8 s), so a
   cutter caught at 6-15 ft/s stopped and his defender ran up to contest from ~2 ft. Now a
   catch inside SHORT_WITHIN going at the rim at STRIDE_SPEED (5 ft/s, placeholder) or more
   gathers in stride toward the rim (`gather.in_stride`, `stride_spot`), priced from there.
3. **Closeouts priced straight at the man.** `closed_in` ran a defender toward the shooter
   and stopped him 3 ft off, so a trailer stayed behind (contest stretched up to 2x). He
   now runs to the goal-side spot, as `man_target` sends him. Also prices drives.

Off-the-catch shots (32 games), make chance priced at the decision vs at release:

| Zone | Before (facing fix only) | After all three |
|---|---|---|
| rim | .718 / .581 | .677 / .608 |
| short | .548 / .461 | .566 / .509 |
| three | .383 / .362 | .381 / .362 |

| 128 games (measure.py) | Before | Facing only | All three |
|---|---|---|---|
| Pts a trip | 1.116 | 1.091 | 1.122 (se .014) |
| Rim share / FG | .19 / .66 | .20 / .63 | .16 / .64 |
| Three share (incl. corner) | .58 | .58 | .64 |
| Shots priced 1.8, realized | 1.72 | 1.54 | 1.57 |

- Pars hold: OWN_PAR measured 1.116, TRIP_SD .52, GLASS_PAR .105, GLASS_SD .75; hold set
  priced 1.056 realized 1.034.
- Open: the rim is still priced ~.07 high off the catch (help beyond the nearest closer
  arrives), and the top bins realize ~.2 below price. The shot diet is three-heavy (.64
  of shots against ~.40 in the NBA): pricing the rim protector into drives lowered rim
  share. Getting to the rim is the next lever (see the offensive matched pairs).
### Defensive three seconds (feature/defensive-three-seconds, 2026-12-17)

Completes three seconds in the key: NBA rule 12A V (sim/three_seconds.py). A defender in
the lane guarding nobody (no offensive man within ARMS_LENGTH 4.0 ft: half an 82 in
wingspan reaches a chest ~4.4 ft centre to centre; covers man pressure at 3 ft, not
packing it in at 4.5) is counted while the offense holds or passes the ball in its
frontcourt out of transition; suspended for a shot in the air, a loose or dead ball.
Penalty: a technical, one free throw by the offense's best `mid` shooter (FREE_THROW 0.78,
tilt k 0.4: x0.82 to x1.22; sim/free_throw.py), and the offense keeps the ball.

| Computer v computer, 128 games x 12 min | Main | No step-out | Branch (1.5 s) |
|---|---|---|---|
| Defensive calls a team-game (FT made-att) | - | 8.32 (1779-2130) | .18 (41-47) |
| Unguarded defender stays > 3 s a team-game | 3.92 | 1.95 | .06 |
| Offensive calls a team-game | .26 | .22 | .23 |
| Pts a trip (se ~.013) | 1.107 | 1.320 | 1.097 |
| Defenders in the lane a tick (unguarded) | 2.41 (1.29) | 2.47 (1.34) | 2.37 (1.24) |

- **Step-out** (`clear_the_paint`, defensive targets): at `clear_paint_after` =
  CLEAR_PAINT_AFTER 1.5 / tilt(discipline, 0.5) (1.93 to 1.17 s) a defender goes just off
  the side of the lane at his depth, or ATTACH 2.5 ft goal side of a man no farther from
  the rim; he holds while a man is `arriving` (closest approach within ARMS_LENGTH in
  ARRIVING 0.5 s). CLEAR_PAINT_AFTER 1.25 gives .08 calls.
- **Drop coverage set the constant**: stepping out to the nearest exit (up to the ball or
  the lane top) at 1.0 s took the drop big out before the roll and gave the roller an 8 ft
  lead (playrunner drop, Spain and switch tests failed). Side-only, attach-no-higher and
  `arriving` together pass them at 1.5 s, not at 1.25 or 1.0.
- **Remaining calls** are ~4x NBA (.04 a 12 min; offense is still ~10x). Of 30 calls in 64
  games, half had no step-out order in their last 1.5 s: men chasing or rotating through
  the lane with a target outside it, never ordered out. Left open.
- **Simplifications**: the ball is thrown in from beside the lane under the offense's rim
  (no sideline throw-in in the sim); the shot clock restarts at 24 (NBA keeps max(left,
  14)); the free throw is taken at once with no clock stoppage. The best shooter's FT%
  measured ~.835 in sampled games (NBA .78 is the league mean, not the takers').
- No existing test changed. Pars not refit: pts a trip within one se of main and no odds
  changed.

### Offensive rating map (feature/offense-ratings, 2026-12-17)

+0.15 on one rating for the home team, 500 paired games each (scripts/matched_pairs.py);
change in home's own scoring per 100 trips (`allowed("away")`, offmap/own.py).

| Rating | xP before fixes | pts before | xP after | pts after |
|---|---|---|---|---|
| three | +10.5 (.7) | +11.3 (1.5) | +11.6 (.7) | +10.9 (1.5) |
| confidence | +3.6 | +5.0 | | |
| passing | +2.9 | +5.2 | +3.2 | +4.6 |
| awareness | +2.4 | +2.8 | | |
| mid | +2.2 | +2.5 | | |
| handle | +2.0 | +3.9 | +1.6 | +1.2 |
| moving | +1.4 | +2.2 | | |
| finishing | +1.4 | +2.3 | +0.6 | -0.5 |
| rebounding | +1.3 | +2.0 | | |
| screening | +0.7 | +2.3 | -0.3 | -1.9 |
| composure | +0.6 | +1.1 | | |

"Before" is main 197a00d; "after" adds finishing off the catch and defensive three seconds.
Three is worth ~4x any other rating. Finishing is flat: FINISHING_K 0.4 against
SHOOTING_K 0.9, it does nothing against a contest (confidence does that for jumpers only),
and the diet is ~60% threes. Handle and screening do not create rim attempts.
Next: finishing through a contest; handle that gets deeper.

Finishing through a contest (54f8938): at the rim poise is finishing (FINISH_THROUGH_K 1.0),
not confidence; a short shot blends them by distance. +0.15 finishing, 500 pairs: xP/100
+0.6 -> +1.8 (.6), pts +0.6 (1.4); +0.15 confidence xP +2.5, pts +0.4. 128 games: pts a trip
1.142 (se .014); OWN_PAR measured 1.125, TRIP_SD .52, GLASS_PAR .099, GLASS_SD .74; hold set
priced 1.056 realized 1.056: pars unchanged. Rim share .17. Drives are priced right (1.0 bin
1.049 / 1.070) but pay little: the sim has no shooting fouls, the free throws and and-ones
that make getting to the rim pay in the NBA.
The top bins are overpriced, priced / realized: shoot set 1.6 1.594 / 1.440, 1.8 1.786 /
1.596, 2.0 1.952 / 1.702; drive set 1.4 1.378 / 1.188, 1.6 1.584 / 1.192; pass set 1.4
1.374 / 1.249. These pars were superseded by the shooting-foul refit below.

### Shooting fouls (feature/shooting-fouls, 2026-12-17)

The rating map showed finishing and handle paying almost nothing: with no fouls a drive's
best outcome was a contested two. A shot is now fouled (rolled at release, sim/shooting.py)
with FOUL_AT[zone] x `closeness` of the hardest contest x tilt(fouler's discipline, -1.0) x
tilt(shooter's finishing, 0.5) near the rim (none on a jumper). A fouled shot goes in x0.5;
free throws follow on arrival (sim/fouls.py). The autopilot and the Scout price the foul
(`expected_points`).

NBA 2022-23 play-by-play (S.FOUL matched to its free throws) against 256 computer games:

| zone  | fouled / FGA, NBA | sim  | and-one / makes, NBA | sim  |
|-------|-------------------|------|----------------------|------|
| rim   | .21               | .21  | .096                 | .097 |
| short | .14               | .13  | .091                 | .052 |
| mid   | .05               | .03  | .032                 | .018 |
| three | .011              | .010 | .007                 | .006 |

Free throws are shot from a lined-up lane with the clock stopped; a missed last one is a
live carom off the lane spots (FREE_THROW_EDGE 1.15): offense .107 (1024 games) against the
NBA's .118 (2022-23, n 5707). Shooting FTA 15 per 100 trips (NBA ~17). The fouled make is x0.5 everywhere; the NBA's is
nearer x0.6 on short jumpers, so short and mid and-ones run low.

Calibration with free throws counted (128 games): hold set 1.139 priced / 1.157 realized,
pass set 1.156 / 1.159, shoot set 1.306 / 1.284. Rim share .24 -> .27.
The top bins are still overpriced, but less: shoot set 1.6 1.584 / 1.518, 1.8 1.784 / 1.660,
2.0 1.943 / 1.789; drive set 1.4 1.376 / 1.226, 1.6 1.590 / 1.341; pass set 1.4 1.377 / 1.305.
The best looks the autopilot sees are worth less than it thinks (selection on a noisy price).

Offensive matched pairs, +0.15 home, 400 pairs, own xP / pts per 100 (before fouls in brackets):

| rating    | xP                 | pts                 |
|-----------|--------------------|---------------------|
| three     | +9.0 ± .8 (+11.6)  | +12.0 ± 1.7 (+10.9) |
| finishing | +2.8 ± .7 (+0.6)   | +3.3 ± 1.5 (-0.5)   |
| handle    | +1.5 ± .7 (+1.6)   | +5.2 ± 1.5 (+1.2)   |

### Post (feature/post-ups, 2026-12-18)

`post` (Profile, last field; PST in the bigs group of the ratings view) is the post-up skill.
It enters, always as edge(post, defender's on_ball_d, POST_K = SKILL_K 2.0), sim/post.py:

- seal: BASE_SEAL 0.25 x (weight ratio)^2 x (height ratio)^2 x edge, per duel at the block.
- back-down step: BASE_GAIN 0.4 x (weight ratio)^2 x edge, per duel (BACK_PACE 4 ft/s for 0.5 s).
- drop step: BASE_DROP 0.3 x (burst ratio)^2 x edge, one roll; a loss picks up the dribble.
- the post shot (sim/shooting.py `post_skill`, `post_poise`): tilt(post) for a hook inside
  HOOK_WITHIN 10 ft, its geometric mean with tilt(mid) for a turnaround beyond; post is the
  poise through a contest. Size enters the shot through reach (contest, blocks) and the
  shield (POST_SHIELD 0.5). The defender's on_ball_d does not enter the shot (as for every
  contest in the sim).

Act table (each a per-roll odds; hook/turnaround p(make) with the defender 3 ft goal side;
small 78 in / 215 lb, avg 82 / 245, big 85 / 275; defender 82 / 245, on_ball_d .8 good / .2 poor):

| defender | body | post | seal | step | drop | hook 7 ft | turnaround 13 ft |
|---|---|---|---|---|---|---|---|
| good | small | .2 / .5 / .8 | .05 / .10 / .17 | .09 / .17 / .31 | .09 / .16 / .30 | .29 / .42 / .59 | .09 / .13 / .18 |
| good | big | .2 / .5 / .8 | .10 / .19 / .34 | .15 / .28 / .50 | .09 / .16 / .30 | .35 / .48 / .65 | .18 / .23 / .29 |
| poor | small | .2 / .5 / .8 | .17 / .32 / .58 | .31 / .56 / .90 | .30 / .55 / .90 | .29 / .42 / .59 | .09 / .13 / .18 |
| poor | big | .2 / .5 / .8 | .34 / .62 / .90 | .50 / .90 / .90 | .30 / .55 / .90 | .35 / .48 / .65 | .18 / .23 / .29 |

Posted beats squared up at every distance (post .5, avg: 7 ft .45 vs .34, 10 ft .40 vs .28,
13 ft .19 vs .11, 16 ft .39 vs .22). The 13 ft dip is the short zone's curve, not the post.

## Re-evaluation: what to fix, in order

1. **Price the blow-by.** Find what absorbs a beat: help arriving too cheaply, the
   beaten freeze (0.5 s), or the offense pricing every option alike. Measure what follows a
   `BeatenOnBall` (time to shot, zone, contest, help arrival) against held drives, then fix
   the absorber. This is the lever for on_ball_d and handle both, and isolation plays are
   only worth adding once a beat is worth something.
2. **Contest skill.** Contesting a shot needs a defender skill, not reach and position
   alone. Fix the dunk so it no longer erases finishing at the rim.
3. **Split the overloaded ratings.** Add a chase rating (screen navigation and trailing
   shooters), separate from one-on-one on_ball_d. Unburden awareness. Fix motor so it is
   effort (incidence and recovery) without adding chances to be beaten.
4. **Measurement standard.**
   - Merge the act bench and matched pairs.
   - Per mechanic, keep a bench curve as a regression test.
   - For game effects, randomly assign ±0.15 to each rating per team-game and regress
     (projected 150-200 games for se 0.5 on every rating at once). Optional later: one
     random stream per mechanic, so paired games stay in sync.
5. **More plays** (iso, post entry, staggers and flares, drive-and-kick), after 1 and 3,
   so each play's value comes from the acts it creates.
