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

The secrets result has a rival explanation: the crowd model is told to revise after
a revelation, which may itself invite change. A control that reads out a harmless
fact is needed. See the limits below before drawing any conclusion.

## Limits

- State effects, blocs and odds in `athens.yaml` are hand-set. They largely decide
  which choices turn out well, so "the just choice survives longer" cannot be
  concluded from this scenario.
- In `law.py`, payoffs and trust are assumptions too. A model classifies each rule;
  code only plays out the classification.
- The models know the real history, despite being told they do not.
- Assemblies come in a fixed order even when an earlier vote should cancel one.
- One history per arm is an anecdote. Comparing arms needs many seeds.
