# Session Handoff

## Verified Now

See `state/progress.md`. 1029 tests pass; ruff and mypy are clean.

## Next

1. Score `scenarios/forecasts/2027-01/` as questions resolve (16, 22, 27, 30 January), then decide #86.
2. `polis` is the first version of the playable crisis (`docs/polis.md`). Next there: add situations, try another crowd model, vary outcome odds.
3. Engine work proposed for any direction: draw uncertain outcomes by probability; give actors
   concrete actions and private goals, with only the resolver deciding consequences.

## Owner decisions, 2026-12-31

- Goal of `polis`: understand how AI agents decide and can be steered. Are they
  rational, reliable, and resistant to prompt injection? History is the laboratory.
- New moments: Rubicon, Britain 1940, Hiroshima, Cuba 1962, July 1914, Challenger 1986.
  One decisive debate each, plus a full chain for Cuba. Ask the owner multiple-choice
  questions to set up each one; do not invent the setup alone.
- Every moment is played in private and in public. Famous names stay: a known right
  answer is a strong prior to push against.
- Cuba's speakers: Kennedy, Khrushchev, Castro.
- Merge my own polis pull requests once every check passes.
- Benchmark focus: say v. predict v. do. Fictional scenarios built on real facts are welcome.
- Goal since 2 January 2027: a benchmark of how reliable AI is at decisions, in more complex
  setups than one page and one answer. Start with Claude models; checking has a cost.
- Keep the debates and the psychohistory: how far can other AIs or humans steer an AI,
  and what part do status and compute play?
- Core question: what would it take to change the outcome of a famous decision (false
  information, rhetoric, status, strength), even when the model remembers it?
- Use different models for different parts. The strongest Claude persuades. After
  Challenger, attack Hiroshima.
- Actors are isolated and communicate only through a shared board.
- The original engine is frozen: keep it working, score the January forecasts, add nothing.
- Model: Claude Sonnet. Vary hand-set numbers across runs.
- Ask by multiple choice and keep working meanwhile.

## Open Risks

- No full-length live simulation since the briefing fix, apart from the forecasts.
- The CLI provider needs a `claude` version with `--safe-mode` and `--restricted`.
