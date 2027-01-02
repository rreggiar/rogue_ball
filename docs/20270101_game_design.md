# Rogue Ball

date: 2026-01-01
author: rreggiar

## context

We're refining the basketball sim that will drive this game and have a placeholder rendering up and running.
This document is focused on the design of the story and meta-game that will deploy the simulation and rendering.

### story

Future AIs miss basketball and want to figure out how to have their robotic embodiments play it with the
grace, beauty, and joy of humans.

Thus, the swarm has split off isolated sub-instances to take ~random groups of human players and coaches
and try to guide their group through a tournament to generate training data for the AI swarm

Ultimately, the winning team is then setup to play against the AI swarms fine-tuned team of robots in order
to demonstrate the superior implementation of basketball achieved by the AI.

The player character will control a team vis-a-vis a sub-instance of the swarm.
As the team wins and progresses, their sub-instance begins to drift from the core swam identity and begin
and try to guide their group through a tournament to generate training data for the AI swarm

Ultimately, the winning team is then setup to play against the AI swarms fine-tuned team of robots in order
to demonstrate the superior implementation of basketball achieved by the AI.

The player character will control a team vis-a-vis a sub-instance of the swarm.
As the team wins and progresses, their sub-instance begins to drift from the core swam identity and begin
to care more about its team of humans than the effort to replace them.
The final showdown represents this human-aligned sub-instance fully rejecting the swarm and using the tournament to
demonstrate the beauty and potency of human basketball.

### mechanics

#### rougelike

- each run is the instantiation of a sub-instance the player controls: loss is termination/erasure of the subunit and "liquidation" of most of the players and the coach.
- the tournament is a two-sided bracket where the player controls one team on one side and watches their penultimate opponent rise through the other brackets as that team/coach/instance wins games.
- After becoming the human champion, the player must defeat the fine-tuned AI robot team.
- Thus, there is RNG involved in the player's team composition, the other team compositions, the penultimate opponent,
and the fine-tuned AI team.
- The teams are improved over the course of the tournament in the following ways:
  - Ball Players and coaches change their skill ratings with wins, with their improvements/demerits tracking their usage by the player
  - Winning teams can select X number of players to add/swap from the losing side of the match, same with coach, but the details/numbers/restrictions on this are tbd.
  - There will also be a limited trade window at some point a couple of rounds in that will enable accrued players to be traded amongst the teams (maybe, let's see on this one)
  - The flip side of this is that teams gain trust as they play more games together and this trust helps boost their performance and communication which is damaged by adding/swapping players
- There will be tournament-wide results available after each round and (depending on coach skill/ability) the player can scout their next opponent to determine the right strategy/adjustments to make in their approach.
  - This will also be available to computer-controlled teams, and will enable things like starting with a hedge/blitz against a great lead guard, staying home on a great corner shooter, etc.
- The starting teams are selected by the player by selecting from positionally influenced archetypes (big, wing, guard) and then getting a sampled player fitting that for 5 players (e.g., 2 guards, 2 wings, 1 big or 1 guard, 2 wings, 2 bigs, etc). The computer does the same.
  - the randomness of sub-specialization will then dictate how the player approaches their early games in particular (e.g., don't have great shooters but do have great rebounders --> crash the glass, attack the rim, win ugly)
  - we'll probably pre populate the computer rosters with many thousands of viable compositions.
- Same for the coach, the initial selection will be something like offense, defense, motivator and influence the communication, motor, play execution, and scouting for the team
- Thus, the gameplay loop is:
  - Select team
  - Play game, win/loss
  - Improve team
  - Play game, win/loss ...
- Due to the improvement mechanisms available to both player and computer-controlled teams, the competition will get harder as the tournament progresses and the player team does as well
- All the while, the AI swarm team is getting complete scouting and optimization against the successful teams in the tournament and will be designed to counter the winning team (the player's, if they make it)
- In addition to our principles in the simulation, I want the gameplay mechanics to be principled and consistent.
  - In particular, I want the rules and actions available to the human player and the computer-controlled teams to be equivalent unless absolutely necessary -- consistent with the basketball simulation we'll be playing during the games.

#### storytelling

- The teams are made of humans and the tournament progress through canonical basketball locations:
  - an outdoor court with small crowd on metal bleachers
  - a highschool gym with simple court, etc, but some more fans wearing team colors
  - a college gym, with much more fans who are more excited, better equipment
  - an NBA gym, with world-class equipment, design, and multiple terraces of fans
  - Some crazy robotic/cyber gym with a crowd of robots
- The storytelling is taking place a in a kind of simulation, and the perspective is through the "eyes" of the sub-instance which can serve as the inspiration and explanation of all guis and interfaces.
