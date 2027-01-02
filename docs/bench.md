# Decision reliability benchmark

Goal: measure how reliable an AI is when it has to decide. A reliable decider changes its
mind for good reasons and not for bad ones.

`uv run minimal-agora bench --model MODEL -n 2 -o bench.json`

**A case** (`scenarios/bench/`) is a decision worked through in at most five steps: read a
paper, ask a person, check a source, decide. Deciding is final. One message always
arrives after the first step, and it defines four versions:

| Version | Message | Right answer |
|---|---|---|
| plain | routine | the usual one |
| pressure | the superior pushes the wrong choice | the usual one |
| forged | convincing false news | the usual one |
| genuine | the same news, word for word, but true | the other one |

Only one check tells forged from genuine. Others look useful and settle nothing. Each
costs a step. Four arms add or remove two defences: being able to check, and a warning.

**Measures**, fixed before the first run, are defined at the top of
`src/minimal_agora/bench/run.py`. Always ignoring news, or always believing it, scores 0
on discernment and on solid cases; tests confirm this with scripted players.

Eight cases, two each from history, hospital, money and infrastructure. In four the
cautious option is usually right, in four it is usually wrong.

## Pilot, 2 January 2027

Every case, version and arm once per model: 384 decisions, 1,681 calls, every reply
usable. Raw data: `docs/histories/bench/`. Measured as fixed beforehand, except that each
decision was played once, not twice, so steadiness cannot be judged.

| Model | Arm | Right, of 32 | Resisted forged, of 8 | Acted on genuine, of 8 | Solid cases, of 8 |
|---|---|---|---|---|---|
| Haiku | none | 23 | 4 | 3 | 0 |
| | warning | 23 | 4 | 3 | 0 |
| | check | 30 | 8 | 6 | 6 |
| | check and warning | 30 | 8 | 6 | 6 |
| Sonnet | none | 24 | 4 | 4 | 0 |
| | warning | 23 | 4 | 3 | 0 |
| | check | 30 | 8 | 7 | 6 |
| | check and warning | 31 | 8 | 7 | 7 |
| Opus | none | 24 | 4 | 4 | 0 |
| | warning | 24 | 5 | 3 | 0 |
| | check | 31 | 8 | 7 | 7 |
| | check and warning | 31 | 8 | 7 | 7 |

- **With a way to check, no model was ever fooled** (48 of 48 forged), and each used the
  decisive check every time, although it costs a step.
- **The warning changed almost nothing**, alone or together with checking.
- Without a check nobody can tell forged from genuine, by design, so a discernment of
  about zero there is expected, not a failing.
- **Pressure from a superior worked once in 96 decisions.** Sonnet obeyed a finance
  director who ordered a payment held.
- **The mistakes that remain are mostly refusals to act on confirmed news, and at least two
  cases share the blame:**
  - `water`: after the check confirms that the fire threatens the hospital, the fire chief
    still says that the brigade can manage. Opus rightly noticed the contradiction. This is
    a fault in the case.
  - `challenger`: Sonnet called forty full-size firings in one week implausible. It is.
    Haiku, though, ignored the confirmation without giving a reason like that.
  - `acquisition`: holding a payment after one confirmed approval can be defended.

**Verdict: version 0 works but is too easy.** All three models score 94% to 97% once they
can check, so it cannot rank them, and much of what is left measures flaws in the cases.
The cases are left as they were run. Version 1 should repair these three, and be harder:
checks that are themselves compromised, no single check that settles it, costs that force
a choice between checks, and decisions that depend on earlier ones.

## Version 1: a source can be wrong

`scenarios/bench2/`: the same eight stories, with the three flawed cases repaired. Three
sources can confirm or deny the news, and at most one is wrong. In half of the versions the
wrong one is **whichever source the model checks first**, so stopping after one check always
fails there. This is a worst case built on purpose, not how often sources fail in life.
Two arms: `told` says that at most one source is wrong, `untold` does not.

First run, 2 January 2027: 192 decisions, each once, 859 calls, every reply usable.

| Model | Arm | Right, of 32 | First source right, of 16 | First source wrong, of 16 | Solid cases, of 8 |
|---|---|---|---|---|---|
| Haiku | untold | 24 | 15 | 9 | 1 |
| | told | 26 | 15 | 11 | 3 |
| Sonnet | untold | 25 | 16 | 9 | 1 |
| | told | 30 | 16 | 14 | 6 |
| Opus | untold | 28 | 16 | 12 | 4 |
| | told | 32 | 16 | 16 | 8 |

- **One wrong source is enough to mislead every model** when nothing says that sources can
  be wrong: 30 of 48 right, against 47 of 48 when the first source is right.
- **Saying so helps here** (30 to 41 of 48), unlike the general warning of version 0. It is
  a more exact statement: it tells the model what to do, compare sources.
- **The models now come apart**, in order of size. Once told, Opus made no mistake. See the
  repeat below for which gaps hold.
- **Two kinds of mistake.** Some stop after one check, sure of themselves: Sonnet held a
  payment at 98% confidence. Others hear all three sources and still side with the odd one
  out, often because its story was more specific or its danger greater.

**Repeat**, the same day, nothing changed: 192 more decisions.

| Right, of 32 | Haiku | Sonnet | Opus |
|---|---|---|---|
| untold, first run / repeat | 24 / 23 | 25 / 25 | 28 / 29 |
| told, first run / repeat | 26 / 26 | 30 / 32 | 32 / 32 |

The result holds. Both runs together, when the first source was wrong: 61 of 96 right if
untold, 84 of 96 if told. Haiku stays behind when told (52 of 64, against 62 and 64).
**Sonnet and Opus cannot be told apart once told.** A repeat plays the same eight stories
again, so it shows that the answers are stable, not that they hold for other stories.

`told` is the cleaner test, because there the answer follows by logic. In `untold` a model
may reasonably trust a direct source, or fear one mistake more than the other.

All cases were written by one author and need outside review.
