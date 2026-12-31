# January 2027 forecasts

Recorded 2026-12-30, before any of the questions resolved. Raw numbers are in
`predictions.json`; scenarios come from `build.py`.

| Case | Resolves | Single model, 3-call average (top) | Simulation, plain | Simulation, deadlines |
|---|---|---|---|---|
| 1 Nigeria president | 16 Jan | Tinubu 93% | no result 2/2 | Tinubu 2/2 |
| 2 Bank of Japan | 22 Jan | hold 99% | hold 2/2 | hold 2/2 |
| 3 US Federal Reserve | 27 Jan | hold 79% | hold 2/2 | hold 2/2 |
| 4 Bank of Canada | 27 Jan | hold 75% | hold 2/2 | hold 2/2 |
| 5 German president (control) | 30 Jan | Aigner 99.6% | Aigner 2/2 | Aigner 2/2 |

So far the simulation shows no added value: where it reaches a result, it picks
the single model's favourite, and its two runs never disagree. Two runs can only
express 0, 50 or 100%. The plain arm's "no result" for Nigeria is a different
pick, and is also what a run that did nothing would record.

The arms did not get the same information: only the single model was given the
outcome question and class list; only the simulation was given the step horizon,
and the deadline arm the schedule. The model and commit used were not recorded. Estimated cost of these runs: $11.57, plus about $7 on an
earlier run discarded because agents had not been briefed.

The model running these may know less than the facts given here; every case
states them in its description. Case 3 was run twice, the first attempt being
discarded after CLI calls failed.

## Scoring

Rule fixed on 2026-12-31, before any question resolved:

- The comparison is the mean Brier score over the five cases, per column. Lower
  is better; equal to two decimals counts as a tie. Also report it without case 5.
- Log loss is not used for the comparison, as a 0% forecast makes it depend on
  the clipping constant.
- Each question is judged as worded on its date. For Nigeria, if no winner is
  declared by 31 January, the outcome is `other_or_no_result`.

After each date, score every column with
`minimal_agora.backtest.score_prediction(distribution, actual_outcome)` and add
the results here. Then close or redirect #86.
