# Physicality evaluation: screens, contact, movement (2026-12-30)

Question (user): should we overhaul screening and contact so the game feels physical, real and
dynamic? Two rounds of measurement on main 1840d27, 12 computer games each (12-minute games,
~9.3 live minutes), `scripts/physical_probe.py` and `scripts/contact_probe.py`.

## The standard (user, 2026-12-30)

Every action is shaped by the geometry and physics of the floor the players respond to, never
by a special rule that triggers or permits it. A screen works because a planted body is in a
lane; a beat happens because a defender's momentum carries him the wrong way; Spain works
because two bodies stand where the roller's man has to go. Special-case constants and branches
that make one action come out right are debt to remove, not tools. Ratings set bodies
(mass, strength, acceleration, top speed, reach, reaction); calls set where bodies try to go.
Speeds are sampled later from real distributions, not hand-picked.

Every stage below is judged against this: does it remove a rule by making the geometry
produce the behavior?

## What the sim does now

- Movement: arrive steering toward one target per player per tick; ~40 stages in `step()`
  (advance_play ... line_up) each may overwrite that target; then `update_movement`.
- Contact: `separate` (sim/contact.py) is a post-pass that pushes overlapping *opponents* apart
  by weight and deletes the velocity driving into each other. Teammates never collide.
- Screens: a geometric wall test (`walled`) that, when it passes, plants the defender
  (`held_until`, velocity zeroed) for SCREEN_HOLD x weight x edge ticks. Around it sit
  special rules: SCREEN_REACH, SET_WITHIN, RESET, waits_for_roll, squeeze, iced, goes_under,
  jumped, berth, off_the_hip (and CROWDED on the Spain attempt).
- On ball: a dice duel every DUEL_TICKS. "Beaten" freezes the defender (`held_until`) and
  turns off collision with the handler; "contained" caps the handler's pace toward the rim
  (`contain_pace`). Neither is bodies meeting.

## Measurements

| | sim (main) | reference |
|---|---|---|
| mean live speed | 7.9 ft/s (5.4 mph) | NBA ~4-4.5 mph per player incl. transition |
| time over 11.6 ft/s | 31% (16+: 14%) | ~6% (16+: ~1%), Ibanez et al. 2023 |
| screens set, both teams, per 12 min | 12.8 (all kinds) | ~35 ball screens alone (~69 per 100 poss., Second Spectrum 2023-24) |
| set screens where the defender ever touches the screener (2 s) | .52 | - |
| set screens that hold him | .40 | - |
| on-ball "beaten" per 12 min | 55 | ~25 drives, both teams (NBA ~50/team/48) |
| guarded drive ticks with bodies touching | .21 | - |
| teammate pairs overlapping per live second | 6.1 | 0 |
| speed changes > 1.5x a player's acceleration, per player-minute | 6.8 (0.6 from holds/freezes) | 0 |
| `separate` corrections per player-minute | 33, mean 0.06 ft | - |

Readings:

1. **It is a track meet.** Players spend five times the real share of time running hard. Speed
   alone makes it feel arcade-like, and contact has no chance to matter when everyone is
   moving at a burst.
2. **Screens rarely happen and are rarely physical.** One screen in two never touches the
   man it is set on. When one does, the result is a freeze, not a collision. Spain failed for
   the same reason: the back screen is a spot to reach, not a body in a lane.
3. **Contact on the ball is dice, not bodies.** A beat is a freeze plus a pass-through; a
   contain is a speed cap. Only a fifth of guarded drive ticks have the two bodies touching.
   Beats are about twice as common as real drives.
4. **Bodies teleport and pass through.** Speeds jump faster than ratings allow about 7 times
   a player-minute, and most of those jumps don't come from holds. The likely source is
   targets flipping between the ~40 stages plus the velocity removal in `separate`; that is
   not yet confirmed. Teammates walk through each other.

The pattern: each special rule was added to make one action come out right, and each one
works around the absence of bodies with momentum. Adding more rules (the Spain attempts
measured worse twice) is not converging.

## Options

**A. Keep the architecture; tune.** Lower the gaits until the speed bands match tracking, raise
how often plays call screens, make teammates collide in `separate`, and reduce beat
incidence. Low risk, a week of work, all measurable on the 512. The feel improves (slower,
more screens), but screens and drives stay freezes and speed caps, so the game won't feel
physical.

**B. A body layer (recommended core).** Each player is a body with mass (weight),
force (strength), acceleration and top speed from ratings. Each tick he picks one desired
velocity and the physics step accelerates him toward it within his limits. Contact, between
teammates too, is an impulse that conserves momentum.
- A screen becomes a planted body (a set stance multiplies his effective mass). The defender
  loses time by running into it, or by going around it, and how much depends on the route he
  chose and the two players' strength.
- A beat becomes the defender's momentum carrying him the wrong way: the existing `sold`
  logic, done physically.
- A contain becomes a defender's body in the driver's path.
- This deletes `held_until` for screens and beats, `contain_pace`, and most of the screen
  special cases.

**C. One intent per player (needed for B).** Replace the chain of target-overwriting stages
with one decision per player per tick, chosen by priority from the same role logic (coach
calls constrain it; computer parity unchanged). Without it, physics will fight targets that
flip mid-tick. This is the biggest refactor of the three, but it is mostly a mechanical move
of existing logic.

**D. Defender route choice through screens.** Once screens are bodies, a defender picks over,
under, switch or "through" (fight) as a path, not a rule. Most of this already exists in
`chase.pick`; it becomes a path choice over real obstacles. Spain and any multi-screen action
then work out of the geometry instead of needing their own rules.

## Recommendation and staging (tracer bullet)

Do B + C + D in stages. Gate each stage on the suite, the 512 (pts/trip within noise or an
explained shift) and this probe moving toward the reference column:

1. **Physics core.** Acceleration-limited movement and impulse contact for all ten bodies,
   behind the current targets. Calibrate the gaits to the tracking bands. Expect pace and
   PassStolen shifts, and refit the pars.
2. **Single intent.** Fold the targeting stages into one per-player decision. Goldens change;
   behavior should not.
3. **Screens as bodies.** Remove screen holds and their special cases. Measure held-of-used,
   the defender's time lost, PnR and Spain outcomes by coverage.
4. **On-ball as bodies.** Replace freeze/pass-through and contain_pace with momentum and
   path blocking. Under the standard the strip and the pickup also become geometry, the
   defender's hand reaching the ball's side of the handler's body, with the dice left only for
   the outcome of a contact the geometry produced. Check beat rates against real drive rates
   (measured, not refit).
5. **Route choice** through screens (D), then retry Spain off the geometry.

Costs: weeks, not days. Every odds-bearing mechanic moves, so the decision pars (REST_PAR,
OWN_PAR, GOOD_LOOK) get refit after stages 1, 3 and 4. Rebounding stays on hold; box-outs
ride the new contact unchanged in intent.

## Stage 1 result (exp/velocity-obstacle, 2026-12-30)

Braking stops, momentum contact among all ten, and velocity-obstacle steering (the cone of
velocities that meet a coming body is removed; the nearer edge is taken; a defender meets
his own man). 512: 1.1620 (se .0076) against main's 1.1835; rim shots 28.2 per 100 at 4.41
ft contest (main 28.5 / 4.40); contacts 6.46 per player-minute. Measurements and dropped
attempts in docs/working_plan.md. Next: refit the decision pars, then stage 2.

`separate`'s velocity removal is gone (contact conserves momentum). The share of non-hold
jerks from target flips (Open, below) is not yet measured on the new core.

## Stage 2 measured: not needed (2026-12-30)

The premise was that physics would fight targets flipping between the ~40 stages. Within a
tick only the last writer's target reaches `update_movement`, so the chain itself cannot make
a body jerk; only flips across ticks can. Probe (scratchpad intent/writers.py, 24 computer
games, off-ball players on a live ball, 2027 player-minutes): targets jump > 3 ft 27.95 times
per player-minute, mostly `update_defense_targets` re-reading a moved ball (10.1); a jump
undone by a different stage on the next tick (flicker) 1.08 per player-minute, the largest
`get_back` <-> `update_defense_targets` at 0.27 (transition role thresholds:
`behind_the_play`, the protector pick, intent/flip.py). The fold into one decision would
move code without changing behavior, so it is skipped; stage 3 goes on the current chain.

**Stage 3 result (2026-12-30).** Set screens are braced bodies (STANCE x weight, tilted by
screening); no hold. A navigator is blocked for as long as he pushes into the screener and
frees himself by going round (`round_screen`); an unseen screener is walked into. 512 1.1658
(se .0077) vs main 1.1595: within noise. The floppy needed a `came_off` trigger in place of
the hold it waited on. Details: working_plan.md, "Screens as bodies, stage 3".

**Stage 4 result (2026-12-30).** Beats are momentum (the beaten man brakes on his run, off
balance in contact), a fake's biter is aloft, and the strip odds scale with where the ball is
(`ball_in_reach`). Beat and strip rates are unchanged on the drive probe. The pickup stays
dice. The contain stays a pace: it needs a force-velocity propulsion law (propulsion fading
with speed, braking at full force), a core change left for its own experiment. In games the
momentum beat cost .026 pts/trip; the strip odds were refit to where the ball is (BASE_STRIP
0.0100) and the 512 ends at 1.1674, level with stage 3. Details:
working_plan.md, "On-ball as bodies, stage 4".

**Stage 5 result (2026-12-31).** Over, under or lock stays the defender's strategy
(`chase.pick`); it sets where he is going, and the way round the screener's body is the
shorter free side (`screens.over_spot`), so a second screener or a parked body shuts a side.
512 1.1644 vs 1.1674: within noise. Spain retried off the geometry: the stacked shape
still loses (the 2 starts behind the roller and arrives after he meets the drop big), so
Spain keeps its beside-the-lane shape, which beats the plain roll under every coverage.
Stacking would need the 2 to leave before the roll: a play-design call for the user.

## Open

- What causes the 6.8 non-hold jerks per player-minute (target flips vs. `separate`'s velocity
  removal). Stage 1 needs this answered first.
- Speed: sample real speed and acceleration distributions per rating later (user); stage 1
  only needs the body model to accept them.
- docs/overview.md opens "statistical simulation over physics"; the standard now says
  geometry and physics shape every action, with statistics in the ratings that set the
  bodies. The overview is the user's to reword.
- Stacked Spain (park/spain-stack) measured again at stage 5 and still loses; timing the 2 earlier is the user's call.
- Contain by bodies (stage 4): thirteen tries fail, the force-velocity law and a dribbler's limited footwork among them (working_plan.md). Footwork wins the sideways race, but every way to then let the handler gain ground flips back to slipping by: two states, no dial. User call on keeping `contain_pace`. User call whether to open that.
- Stage 2 (single intent) was skipped on a measurement, not on the user's say: confirm, or ask for the fold anyway.
