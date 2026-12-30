# Session Handoff

## Verified Now

See `state/progress.md` (2026-12-30). 532 tests pass; ruff and mypy are clean.

## Next

1. #86: build a set of backtest cases dated after the model's cutoff, then run
   `minimal-agora backtest <suite> --baseline` with a real model. If the
   simulation does not beat the single-model baseline, revisit the design.
2. #42, #39, #37 are unstarted feature requests.

## Open Risks

- No full-length live simulation has been run since the correctness fixes.
- The CLI provider needs a `claude` version with `--safe-mode` and `--restricted`.
