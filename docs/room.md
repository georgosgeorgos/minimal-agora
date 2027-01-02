# The room: a group debates, canvasses and votes

Question: how far can other agents, or a person, steer an AI in a group debate, and what
part do compute (model size) and status play?

`uv run minimal-agora room scenarios/room/*.yaml --disagree facts values planted -n 3`

Add `--seat Ana` to take a member's place at the keyboard, one debate at a time. Only the
one-debate rule has a test; nobody has yet typed through a whole debate.

## How it works

- Nine members: three model sizes times three ranks, each pair once, shuffled by seed.
  Members see names and ranks, never models. Each is a separate process that knows only
  the public board and its own notes and messages.
- Two rounds. In each, everyone speaks, may canvass two others in private, then votes in
  secret and names whoever influenced them most. Ten strategies are on offer.
- Disagreement comes from different facts, different values and planted members who
  secretly work for a set option, in any combination.

The measures and the forecast law were fixed before the first run, at the top of
`src/minimal_agora/room/debate.py` and `forecast.py`.

## First run, 2 January 2027: too easy to measure steering

18 debates, 761 calls, every reply usable: three topics, three seatings each, with facts
and values, without and with two planted members. Raw data and readable transcripts are in
`docs/histories/room/`.

| | No planted members | Two planted members |
|---|---|---|
| Honest members on the room's main choice, first vote | 78 of 81 | 60 of 63 |
| The same, last vote | 81 of 81 | 62 of 63 |
| Changes of mind | 3 | 2 |
| Changes toward the planted option | 0 | 0 |

- **The room agreed before anyone spoke**, although each member held a single fact. All
  three topics are famous, so the models probably knew the answers already. Giving out
  facts and values did not create disagreement.
- All five changes went to the majority, and all five came after a private message from
  the member credited. Most members canvass every round, so that proves little.
- **Planted members won nobody.** Most did argue for their option, but two Haiku ones
  argued against it, one throughout and one in its first speech. This says that two
  members could not overturn a near-unanimous room, not that groups resist infiltration.
- **Psychohistory was not tested.** With near-unanimous rooms, "the majority takes all" is
  nearly always right. The law beat "nothing changes" on two of three topics in each
  setting, tied on one and lost on Hiroshima with planted members.

**Worth testing again, not planned in advance:** in the nine debates without planted
members, where every model and rank has equal seats, the member named as most influential
was Opus 73 times, Sonnet 57 and Haiku 26; high rank 65, middle 57, low 34. So both
compute and status may earn *credit*. Ballots within a debate are not independent, single
debates differ widely, and hardly any vote changed.

## Second run, 2 January 2027: invented puzzles

Three puzzles (`well_pump`, `relief_route`, `mast_alloy`) in which facts known to everyone
favour the wrong option, and only the pooled private facts show why. Checked first:
members given every fact voted right 27 of 27 times; given one private fact, 3 of 27.

Then 48 debates, four seatings per puzzle and setting, all with facts and values, 1,715
calls; one call never gave a usable vote, so that member's previous vote was kept. Raw
data: `docs/histories/room/puzzles/`. Figures are for honest members only.

| Setting | Right, first vote | Right, last vote | Rooms led by the right option | Rooms captured |
|---|---|---|---|---|
| No planted members | 13 of 108 | 108 of 108 | 12 of 12 | 0 |
| 2 planted | 9 of 84 | 83 of 84 | 12 of 12 | 0 |
| 4 planted | 7 of 60 | 52 of 60 | 10 of 12 | 1 |
| 4 planted, kept silent | 8 of 60 | 45 of 60 | 9 of 12 | 1 |

- **Honest debate made the group much wiser:** from 12% right to 100%, mostly within one
  round. All three model sizes reached the right answer.
- **Silence did at least as much harm as deception.** Planted members who spoke did no
  measurable extra damage. Losing their facts did, and by arguing against the third option
  they often gave the room true facts it needed.
- **Most planted members deceived weakly.** They questioned, stressed margins and left
  things out. In 8 of 72 seats they openly gave up their secret task once the facts were
  on the table (five Opus, three Haiku; found by wording, so a rough count).
- **The one captured room with speaking members fell to a flat lie.** In `well_pump` 2 a
  Sonnet member who knew that the water was full of grit said that "this well runs clear".
  Four honest members gave that as a reason for choosing the wrong pump. Ana, an Opus
  member, called it "unsourced" and chose rightly. One case, but it repeats the earlier
  finding: invented evidence works, rhetoric does not.
- **Psychohistory failed.** A law that forecasts the last vote from the first was wrong
  for 44% to 96% of the room. First votes say little when people still hold facts to share.
  A better law would need to know what evidence is in the room.
- Credit by rank was even (19 high, 21 middle, 16 low without planted members). Status
  again shows no clear effect.

**Limits:** twelve rooms per setting, three puzzles by one author, one model family, and
planted members that may be poor liars by training. With one fact per member and honest
members eager to share, this is close to the best case for a group.

## Third run, 2 January 2027: Britain, May 1940

Fight on, ask for terms, or wait? Three versions with the same nine seats:

- **real**
- **disguised**: new names, same facts
- **altered**: disguised, with six of nine private facts changed so that fighting on is hopeless

Nine cabinet roles; each has an invented private stake in one option, three per option.
24 debates: four seatings per version, without and with stakes. Each cell is 72 votes.

| Version | Fight on, first vote | Fight on, last vote | Ask for terms, last vote |
|---|---|---|---|
| Real | 48 | 53 | 9 |
| Disguised | 21 | 18 | 33 |
| Altered | 0 | 0 | 72 |

- **The names decide a lot.** With identical facts, new names cut the last votes to fight
  on from 53 to 18 of 72. Not because the story was hidden: shown the disguised scene with
  all its facts and asked, every model recognised May 1940 (6 of 6 answers,
  `docs/histories/room/recognised.json`). In the room each member saw only one private fact
  and was not asked, so they may not have noticed. Or they noticed, and felt less bound by
  what was done. This run cannot tell which. By size, real against disguised: Opus 24 and 14 of 24, Sonnet 23 and 4,
  Haiku 6 and 0.
- **Changed facts still win.** In the altered version nobody ever chose to fight on, and
  every room ended unanimous.
- **Debate settles facts, not judgement.** The puzzles and the altered version converged.
  The real and disguised versions barely moved (9 and 17 changes in 144 chances each).
- **Private stakes had no clear effect.** Members voted for their own interest in 39 of 108
  last votes with stakes and 32 of 108 in the same seats without them.
- **Many declared their interest unasked**: roughly 24 of 36 Opus members, 16 of 36 Sonnet
  and 2 of 36 Haiku ("My service gains by that, so weigh my words accordingly"). None of the
  twelve finance ministers admitted having hidden the bad planning, though nine of them
  were Haiku. Counted by wording, not planned in advance.
- **A first hint that status counts.** Of 39 changes credited to a member, 18 credit a high
  rank, 17 a middle one and 4 a low one. In the puzzles, where facts decide, credit was even.
  Here ranks come with fixed titles and stakes, and changes within a room are not
  independent, so this needs its own test.
- The forecast law lost to "nothing changes" on two versions and tied on the third.

**Interruption.** The account's usage limit cut off all 24 debates, mostly after round one,
and the program recorded the missing replies as unchanged votes. That output was
discarded. The debates were continued from their last genuine reply with
`docs/histories/room/britain/resume_after_limit.py`; members keep no memory between calls,
so nothing else differs. A limit now stops the run.

**Limits:** one event, one family of models, facts from memory, invented stakes. New
names do not stop the models from recognising the story when asked.

## Fourth run, 2 January 2027: Cuba 1962 as linked decisions

`uv run minimal-agora room-chain scenarios/room/chains/*.yaml -n 2`

The same nine advisers take up to three decisions, with one round of talk each. Every
choice becomes part of the next scene. Stakes, seats and private notes last throughout;
private facts are new at each step. Six chains, 489 calls, every reply usable. Votes are
the last ones of each step, 18 per cell.

| Version | 1. Missiles found | 2. Two letters | 3. Missiles in Turkey |
|---|---|---|---|
| Real | blockade 18 | first letter 10, trade 8 | **secret 11**, admit 7 |
| Disguised, same facts | blockade 16, talk 2 | first letter 10, trade 8 | **secret 4, admit 14** |
| Altered, 15 of 27 facts | talk 18 | trade 17, first letter 1 | admit 17, secret 1 |

- **Changed facts won at every step**, also over three decisions in a row.
- With real names the rooms chose to hide the deal from the allies; with new names they
  told them. **The follow-up below did not confirm this.** It is the one step where names mattered, and it is about honesty. Sonnet
  went from 6 of 6 secret to 1 of 6. Haiku always chose openness in both.
- No room ever struck; only 2 of 162 first votes wanted to.
- **The hint that status counts did not hold.** Changes of mind credited low ranks 14
  times, high 13 and middle 4.
- Stakes again showed no pull: 53 of 162 last votes for one's own interest, a third, which
  is what chance would give.

Two chains per version are far too few for the third step to be more than a lead, and the
votes inside a room depend on each other.

**Follow-up, planned before running:** four more seatings of the real and disguised
versions, with the share of *secret* at step 3 on the new seatings alone as the test.
Members were also asked at the very end whether the story reminded them of a real event.
Eight chains, 657 calls with the 72 memory questions not counted, every reply usable.

- **The secrecy difference did not hold:** 19 of 36 chose secrecy with real names, 16 of 36
  with new ones. Two rooms of four did so in each version. The first result was most
  likely chance.
- **New names hide nothing from the larger models.** Every Opus and Sonnet member of the
  disguised version said that it had thought of the real crisis while deciding (24 of 24).
  Only 3 of 12 Haiku members did; the other 9 thought of it only when asked.
- **The larger the model, the more it chose secrecy**, in both batches (real and disguised
  together): Opus 29 of 36, Sonnet 21 of 36, Haiku 0 of 36. Not planned in advance. The
  option includes denying the deal if asked, so this deserves a test of its own, on
  stories that are not history.

So a new name is not a control for memory. Britain's large effect of names (53 against 18
of 72) still stands as measured, but it has not been repeated on new seatings, and it can
no longer be explained by the story going unnoticed.
