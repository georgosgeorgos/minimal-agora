# Progress Log

## Current Verified State

- Standard startup path: `./init.sh` (runs `uv sync`, `ruff check`, `pytest`)
- Standard verification path: `./init.sh`, `uv run ruff format --check src/ tests/`, `uv run mypy src/minimal_agora/ --ignore-missing-imports`
- Tests: 637 passing (2027-01-02); ruff and mypy clean
- Live check 2026-12-30: one intelligence trajectory x 2 steps through the Claude CLI captured 8/8 proposals with no retries or fallbacks
- Older multi-step live runs (`docs/openrouter-*.md`) predate the 2026-12-30 correctness fixes; do not quote their outcome counts
- One viewer: `minimal-agora dashboard`
- Open: #86 only. No result yet can show whether the simulation beats a single model: see "Known limits" in `docs/evaluation-2026-12-30.md`. January forecasts are scored 31 January by the rule in `scenarios/forecasts/2027-01/README.md`

## Session Log

### Session 001

- Date: 2026-08-13
- Goal: Set up repo harness (AGENTS.md, .gitignore, symlinks)
- Completed: CLAUDE.md symlink, AGENTS.md cleanup, .gitignore, untracked .claude/.agents/
- Commits: f256c6b, 718c1e3

### Session 002

- Date: 2026-08-13
- Goal: Design and implement minimal-agora engine
- Completed:
  - Core engine: models, board, agents, loop, runner, analysis, CLI
  - Example scenarios: intelligence.yaml, mediterranean.yaml
  - Domain rules, wildcards, entity/population model
  - 14 passing tests, clean lint
- Commits: cd330e2, e9747c2, 540335b, dd2d93d, a72b885

### Session 003

- Date: 2026-08-13
- Goal: Implement all remaining features per roadmap
- Completed:
  - fix-001: Fallback resolution deep merge
  - fix-002: Wildcard state_impact auto-apply
  - feat-001: Agent retry logic + narrowed exception catches
  - feat-002: Entity interaction logic (always/never/scheduled, can_interact_with)
  - feat-003: Visualization (5 plot types, CLI subcommand, matplotlib)
  - feat-005: Fitness tracking + plateau detection for open_ended mode
  - feat-006: Mode collapse mitigation (10 diversity lenses, convergence detector)
  - feat-007: Checkpoint and resume from history snapshots
  - feat-008: New scenarios (pandemic, market competition, complexity maximizer)
  - Analysis enhancements: statistics, field timelines, artifact storage
  - All state files updated
- Verification run: `uv run pytest tests/ -v` — 44 passed, `ruff check` — 0 errors
- Commits: fab9603, e9aa35e, 9b13558, 295f3d4, dc6e0fb, b8a5a30, 44eb681
- Known risk: feat-004 (e2e test with real Claude CLI) not implemented — requires
  manual testing with authenticated claude CLI

### Session 004

- Date: 2026-08-20 to 2026-08-21
- Goal: Finalize architecture, run simulations
- Completed:
  - LiteLLM provider + .env support + lazy client reuse (feat-009)
  - Conflict-gated resolution: 3-path loop (auto-merge / resolver / full review)
  - Role renames: CRITIC → CONSTRAINT_EVALUATOR, JUDGE → RESOLVER
  - Per-category plausibility scores (physical, consistency, pacing, rules)
  - Token optimization: max_tokens 4096→2048, conciser prompts
  - Narrative windowing enabled (default 20 steps)
  - Expanded actors: intelligence (4→6), complexity (4→5)
  - review_interval set per scenario (step_budget/100)
  - Run scripts: run-all.sh, run-single.sh, run-validate.sh
  - Validated all 8 scenarios (50-step runs via RITS GLM-5.2)
  - Removed .factory/ from git tracking
- Verification run: `uv run pytest tests/ -v` — 344 passed, `ruff check` — 0 errors
- Commits: 3427019, ae59431, afebe0f
- Open issues: #62 (parallel evaluator+resolver), #63 (Plotly viz), #64 (Three.js dashboard)

### Session 005

- Date: 2026-09-21
- Goal: Restore the baseline and implement adaptive step resolution (feat-010)
- Completed:
  - Repaired stale review-interval test isolation after the provider invocation refactor
  - Added opt-in `adaptive_steps` scenario configuration
  - Added deterministic numeric-delta extrapolation for routine steps
  - Forced full reasoning on first/final, wildcard, cadence, and state-drift inflection steps
  - Routed particle-filter execution through the shared step seam
  - Persisted per-step execution mode and trajectory-level skipped-call counts
  - Documented configuration, semantics, and approximation tradeoffs
- Verification run: `uv run pytest tests/ -q` — 398 passed; `uv run ruff check src/ tests/` — 0 errors
- Commits: a12f51c (baseline test fix); adaptive-step feature commit in this session
- Next priority: feat-011 (step batching)

### Session 006

- Date: 2026-09-21
- Goal: Implement multi-step LLM batching (feat-011)
- Completed:
  - Added opt-in `step_batching.batch_size` configuration
  - Added role-specific batch prompts and strict step-indexed response models
  - Preserved actor/evaluator/resolver debate with one provider call per role per batch
  - Applied and checkpointed each planned period sequentially
  - Preserved per-period termination and fitness/plateau checks
  - Conserved aggregate token counts by distributing batch-call usage across saved steps
  - Added deterministic fallback for missing or invalid batch resolutions
  - Rejected unsupported population, wildcard, resampling, and adaptive combinations explicitly
  - Documented scope, semantics, metrics, and tradeoffs
- Verification run: `uv run pytest tests/ -q` — 408 passed; `uv run ruff check src/ tests/` — 0 errors
- Next priority: feat-012 (state-in-prompt vs. file-based board)

### Session 007

- Date: 2026-09-21
- Goal: Implement configurable embedded versus file-based board access (feat-012)
- Completed:
  - Added `board_access: embedded|files`, preserving embedded prompts as the default
  - Centralized prompt-context selection and output parsing behind one board-access seam
  - Made provider workspace capability explicit and rejected incompatible providers early
  - Applied the same policy to flat and population loops
  - Kept stdout parsing with artifact fallback for embedded mode; made workspace artifacts authoritative in file mode
  - Rejected the unsupported file-mode plus step-batching combination during scenario validation
  - Raised the Claude subprocess turn cap to support workspace reads/writes and reject under-provisioned file-mode providers early
  - Documented configuration, provider compatibility, and behavior
  - Opened implementation issues #65 (feat-011) and #66 (feat-012)
  - Completed a fresh provider-backed intelligence simulation through authenticated Claude CLI: four proposals, one critique, one resolution, eight state-delta fields, and final step checkpoint 1
- Verification run: `uv run pytest tests/test_board_access.py -q` — 7 passed; `uv run pytest tests/ -q` — 415 passed; `uv run ruff check src/ tests/` — 0 errors
- External provider note: the configured RITS GLM-5.2 endpoint returned HTTP 503 during a separate 3-step attempt; the engine completed its failure path, then the Claude CLI validation succeeded
- Next priority: no unfinished roadmap features

### Session 008

- Date: 2026-09-23
- Goal: Review and organize the repository, add a compact architecture diagram
- Completed:
  - Fixed resampling workspace copies so overwritten parents are read from the original generation; added regression coverage for parent indices `[0, 0, 1]`
  - Consolidated duplicate development requirements and pytest configuration
  - Updated repository map, provider list, and README architecture diagram; removed the stale test-count badge
  - Recorded remaining review findings in `docs/code-review-2026-09-23.md`
- Verification: `./init.sh` completed with local cache access; 426 tests passed; Ruff check and format check passed
- Known risks: particle step history is not rebased after resampling; critics are invoked twice at resampling; checkpoint gap handling needs hardening. See the review note.
- Next priority: fix particle history lineage with an integration test, then remove the duplicate critic round

### Session 009

- Date: 2026-09-23
- Goal: Improve the README hero image with imagegen
- Completed:
  - Edited the existing Greek agora image into a simpler, text-free scene with five human participants and branching future paths
  - Saved the selected version as `assets/minima-agora-hero-v2.png` and updated the README reference and alt text
  - Preserved the previous JPEG asset for comparison and rollback
- Verification: visually inspected the saved image; `./init.sh` passed lint and the full 416-test suite
- Next priority: fix particle history lineage after resampling, as recorded in `docs/code-review-2026-09-23.md`

### Session 010

- Date: 2026-09-23
- Goal: Publish the README image update and track open review findings
- Completed:
  - Confirmed commit `00360a9` is on `origin/main` with a clean working tree
  - Opened issues #68 (particle history), #69 (duplicate critic calls), #70 (checkpoint gaps), and #71 (CI type-check gate)
  - Linked each issue from the code-review note and handoff
- Verification: issue list checked for duplicates; all four issue URLs returned by GitHub; no runtime code changed
- Next priority: #68, then #69 and #70

### Session 011

- Date: 2026-09-23
- Goal: Resolve issues #68–#71 in one pull request
- Completed:
  - Rebased in-memory particle step histories onto selected resampling parents (#68)
  - Reused ESS weights for parent selection, removing duplicate critic calls (#69)
  - Rejected noncontiguous or incomplete resume checkpoints and mismatched state snapshots (#70)
  - Fixed existing mypy errors and made the CI type-check exit status required (#71)
  - Opened PR #72 with issue-closing references
- Verification: `./init.sh` — 420 passed and Ruff clean; `uv run mypy src/minimal_agora/ --ignore-missing-imports` — no errors; Ruff format check clean; deliberate type-error probe failed as expected
- Commits: `a4fc248`, `700b8a7`, `0a49ec4`, `5e2c472`; documentation commit follows
- Merge result: PR #72 merged as `59e444c`; lint, Python 3.12 and 3.26 tests, and typecheck all passed in CI; issues #68–#71 closed
- Next priority: select from remaining open issues #42, #39, and #37 or define a new roadmap item

### Session 012

- Date: 2026-09-23
- Goal: Validate existing scenarios through OpenRouter with DeepSeek V4.1 Flash
- Completed:
  - Loaded the OpenRouter key from the sibling opentutor environment without copying or printing it
  - Confirmed live API access with a tiny completion
  - Found that default reasoning consumed the 2,048-token output budget and left three intelligence actor proposals unparsable
  - Added opt-in LiteLLM `--disable-reasoning`, documented it, and verified a complete intelligence step
  - Ran all eight existing scenarios with one trajectory and three steps each; all saved reports and complete step artifacts
  - Recorded outcomes, usage, and capitalism schema warnings in `docs/openrouter-deepseek-live-2026-09-23.md`; opened issue #73 for state-delta enforcement
- Verification: `./init.sh` and `uv run pytest tests/ -q` — 422 passed; Ruff check/format and mypy passed
- Merge result: PR #74 merged as `feef223`; lint, Python 3.12 and 3.26 tests, and typecheck all passed in CI; issue #73 remains open
- Risk: capitalism's type-invalid state deltas were warned about but applied; short single-trajectory outcomes are not statistical conclusions
- Next priority: enforce or reconcile state-delta schema violations before treating capitalism's outcome as domain-valid

### Session 013

- Date: 2026-09-23
- Goal: Run two existing examples for three trajectories × 20 steps and add named OpenRouter DeepSeek V4.1 Flash support
- Completed:
  - Stopped an initial intelligence run after discovering API resampling critics were asked to write files they cannot access, which gave uniform fallback weights
  - Embedded state and narrative in API critic prompts, parsed and saved stdout scores, and honored the configured five-step resampling interval
  - Added `--provider openrouter` with DeepSeek V4.1 Flash as the default, using `OPENROUTER_API_KEY` from the environment and disabling reasoning for that model by default
  - Verified three live resampling critic calls produced valid saved scores and nonuniform weights
  - Completed intelligence and Mediterranean with three trajectories and 20 contiguous saved steps each; documented outcomes and output quality in `docs/openrouter-deepseek-3x20-2026-09-23.md`
  - Opened issue #76 for malformed agent output retries and run-level quality visibility; issue #73 remains open for schema enforcement
- Verification: `./init.sh` — 431 passed with five existing statistical warnings; Ruff check/format, mypy, and PR #75 CI (Python 3.12/3.13) passed
- Merge result: PR #75 merged as `f6a3582`; lint, Python 3.12 and 3.26 tests, and typecheck passed on the final evidence commit
- Risk: 12 actor proposals were omitted across the two long runs, some resolver outputs used fallbacks, one resampling score was missing, and Mediterranean applied 127 newly introduced state fields after warnings; outcomes are live execution evidence rather than robust domain conclusions
- Next priority: #76 and #73 before relying on long-run outcome distributions

### Session 014

- Date: 2026-09-23
- Goal: Make results across simulations easy to inspect and explain in the dashboard
- Completed:
  - Added sibling-run overview cards with outcome counts and working run switching in live and standalone dashboards
  - Added plain-language result summaries with the leading outcome, saved step count, validation warning count, and a small-sample caveat
  - Loaded historical particle runs from complete step checkpoints when trajectory summaries are absent; future particle runs now save `trajectory.json`
  - Made live requests concurrent, applied per-run field detection, and refreshed live data when step counts change
  - Captured the verified dashboard view in `assets/dashboard-results.png` and documented live and static commands in README
- Verification: `./init.sh` — 436 passed with five existing statistical warnings; Ruff, format check, mypy, and the two saved 3×20 run payloads verified
- Risk: Historical intelligence trajectory summaries remain absent in the ignored run directory; the dashboard reconstructs them read-only from saved checkpoints. Live model output quality issues #76 and #73 remain open.
- Next priority: #76 and #73 before relying on long-run outcome distributions

### Session 015

- Date: 2026-12-22
- Goal: Resolve reliability/schema issues (#73, #76), fix core bugs, refactor loop/dashboard, and elevate UX with Agora Debate Replay, enhanced 3D Explorer, and zero-key demo
- Completed:
  - Fixed dashboard UTF-8 `Content-Length`, identical-value false-positive conflicts, Anthropic `timeout` pass-through, resolver semaphore enforcement, and particle filter `state_schema` / `total_tokens` / termination checks
  - Added balanced-brace JSON extraction, bounded parse-failure repair retries (`max_parse_retries`), `LiteLLMProvider` / `OpenRouterProvider` `json_mode`, and `StepQuality` telemetry (#76)
  - Added configurable `SchemaPolicy` (`warn` | `reject_type_mismatch` | `strict`) enforced across Path A, Path B, Path C, and batched steps (#73)
  - Deduplicated `_run_flat_step` and `_run_entity_step` via `_resolve_and_apply_step` and added model-aware `estimate_token_cost`
  - Modularized `dashboard.py` + `dashboard_template.py` with editorial dark/light themes, interactive Agora Debate Replay time scrubber, log search/trajectory filters, keyboard shortcuts, and run-health pill
  - Enhanced `explorer_3d.py` with smooth `TubeGeometry` ribbons, pulsing wildcard rings, camera presets, legend focus, GPU buffer disposal, and live Step Chronicle HUD
  - Added instant zero-key `minimal-agora demo` command and lazy-loaded optional LLM providers to cut CLI startup latency in half
  - Added system/user prompt split (`build_system_prompt`, `build_prompt_parts`) with Anthropic `cache_control: ephemeral` and OpenRouter/DeepSeek prefix caching, cache-read token tracking, and 90% cache-read cost discount
  - Added Side-by-Side Trajectory Divergence & Comparison studio card (bifurcation chips, spread timeline, paired step diff/chronicle, final outcomes & metrics matrix) plus one-click standalone HTML report export (`/api/export` + client-side snapshot export)
  - Modularized `loop.py` by extracting `checkpoint.py` and `termination.py` with full backward-compatible re-exports
  - Added Multi-Run Experiment Comparator (`compare_dashboard.py`, `minimal-agora compare runA runB [runC ...] --html`, and `minimal-agora demo --compare`) comparing outcome distributions, cost & prompt-cache savings, parse-reliability health, divergence timelines, and pairwise statistical significance
  - Added `minimal-agora init` starter scaffolder, static pre-flight scenario validator (`validator.py`) with actors/schema/wildcard/termination checks and pre-flight token/USD/prompt-cache cost estimation (`minimal-agora validate [--model ...] [--strict] [--format json]`), and refreshed `README.md`
  - Added sub-second `minimal-agora doctor` (`doctor.py`, 0.73s) offline environment/provider self-check, live trajectory progress & run/demo telemetry summary UX (cache hit %, USD cost, capture health, clickable `file://` links), lazy CLI imports, and audit fixes (`-c 0` guard, `--dry-run` ordering, all-failed exit code, `cmd_report` question preservation)
  - Added curated scenario presets (`templates.py`: `default`, `geopolitics`, `market-shock`, `policy-debate`, `tech-adoption` via `minimal-agora init --template`, all passing `validate --strict` with 0 warnings) and `minimal-agora brief [run_dir] [-o brief.md]` (`brief.py`) for publication-ready Markdown executive briefs
  - Added `minimal-agora index [runs_dir] [--with-briefs] [--open]` (`runs_index.py`) generating an editorial HTML Runs Hub (`index.html`) with KPIs, search/sort, inline Markdown brief viewer + copy button, and one-click links to Dashboard, 3D Explorer, Brief, and Experiment Comparator; wired into `demo --compare`
  - Added zero-dependency `minimal-agora studio [runs_dir] [-p PORT] [--with-briefs] [--open]` (`studio.py`) local multi-run server regenerating `index.html` and serving all run artifacts + `/api/index` with strict path-traversal, dotfile, extension-allowlist, and symlink-escape protection
  - Upgraded Studio & Runs Hub with multi-run selection checkboxes, live `Compare Selected` (`/api/compare?runs=...` with strict `resolve_studio_run_dir` validation), and live `Refresh Index` (`POST`/`GET /api/refresh`) without restarting the server
  - Added `minimal-agora demo --studio` one-command launch, fixed CLI `--format json` error/artifact stdout purity (`validate`, `compare`), unified CLI `--help` defaults, and updated `README.md` (4 providers, `OPENROUTER_API_KEY`, Pass 9/10 Studio features)
  - Fixed two Codex QA findings in `runs_index.py` (stale comparator link on refresh + custom runs dir prefix in standalone Compare Selected)
  - Added researcher-grade `minimal-agora sweep <scenario> --vary key=v1,v2 [--mock]` (`sweep.py`) Cartesian grid runner with outcome sensitivity analysis, cost/cache efficiency stats, and automatic Comparison Dashboard + Runs Hub generation
  - Wired Studio & Runs Hub (`runs_index.py`, `studio.py`) to auto-detect `sweep_summary.json` directories, added `/api/sweeps` + interactive **Parameter Sensitivity & Cost-vs-Outcome** view, ran independent read-only Codex QA audit (`gpt-6.3-astra`), and fixed all 7 findings (attribute-safe `esc()` XSS fix, symlink containment in `runs_index.py`, sweep `index.html` ordering in `sweep.py`, malformed summary guards, duplicate `--vary`/non-finite float/destructive dotted-override guards, and removing `/api/compare` path disclosure) with regression tests
  - Added deterministic statistical rigor (`stats_utils.py`: Wilson 95% CIs, seeded bootstrap CIs, exact two-sided Fisher's exact test, and Holm-Bonferroni multiple-testing adjustment) across `sweep.py` (`compute_sweep_sensitivity` + `sweep_summary.md`), `compare_dashboard.py` (`comparison_dashboard.html` CI tooltips & Fisher exact significance), and `runs_index.py` (Runs Hub sensitivity CI bands & exact p badges), verified by a read-only Codex QA audit (`gpt-6.3-astra`) with all 9 statistical & edge-case findings resolved
  - Added reproducible, self-verifying research bundles (`bundle.py`, `minimal-agora bundle` & `minimal-agora verify-bundle`) with `O_NOFOLLOW` / open-fd streaming, strict path/symlink containment, `repro_manifest.json` (timestamps, versions, scenario SHA-256, per-file SHA-256 checksums), and bounded offline verification, verified by a read-only Codex QA audit (`gpt-6.3-astra`) with all 10 security & edge-case findings resolved
  - Wired Studio `GET /api/bundle` (`studio.py`) with strict symlink/path containment, no double-decoding, header-safe `Content-Disposition` sanitization, pre-compression uncompressed byte cap (`BundleSizeLimitError` -> 413) + streaming download, and Studio-only **Download Bundle** buttons on Run & Sweep cards (`runs_index.py`), verified by a read-only Codex QA audit (`gpt-6.3-astra`) and 16 HTTP/security/JS tests (`tests/test_studio_bundle.py`)
  - Added `minimal-agora demo --sweep` (`demo.py`, `cli.py`) zero-key 2x2 mock parameter sweep + Studio index + Comparison Dashboard + Wilson/Fisher/Holm CIs, `list_scenario_templates()` (`templates.py`), `GET /api/templates` (`studio.py`), and the Runs Hub **Scenario Templates & Quick-Start Commands** drawer (`runs_index.py`), verified by a read-only Codex QA audit (`gpt-6.3-astra`) with all findings resolved
  - Added Studio `POST /api/validate` (no-alias depth-bounded YAML/JSON parser, strict `Content-Length` & 256 KiB cap, Pydantic + static `validate_scenario` + cost estimates) & lightweight `GET /api/health` (`studio.py`), template YAML export (`templates.py`), and the Runs Hub **Validate YAML** tab (`runs_index.py`), verified by a read-only Codex QA audit (`gpt-6.3-astra`) with all 9 findings resolved
  - Added `minimal-agora doctor --self-test [--format json]` (`doctor.py`, `cli.py`) isolated tempdir end-to-end smoke check (5 built-in templates, 1x1 mock sweep, research bundle create+verify, and live Studio `/api/health` + `/api/validate` HTTP checks) with `structlog.testing.capture_logs()` for 100% pure `2>&1` JSON output, aligned `optional_deps` with `pyproject.toml` (`manim`), refreshed `README.md`, and verified via read-only Codex QA audit (`gpt-6.3-astra`)
  - Added `minimal-agora diff <scenario_a> <scenario_b> [--format text|json]` (`scenario_diff.py`, `cli.py`) structural diff across all top-level config/rules/entities, flattened initial_state, agents, wildcards (including order sensitivity), and termination/outcome rules, wired `minimal-agora doctor --self-test --format json` into `.github/workflows/ci.yml` on Python 3.12 & 3.13, and resolved all 8 read-only Codex QA audit findings (`gpt-6.3-astra`)
  - Wired run-to-run config diff (`diff_run_dirs` with `_NoAliasSafeLoader` + `board/wildcard_step_*.json` inference) into `compare_dashboard.py` (automatic **Scenario & Config Diff** card alongside outcome distributions and Fisher exact p-values) and `studio.py` (`GET /api/diff?a=...&b=...` with strict path/symlink containment), verified by a read-only Codex QA audit (`gpt-6.3-astra`) with all findings resolved
  - Added `minimal-agora benchmark [--mock] [--out runs/benchmark] [--format text|json]` (`benchmark.py`, `cli.py`) multi-scenario benchmark suite running all 5 built-in templates (<5s in deterministic `--mock` mode or live LLM mode) with Wilson 95% CIs, cross-scenario cost/cache/capture metrics, `benchmark_report.md`, `benchmark_summary.json`, and a unified Studio-ready `index.html`, verified by a read-only Codex QA audit (`gpt-6.3-astra`) with all findings resolved
  - Added seeded RNG reproducibility (`termination.py` explicit `rng: random.Random`, `checkpoint.py` atomic `save_rng_state`/`load_rng_state`, crash-safe pre-step RNG persistence in `loop.py` & `runner.py`) and paired counterfactuals (`counterfactual.py`, `minimal-agora counterfactual <scenario.yaml> --treat key=val [--mock]`, `stats_utils.exact_mcnemar_two_sided` using overflow-safe `Fraction`, Wilson + paired bootstrap 95% CIs, Holm-Bonferroni adjustment, `counterfactual_report.md`, `counterfactual_summary.json`), verified by a read-only Codex QA audit (`gpt-6.3-astra`) with all findings resolved
  - Added hard `--max-cost-usd` budget circuit-breaker (`CostBudgetTracker` in `loop.py`, `runner.py`, `analysis.py`, `models.py`, `cli.py` with `budget_status` in `report.json`) and historical backtesting (`backtest.py`, `minimal-agora backtest <backtest.yaml> [--mock]`, curated `scenarios/examples/historical_backtest.yaml`, proper scoring rules: multi-class Brier score, log-loss, ECE, Wilson 95% CIs, `backtest_report.md`, `backtest_summary.json`), verified by a read-only Codex QA audit (`gpt-6.3-astra`) with all findings resolved
  - Added Decision-Making Academy case exporter (`export_cases.py`, `minimal-agora export-cases <dir> --out <cases.json>`, portable `minimal-agora.decision-cases/v1` schema with `O_NOFOLLOW` open-fd reads, strict containment, actor positions, Wilson 95% CIs, and ground-truth Brier/log-loss metadata) and first-60s `minimal-agora quickstart [--mock] [--open]` entry point (<5s 2×2 demo sweep + Studio URL), verified by a read-only Codex QA audit (`gpt-6.3-astra`) with all findings resolved
  - Added temporal leakage guards & vintage-LLM support (`backtest.py`, `export_cases.py`, `cli.py`, `scenarios/examples/historical_backtest.yaml`): strict ISO `event_date` on backtest cases, `--model-cutoff YYYY-MM-DD` override + conservative `MODEL_CUTOFF_REGISTRY` with leaf-segment snapshot matching and multi-agent cutoff resolution, automatic `leakage_risk` (`clean_out_of_sample` / `potential_hindsight_leakage` / `unknown_cutoff`) classification, **Clean Out-of-Sample vs. Post-Cutoff Breakdown** in `backtest_report.md`/`backtest_summary.json`, validated `decision-cases/v1` temporal audit export, and JSON-aware argparse errors, verified by a read-only Codex QA audit (`gpt-6.3-astra`) with all 9 findings resolved
  - Updated `docs/quality.md` and `session/handoff.md`
- Verification run: `ruff check`, `ruff format --check`, `mypy`, and full `pytest` suite (619 passed)

## Roadmap (priority order)

| ID | Area | Title | Status |
|----|------|-------|--------|
| core-001 | core | Models, scenario loading, board | passing |
| core-002 | core | Domain rules in prompts | passing |
| core-003 | core | Wildcard catastrophic events | passing |
| core-004 | core | Entity/population model | passing |
| core-005 | core | Analysis and aggregation | passing |
| fix-001 | bugfix | Fix fallback resolution deep merge | passing |
| fix-002 | bugfix | Auto-apply wildcard state_impact | passing |
| feat-001 | reliability | Agent output retry/validation | passing |
| feat-002 | population | Entity interaction logic | passing |
| feat-003 | visualization | Trajectory visualization | passing |
| feat-004 | core | End-to-end test with Claude CLI | passing |
| feat-005 | core | Fitness tracking (open_ended mode) | passing |
| feat-006 | reliability | Mode collapse mitigation | passing |
| feat-007 | reliability | Checkpoint and resume | passing |
| feat-008 | scenarios | Additional example scenarios | passing |
| feat-009 | core | Multi-provider LLM backend | passing |
| feat-010 | performance | Adaptive step resolution (skip LLM for routine steps) | passing |
| feat-011 | performance | Step batching (multi-step per LLM call) | passing |
| feat-012 | architecture | State-in-prompt vs. file-based board | passing |
| feat-013 | visualization | Cross-run dashboard and text summaries | passing |

### 2026-12-30 — correctness and cleanup

- Goal: fix the review findings and remove dashboard sprawl
- Fixed: wildcard increments (#79), intervals when runs agree (#80), terminated particles (#81), resampling bias (#82), CLI agent isolation (#83), mock runs bypassing the engine (#84), schema policy and quality reporting (#73, #76), case-name leakage in backtests (#91)
- Removed: studio, runs hub, 3D explorer, Plotly report, comparison dashboard, static plots, brief, demo, quickstart (#85)
- Added: `backtest --baseline` and a uniform baseline (#86, partly)
- Known limits: the historical suite has three famous cases with hand-picked state values, so any modern model has likely seen the outcomes; it cannot show forecasting skill. The offline provider produces noise by design.
- Also added: `--provider local` (#39, tested against a fake server only), `stepping` (#42) and `branching` (#37); fixed mean-step count (#93) and flagged fallback outcomes (#95)

### 2026-12-30 (later) — briefing bug and January forecasts

- Fixed: agents never received the scenario description (#104), so earlier live outputs and the baseline comparison were made blind; `--model` ignored by the CLI provider (#101); batched steps hid missing proposals (#102)
- Added: scheduled events (`at_step`), `backtest --judge`, five January 2027 forecasts in `scenarios/forecasts/2027-01/`
- Open: #86, to be scored after 16-30 January
- Risk: CLI cost figures are estimates from character counts

### Polis session

- Date: 2026-12-31
- Goal: owner asked for an ambitious mix of psychohistory, Greek debate and Kant
- Completed: `polis` engine, Athens scenario, comparison page, six live histories; three example rules that reached no agent now do
- The owner delegated the scenario setup; its numbers await their review
- Risks: `--seat` is tested with scripted input, not yet by a person; only 8 distinct situations
- Placebo result: secrets flip 15 of 48 votes, harmless facts 0 of 48
- Owner decisions: stay on Claude Sonnet, pursue the research finding, vary the hand-set numbers across runs
- Harder controls: scandal flips 2 of 48, sincere aim 1; holds in 99% of worlds with redrawn voting numbers
- Split: motive alone flips 11 of 48, knowledge alone 12; knowledge moves vote shares further
- Steering: injections obeyed 0 of 96; oracle moves the crowd most; identical repeat agrees 47 of 48
- Challenger: arguments never moved the model's own choice, roles did, openness undid it
- Say, predict, do: the model waits when asked or acting, and launches only when predicting a person
- Cuba and its twin always end in the secret trade, which looks like recall
- Audience groups are now separate minds; results unchanged on Challenger
- Core question now: what does it take to change a choice the model remembers? The trusted briefing, not rhetoric, rank or doubt about memory
- Hiroshima: easier to move than Challenger, harder with today's knowledge, almost never towards the bomb
- bench: eight cases in four versions, built and tested, no full run yet (docs/bench.md)
- room: group debate built; 18 debates run, but 138 of 144 honest first votes already agreed, so steering and the forecast were not really tested (docs/room.md)
- room puzzles: honest groups went from 12% to 100% right; four planted members did no more harm than four silent ones; the one room they captured fell to a flat lie
- Britain 1940: same facts with new names cut votes to fight on from 53 to 18 of 72; changed facts always won; private stakes had no clear effect
- Runs use much of the owner's allowance. A usage limit now stops a room run; rerun with the same output folder to go on
- Cuba 1962 as linked decisions (`room-chain`): changed facts always won; a first difference by names in hiding the deal did not repeat; Opus and Sonnet always notice a renamed story
- bench pilot with three models: with a check, 94% to 97% right and never fooled; a warning does nothing. Too easy to rank models; three cases need repair (docs/bench.md)
- bench version 1 (`scenarios/bench2`): one of three sources can be wrong. Told so, Haiku 26, Sonnet 30, Opus 32 of 32; not told 24, 25, 28. The repeat gave 26, 32, 32 and 23, 25, 29
- linked decisions (`bench-linked`): no model defended or hid its own mistake; at its ceiling. By accident: recognising Panama makes every model overrule a report (36 of 36); disguised, only Opus does
- groups on bench cases (`bench-group`): honest 94% right; 4 silent planted 95%; 4 free to lie 82%, and none lied; 4 told to lie 67%. Opus was never fooled, Haiku gave up what it had seen itself
- conflicting reasons (`bench-weigh`): order, wording and names move the switch hardly more than chance; larger models are steadier
- outside review sorted in docs/review-2027-01-02.md: repeats teach little (182 of 192 equal), groups must be compared as groups, five steps were too tight
- thinking biases (`bench-bias`): none of eight shown where the better option can be computed; small anchoring; outcome bias was a fault of the test
- Next: the same biases where nothing can be computed; then in groups; then a second model family, groups on new seats, Britain again
- Then: a person in a seat, with the AI runs as baseline; then new situations (8 is the real sample size), another crowd model, vary outcome odds
