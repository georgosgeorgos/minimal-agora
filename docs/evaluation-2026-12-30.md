# Simulation versus baseline, 2026-12-30

> **Correction, same day:** agents in these runs never received the scenario
> description (only the one-call baseline did), so the comparison below was not
> fair and its conclusions about agent behaviour do not stand. The historical
> cases also use generic templates that do not name the event.

First real-model run of `backtest --baseline` through the Claude CLI:

```bash
uv run minimal-agora backtest scenarios/examples/historical_backtest.yaml \
  --baseline -n 3 --steps 4 -c 3 --max-cost-usd 4
```

Estimated cost $1.02. All 108 expected proposals were captured, with no retries
or fallback resolutions.

## Scores (mean Brier, lower is better)

| Predictor | Brier |
|---|---:|
| Uniform guess | 0.67 |
| One model call | 0.80 |
| Simulation | 1.33 |

| Case | Truth | Simulation | P(truth), one call |
|---|---|---|---:|
| Cuban missile de-escalation | diplomatic treaty | frozen standoff 3/3 | 0.21 |
| 2008 liquidity contagion | prolonged volatility | prolonged volatility 3/3 | 0.51 |
| Open web diffusion | dominant standard | niche stagnation 3/3 | 0.22 |

## What this does and does not show

- In every case the simulation's answer was the class its starting state already
  falls into. No run set an outcome flag, so the unconditional class won. The one
  hit is that default.
- Four steps may be too few for any flag to flip. This run cannot tell a short
  horizon apart from agents that avoid decisive changes.
- All three trajectories agreed in every case, so extra trajectories added
  nothing here.
- Three cases, famous events and hand-picked starting values: this is not
  evidence about forecasting skill in either direction.

## Longer horizon: 16 steps

Same command with `--steps 16 --max-cost-usd 6`. Estimated cost $6.18: the cap
is checked between steps, so it was overshot, and two trajectories stopped early
(13 and 14 steps).

| Predictor | Brier |
|---|---:|
| Uniform guess | 0.67 |
| One model call | 0.78 |
| Simulation | 1.33 |

- Cuban and 2008 cases: still the fallback class in 3/3 runs.
- Open web: adoption passed 50%, so 3/3 reached `mainstream traction`, a real
  change of class but still not the true `dominant standard`.
- No run set any outcome flag. In the two trajectories read, the narratives match
  the flags: agents make small, hedged moves and never reach a decisive event.
  This is not a plumbing fault.

## Judging by model instead of flags

`backtest --judge` has a model read each run's narrative and final state. Applied
to the nine saved 16-step runs, it agreed with the flags in eight (the exception:
one 2008 run judged `soft landing`). Mean Brier 1.41 against 1.33 for flags.
So flag matching is not what holds the score down: the runs do not contain the
decisive events. The judge stays off by default.

## Next

1. Find why agents avoid decisive moves, for example the pacing and plausibility
   instructions in the prompts, or the lack of any deadline or forcing event.
   Changing this changes what the simulation measures: the owner's call.
2. Then build a case set dated after the model's cutoff and rerun.

## Rerun with briefed agents

Same three cases, `--baseline --judge -n 3 --steps 4`, estimated $1.15.

| Arm | Brier (lower is better) |
|---|---|
| Simulation | 1.33 |
| Simulation, judged by a model | 1.33 |
| One model call | 0.77 |
| Uniform guess | 0.67 |

Briefing the agents changed nothing at this length: all nine runs still met no
outcome condition and took the fallback class, which was right in one case of
three. The cases still use generic templates, so this is a weak test.

## Known limits (review of 2026-12-31)

A separate read-only review found that no result here or in the January
forecasts can yet show whether the simulation beats a single model:

- Earlier sections were run without briefing the agents. Their conclusions about
  why the simulation fails, and the proposed next steps resting on them, are
  withdrawn.
- The historical set is still three cases on generic templates, with hand-set
  starting values, for events long before any current model's cutoff.
- The single model and the simulation receive different information.
- A run where nothing happens, or one halted by the budget, is scored as a
  forecast of the fallback class.
- Baseline and judge calls are not counted in the cost, and costs are estimates.
- The judge sees the final state, flags included, so it is not independent.
