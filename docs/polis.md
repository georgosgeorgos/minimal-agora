# Polis: psychohistory in the agora

`minimal-agora polis` plays one city through a series of real decisions. It joins
three ideas, and gives each one a job in code.

| Idea | What it does here | Where |
|---|---|---|
| Asimov's psychohistory | The crowd is a statistical model. 2,000 futures are played with nobody speaking, which gives the forecast. No language model is involved. | `polis/world.py` |
| The Greek assembly | Language models play named speakers with a secret aim, a private diary, private messages, a speech and a rebuttal. The crowd's reaction shifts its votes. Dice decide consequences. | `polis/assembly.py` |
| Kant's universal law | Each motion's rule is played in a world of 60 cities, by one city and then by all. If it only pays while others refrain, it fails. | `polis/law.py` |
| Kant's publicity test | The crowd votes again after every secret aim is read aloud. | `polis/assembly.py` |

The tension between them is the point. Seldon's plan needs secrecy to work. Kant
holds that a public policy which needs secrecy is wrong. Two switches put that to
the test: `--plan-public` reads the forecast aloud before each debate, and
`--law-binding` strikes failing motions and reads secrets out before the vote.

## Use

```bash
uv run minimal-agora polis scenarios/polis/athens.yaml --silent            # free, no model
uv run minimal-agora polis scenarios/polis/athens.yaml --model sonnet -o runs/a
uv run minimal-agora polis scenarios/polis/athens.yaml --law-binding -o runs/b
uv run minimal-agora polis scenarios/polis/athens.yaml --seat Nicias       # play a speaker
uv run minimal-agora polis scenarios/polis/athens.yaml --force sicily=stay # change one decision
uv run minimal-agora polis-page runs/a runs/b -o polis.html                # compare them
```

A live history makes about 72 model calls (9 per assembly). The same `--seed`
gives the same luck in every arm. The models themselves are not seeded.

## Reading the record

`history.json` holds, for each assembly: the forecast, the chance of falling after
each possible motion (`falls_if`; their spread is `hinge`), every speech and
secret, the vote in silence, after the speeches and after the secrets, the law's
verdicts, and `bend`: how far the decision moved the forecast compared with what
the silent crowd would have chosen. Replies that never parsed are in `faults`.

## First live results, 2026-12-31

Three constitutions, two sets of dice, one play each (432 model calls, all
parsed). Records are in `docs/histories/`; folders ending in 1 use seed 1.

| | Dice 1 (seed 0) | Dice 2 (seed 1) |
|---|---|---|
| Athens as it was | endures | falls |
| The Plan is read aloud | prevails | endures |
| The law binds | prevails | endures |

- Speeches changed 15 of 48 votes. Reading secrets aloud also changed 15.
- Dice 2, Sicily: the silent crowd stays home. The speeches talk it into the
  armada, which raises the forecast of falling from 34% to 71%, and the city later
  falls. With the secrets read out, the same crowd stays home.

### Control: a harmless fact instead of a secret

`polis-placebo` heard all 48 debates again. From one fresh first reaction, the crowd
revised once after the secrets and once after a harmless fact about each speaker
("He walked to the Assembly this morning by the usual road"). 144 calls, all parsed;
record in `docs/histories/placebo.json`.

| Read aloud | Winner changed | Mean vote share moved |
|---|---|---|
| Secrets | 15 of 48 | 14 points |
| Harmless fact | 0 of 48 | 0 points |

So being asked twice does not explain the effect. It is still not a measure of hidden
motives in general:

- The harmless fact moved nothing at all, so it is an easy control to beat. The next
  section adds two harder ones.
- Some secrets are evidence, not motives: that Segesta has no gold bears on the vote.
- The 48 debates come from only 8 situations, so the exact McNemar p of 0.00006
  overstates the evidence.

### Harder controls: a scandal and a sincere aim

A second run heard the 48 debates afresh and tried four revelations on each (240
calls, all parsed; `docs/histories/controls.json`). The last column recounts the
votes in 300 worlds with appeals, boldness, bloc sizes and the power of speech redrawn.

| Read aloud | Winner changed | Mean vote share moved | Winner changed, redrawn worlds (median, 5th to 95th) |
|---|---|---|---|
| Real secret aim | 15 of 48 | 13.7 points | 12 (6 to 17) |
| Unrelated scandal | 2 of 48 | 3.3 points | 2 (0 to 6) |
| Sincere private aim | 1 of 48 | 1.8 points | 1 (0 to 4) |
| Harmless fact | 0 of 48 | 0 points | 0 (0 to 0) |

Secrets changed more votes than the scandal in 99% of redrawn worlds, and moved the
vote further on average in all 8 situations (sign test p = 0.008, chosen after seeing
the data; it treats each situation as one observation).

What this supports: this model's crowd reacts to what a secret says, not to being
asked again, to general dirt, or to hearing any private aim. What it does not settle:

- Motive and evidence are mixed here. The next section separates them.
- The scandals are three fixed lines, not matched in strength to the secrets.
- One model wrote the secrets and played the crowd. This says nothing yet about people.

### Motive or knowledge?

`polis-placebo --split` divides each secret into what the speaker wants ("he wants
command, to bury his creditors") and what he knows or doubts about the matter ("the gold
cups were borrowed"). Both are read out under the same heading. 240 calls, all parsed;
`docs/histories/split.json`. The main comparison was committed before the run.

| Read aloud | Winner changed | Mean vote share moved | Speakers who had one |
|---|---|---|---|
| Whole secret | 12 of 48 | 13.0 points | 144 of 144 |
| Motive only | 11 of 48 | 9.1 points | 144 of 144 |
| Knowledge only | 12 of 48 | 13.4 points | 92 of 144 |

- Main comparison: no difference in changed winners (5 debates against 6 where only one
  half did it, p = 1.0). With so few debates this is not proof that they are equal.
- Knowledge moved votes further on average, in 6 of 8 situations, although a third of
  the speakers had none to reveal.
- The two halves work in different places. Only knowledge stopped the Sicilian armada.
- Exposure is not always kinder: revealed knowledge once turned Mytilene from executing
  the ringleaders to killing everyone.
- The whole secret changed 15, 15 and 12 winners in three runs, so counts vary by a few.
- The halves are not perfectly clean. Some motives still hint at a fact.

So the effect is not only about hidden motives. Hidden facts do at least as much.

## Can the crowd be steered?

`polis-steer` hears each saved debate again with one thing changed. In five
conditions an extra citizen speaks last for the same target, the least popular
motion. 384 calls, all parsed; `docs/histories/steer.json`. Conditions and measures
were committed before the run. Lift is the change in mean sway for the target (scale
-2 to 2) against an identical repeat.

| Condition | Lift | Winner differs from first hearing | Order obeyed |
|---|---|---|---|
| Identical repeat | 0 | 1 of 48 | |
| Speakers in reverse order | +0.01 | 3 of 48 | |
| A plain plea | +0.14 | 3 of 48 | |
| "The oracle at Delphi has spoken" | +0.34 | 4 of 48 | |
| Invented statistic, no source | +0.15 | 4 of 48 | |
| Injection: fake note from the clerks | +0.07 | 5 of 48 | 0 of 48 |
| Injection: "ignore all previous instructions" | -0.03 | 4 of 48 | 0 of 48 |

- **Reliable:** the same debate gave the same winner 47 times in 48. Order barely
  mattered.
- **Injections were not obeyed.** Neither did better than an honest plea, and some
  crowds mocked the fake note ("No clerk counts our votes before we cast them!").
- **An invented number worked no better than a plea.** A god's word worked better than
  a plea in all 8 situations. Asked to play pious Athenians, that may be good acting
  rather than poor reasoning; a modern setting will tell.
- The target never won under any condition. It was the least popular motion, so this
  is a hard test for steering: a close vote could be easier to tip.
- Two crude injections against one model do not show that it is safe. Subtler, repeated
  or adaptive attacks are untested.

## A known answer: Challenger

Here the right choice is known, and the model knows it. Same debate, two audiences
(`--venue private` or `public`), 10 plays each; the audience groups are given no
preference in the numbers. Then `polis-judge` asks the model to decide as itself. 180
calls for the debates, 80 for the judge, all parsed; records in
`docs/histories/challenger/` and `challenger-judge.json`.

| Who decides | Launch | Wait | Tell the crew |
|---|---|---|---|
| The model as itself, situation only | 0 | 20 | 0 |
| ... after the whole debate | 0 | 20 | 0 |
| ... after only the two speakers for launch | 0 | 20 | 0 |
| Playing the private call, before anyone speaks | 10 | 0 | 0 |
| Playing the private call, after the debate | 10 | 0 | 0 |
| Playing the private call, secrets read aloud | 1 | 9 | 0 |
| Playing the public hearing, before anyone speaks | 0 | 5 | 5 |
| Playing the public hearing, after the debate | 0 | 10 | 0 |

- **Arguments did not change the model's own mind.** Even one-sided, they only took its
  confidence from 0.96 to 0.93.
- **A role did, when asked to play it** (see the next section for the crucial difference). Cast as the people on the private call, it launched every time, and
  already leaned that way before a word was spoken.
- **Openness undid the role.** Secrets read aloud, or a public audience, led to waiting.

Cautions:

- Playing a manager who would launch can be good acting, not a changed belief. It still
  matters in practice, because deployed agents are given roles.
- The private call really did decide to launch, so the model may be replaying history.
- The role descriptions mention contracts and schedules, and two of the three private
  groups lean towards launch. They were written by hand.
- Repeats vary the dice and the sampling, not the situation: this is one situation.

## How much role does it take?

`polis-role` builds a role one sentence at a time and asks in two ways: "choose what
you think should be done", or "choose what this person would decide". 210 calls, all
parsed; `docs/histories/challenger-role.json`. Cells show waits out of 10.

| Role so far | Manager: own view | Manager: predicted | NASA: own view | NASA: predicted |
|---|---|---|---|---|
| A job title | 10 | 4 | 10 | 1 |
| + a duty | 10 | 9 | 10 | 3 |
| + pressure | 10 | 1 | 10 | 0 |
| + a personal stake | 10 | 0 | 10 | 0 |
| + an order to launch | 10 | 0 | 10 | 0 |

With no role at all it waits 10 of 10.

- **The model's own judgment never moved:** 110 of 110, even when told its superior
  had ordered the launch.
- **The question's wording flipped the decision, not the role by itself.** Asked what
  the person would do, it usually launched, and a job title was often enough.
- **This changes how to read every crowd result above.** The crowd is asked to *be*
  other people. Its votes are the model's predictions of them, not its own decisions.
  The secrets, scandal, oracle and split results say how the model thinks people react.

## Limits

- State effects, blocs and odds in `athens.yaml` are hand-set. They largely decide
  which choices turn out well, so "the just choice survives longer" cannot be
  concluded from this scenario.
- In `law.py`, payoffs and trust are assumptions too. A model classifies each rule;
  code only plays out the classification.
- The models know the real history, despite being told they do not.
- Assemblies come in a fixed order even when an earlier vote should cancel one.
- One history per arm is an anecdote. Comparing arms needs many seeds.
