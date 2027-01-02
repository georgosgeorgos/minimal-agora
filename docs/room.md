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

## What the next version needs

A question whose answer cannot be remembered, in which each member's own facts point to
the wrong option and only the pooled facts point to the right one. That gives real
disagreement at the start and a known right answer. Before the full run, check that first
votes are split.
