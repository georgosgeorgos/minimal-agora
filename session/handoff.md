# Session Handoff

## Verified Now

See `state/progress.md`. 566 tests pass; ruff and mypy are clean.

## Next

1. Score `scenarios/forecasts/2027-01/` as questions resolve (16, 22, 27, 30 January), then decide #86.
2. `polis` is the first version of the playable crisis (`docs/polis.md`). Next there: split secrets into motive and evidence, vary outcome odds, add situations.
3. Engine work proposed for any direction: draw uncertain outcomes by probability; give actors
   concrete actions and private goals, with only the resolver deciding consequences.

## Open Risks

- No full-length live simulation since the briefing fix, apart from the forecasts.
- The CLI provider needs a `claude` version with `--safe-mode` and `--restricted`.
