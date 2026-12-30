# Simulation versus baseline, 2026-12-30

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

## Next

1. Run a longer horizon and check whether outcome flags ever flip.
2. If they do not, decide how outcomes are judged: flag matching, or a model
   reading the final state and narrative.
3. Only then build a case set dated after the model's cutoff.
