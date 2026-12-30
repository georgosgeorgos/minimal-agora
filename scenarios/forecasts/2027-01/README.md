# January 2027 forecasts

Recorded 2026-12-30, before any of the questions resolved. Raw numbers are in
`predictions.json`; scenarios come from `build.py`.

| Case | Resolves | One model call (top) | Simulation, plain | Simulation, deadlines |
|---|---|---|---|---|
| 1 Nigeria president | 16 Jan | Tinubu 93% | no result 2/2 | Tinubu 2/2 |
| 2 Bank of Japan | 22 Jan | hold 99% | hold 2/2 | hold 2/2 |
| 3 US Federal Reserve | 27 Jan | hold 79% | hold 2/2 | hold 2/2 |
| 4 Bank of Canada | 27 Jan | hold 75% | hold 2/2 | hold 2/2 |
| 5 German president (control) | 30 Jan | Aigner 99.6% | Aigner 2/2 | Aigner 2/2 |

So far the simulation adds nothing: where it reaches a result, it matches the
single call, and its two runs never disagree. Two runs can only express 0, 50 or
100%, so it will score better or worse than the single call only through that
overconfidence. Estimated cost of these runs: $11.57, plus about $7 on an
earlier run discarded because agents had not been briefed.

The model running these may know less than the facts given here; every case
states them in its description. Case 3 was run twice, the first attempt being
discarded after CLI calls failed.

## Scoring

After each date, score every column with
`minimal_agora.backtest.score_prediction(distribution, actual_outcome)` and add
the results here. Then close or redirect #86.
