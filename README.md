# minimal-agora

<p align="center">
  <img src="assets/minima-agora-hero-v2.png" alt="Scholars debate possible futures around a glowing table in a Greek agora" width="800">
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License: MIT"></a>
  <img src="https://img.shields.io/badge/python-3.12%2B-blue.svg" alt="Python 3.12+">
  <img src="https://img.shields.io/badge/tests-pytest-brightgreen.svg" alt="Tests: pytest">
  <img src="https://img.shields.io/badge/lint-ruff-orange.svg" alt="Lint: ruff">
  <img src="https://img.shields.io/badge/scenarios-8%20validated-purple.svg" alt="Scenarios: 8 validated">
</p>

A world simulation engine where LLM agents debate and interact to explore
counterfactual hypotheses and population dynamics.

---

## Why

History happened once. We can't rerun the Peloponnesian War or the Cold War
to see what would have changed. minimal-agora treats historical and
scientific questions as Monte Carlo problems: run the same scenario hundreds
of times with stochastic shocks and independent agent reasoning, then
aggregate outcomes into statistical answers.

The core idea is **structured disagreement**. Each simulation step forces
multiple agents — with different perspectives and domain expertise — to
propose what happens next. A conflict-gated resolution system merges
consistent proposals automatically and invokes a resolver only when actors
disagree. Whether this forecasts better than a single prompt is unproven; early
tests do not show that it does ([evaluation](docs/evaluation-2026-12-30.md)).

Agents are stateless. They share context through a filesystem board
(state, narrative, proposals). No fine-tuning, no memory, no agent
frameworks — just prompts, roles, and domain rules.

---

## Polis: psychohistory in the agora

A second engine, built for drama rather than prediction. Code forecasts the crowd;
language models play scheming orators who try to break the forecast; and each
motion faces Kant's question: what if everyone did it?

```bash
uv run minimal-agora polis scenarios/polis/athens.yaml --silent       # free, no model
uv run minimal-agora polis scenarios/polis/athens.yaml --seat Nicias  # take a seat
```

See [docs/polis.md](docs/polis.md).

---

## Installation

```bash
git clone https://github.com/georgosgeorgos/minimal-agora.git
cd minimal-agora
uv sync --group dev
uv run pytest tests/ -v
```

**Requirements:** Python 3.12+, [uv](https://docs.astral.sh/uv/)

---

## Provider Setup

minimal-agora supports four LLM backends. Pick one:

### Anthropic API (recommended)

```bash
cp .env.example .env
# Edit .env: set ANTHROPIC_API_KEY=sk-ant-...

uv run minimal-agora run scenarios/examples/pandemic.yaml -n 3 --steps 10 \
  --provider anthropic
```

Works with any Anthropic-compatible endpoint (including LiteLLM proxies).
Set `ANTHROPIC_BASE_URL` in `.env` for custom endpoints.

### OpenRouter (DeepSeek V4.1 Flash default)

Install the LiteLLM extra and set `OPENROUTER_API_KEY` in `.env` or the process
environment. The key is read from the environment and does not need a CLI flag.

```bash
uv pip install 'minimal-agora[litellm]'
uv run minimal-agora run scenarios/examples/intelligence.yaml \
  -n 3 --steps 20 --provider openrouter
```

`--provider openrouter` defaults to `deepseek/deepseek-v4.1-flash` and disables
reasoning for that model so agent JSON fits the default output limit. Use
`--model <OpenRouter model slug>` to select another model. Model slugs may be
passed with or without LiteLLM's `openrouter/` prefix.

### LiteLLM (multi-provider)

```bash
uv pip install 'minimal-agora[litellm]'

uv run minimal-agora run scenarios/examples/pandemic.yaml -n 3 --steps 10 \
  --provider litellm --model openai/gpt-4o --api-key sk-...
```

Supports 100+ providers via [LiteLLM](https://docs.litellm.ai/docs/providers).
For reasoning-capable models that spend the output budget on hidden reasoning,
pass `--disable-reasoning` with `--provider litellm`. For example:

```bash
uv run minimal-agora run scenarios/examples/intelligence.yaml \
  -n 1 --steps 3 --provider litellm \
  --model openrouter/deepseek/deepseek-v4.1-flash --disable-reasoning
```

### Local models (Ollama, vLLM, llama.cpp)

Any OpenAI-compatible server works, with no extra dependencies. Ollama's address
is the default; point `--api-base` elsewhere for vLLM (`:8000/v1`) or llama.cpp
(`:8080/v1`).

```bash
uv run minimal-agora run scenarios/examples/pandemic.yaml -n 3 --steps 10 \
  --provider local --model llama3.1 --json-mode
```

### Claude CLI subprocess (default)

```bash
# Requires Claude Code CLI installed and authenticated
# Agents run isolated: no CLAUDE.md, plugins or MCP servers, and no tools
# (board_access: files allows Read/Write/Glob inside the run directory only).
# Needs a CLI version with --safe-mode and --restricted (checked with 2.1.358).
uv run minimal-agora run scenarios/examples/pandemic.yaml -n 3 --steps 10
```

### Environment variables

All credentials go in `.env` (gitignored):

| Variable | Provider | Purpose |
|----------|----------|---------|
| `ANTHROPIC_API_KEY` | anthropic | API key |
| `ANTHROPIC_BASE_URL` | anthropic | Custom endpoint URL |
| `OPENROUTER_API_KEY` | openrouter | OpenRouter API key (DeepSeek V4.1 Flash default) |
| `HTTPS_PROXY` | any | Route through a proxy |

CLI flags `--api-key` and `--api-base` override env vars.

---

## Quick Start (Zero API Keys Required)

```bash
# Check your environment, providers, and pipeline
uv run minimal-agora doctor
uv run minimal-agora doctor --self-test --format json

# Scaffold a scenario preset and run pre-flight validation + cost/cache estimation
uv run minimal-agora init crisis --template geopolitics
uv run minimal-agora validate crisis.yaml --strict

# Offline parameter sweep, packaged as a verified research bundle
uv run minimal-agora sweep scenarios/examples/intelligence.yaml --vary prompt_caching=true,false --mock -o runs/sweep-demo
uv run minimal-agora bundle runs/sweep-demo -o sweep-demo.zip
uv run minimal-agora verify-bundle sweep-demo.zip

# 5-template offline benchmark suite with Markdown report and JSON summary
uv run minimal-agora benchmark --mock --out runs/benchmark
```

### Running with a Live LLM Provider

```bash
# Run a simulation with schema enforcement, parse retries, and prompt caching
uv run minimal-agora run scenarios/examples/intelligence.yaml \
  -n 3 --steps 10 --provider anthropic --parse-retries 1 --schema-policy reject_type_mismatch

# View results
uv run minimal-agora report

# Open the live dashboard at http://127.0.0.1:8765
uv run minimal-agora dashboard

# Compare two runs
uv run minimal-agora compare runs/run-a runs/run-b
```

---

## Architecture

### Core Simulation Loop

Each step follows a conflict-gated loop:

```mermaid
flowchart LR
    S[Scenario] --> R[Runner] --> B[Board]
    B --> P[Actor proposals] --> G{Conflict gate}
    G -->|No conflict| U[Update board]
    G -->|Conflict| V[Resolver] --> U
    G -->|Review step| E[Constraint evaluator] --> V
    U --> A[Outcome analysis]
```

On an ordinary step, auto-merge adds no evaluation calls. A conflict adds one
resolver call; a review step adds evaluator and resolver calls. Wildcards are
applied to the board before proposals, and each update is checkpointed.

In population mode, the propose phase is ordered:
**forces --> populations --> constraint_evaluators --> resolver**

### Simulation Modes

| Mode | Purpose | Use case |
|------|---------|----------|
| `counterfactual` | N independent runs, statistical answers | "Does intelligence emerge?" |
| `population` | Interacting entities in shared world | "Which civilization dominates?" |
| `open_ended` | Single run optimizing fitness/complexity | "Maximize ecosystem complexity" |

---

## Scenarios

8 validated example scenarios spanning biology, geopolitics, economics, and epidemiology:

| Scenario | Mode | Steps | Step scale | Question |
|----------|------|-------|------------|----------|
| `intelligence` | counterfactual | 500 | 10M years | Does intelligent life emerge? |
| `mediterranean` | population | 500 | 2 years | Which civilization dominates? |
| `pandemic` | counterfactual | 200 | 1 week | Does coordinated response prevent collapse? |
| `market` | population | 300 | 1 month | Which competitive dynamic prevails? |
| `complexity` | open_ended | 500 | 10M years | What complexity level is achieved? |
| `democracy` | counterfactual | 1000 | 5 years | Does liberal democracy emerge? |
| `capitalism` | counterfactual | 800 | 5 years | Does market capitalism emerge? |
| `nuclear_war` | counterfactual | 500 | 1 month | Does nuclear war occur? |

```bash
# Quick test run
uv run minimal-agora run scenarios/examples/pandemic.yaml -n 3 --steps 10 --provider anthropic

# Full run
uv run minimal-agora run scenarios/examples/nuclear_war.yaml -n 20 --provider anthropic

# Batch all scenarios
./scripts/run-validate.sh          # 50 steps each
./scripts/run-all.sh               # full step budgets
```

---

## Visualization

Explore saved runs in the live dashboard, or export a standalone HTML snapshot.

### Dashboard

The dashboard compares sibling simulation runs, summarizes their outcomes in
plain language, and includes:

- **Agora Debate Replay** — scrub or play/pause (`1x`/`2x`/`4x`, `Space`, `←`/`→`)
  step-by-step through any trajectory to inspect live **World State & Diffs**,
  **Actor Debate Cards & Constraint Plausibility Bars**, **Wildcard Alert Banners**,
  and the **Historical Chronicle**.
- **Trajectory Divergence & Side-by-Side Comparison** — automatically highlights
  exact **bifurcation steps**, compares any two trajectories side by side with
  numeric deltas, and displays a clickable **Final Outcomes & Metrics Matrix**.
- **Run Health & One-Click Export** — tracks proposal capture rate, fallback
  resolutions, schema warnings, model-aware cost, and exports a standalone HTML
  report in one click (`Export Report`).
- **Live Log Search & Filters** — search (`/`), filter by trajectory or event type,
  and click any event to jump straight to that step in Replay.

```bash
uv run minimal-agora dashboard runs/my-batch/intelligence
# Open http://127.0.0.1:8765 and select another run in the same batch.

uv run minimal-agora dashboard runs/my-batch/intelligence --static
# Open runs/my-batch/intelligence/dashboard.html to view a saved snapshot.
```

![Dashboard showing the intelligence and Mediterranean simulation results, text summary, outcome chart, field timeline, and event log](assets/dashboard-results.png)

Screenshot from two OpenRouter DeepSeek V4.1 Flash example runs with three
trajectories and 20 steps each. The counts describe these saved runs only.

### Analysis CLI

```bash
minimal-agora calibration runs/nuclear-war    # agent acceptance rates, confidence calibration
minimal-agora coverage runs/nuclear-war       # outcome entropy, trajectory divergence
minimal-agora report runs/nuclear-war         # outcome summary
```

---

## Scenario Configuration

```yaml
name: "my-scenario"
mode: counterfactual
n_trajectories: 10
step_budget: 200
review_interval: 5              # constraint evaluation every N steps
board_access: embedded           # embedded (all providers) | files (Claude CLI)
prompt_caching: true            # split static system prefix for Anthropic & OpenRouter/DeepSeek caching
schema_policy: reject_type_mismatch  # warn | reject_type_mismatch (default) | strict
max_parse_retries: 1            # bounded JSON repair retries on malformed output
adaptive_steps:                 # optional performance policy
  reasoning_interval: 10        # always reason every 10th step
  change_threshold: 0.25        # reason early after 25% mean numeric drift
# Alternative for flat scenarios without wildcards/resampling:
# step_batching:
#   batch_size: 10              # one call per agent for 10 simulated steps
stepping:                        # variable time span per step
  default_scale: "10M years"
  zoom_in: {field: life.complexity, scale: "1M years", duration: 10}
  zoom_out: {consecutive_no_change: 5, scale: "50M years"}
wildcards_enabled: true
wildcards:                       # add at_step to force a deadline on a given step
  - {name: ultimatum_expires, at_step: 8, description: "Both sides must now answer"}
branching:                       # what-if forks, reported outside outcome rates
  at_steps: [50, 100]
  branches_per_point: 2
  max_tree_depth: 1
temperature_start: 1.0          # exploratory early...
temperature_end: 0.5            # ...conservative late

initial_state:
  world:
    climate: temperate

agents:
  - role: actor
    name: natural_selection
    perspective: "You represent evolutionary forces..."
  - role: actor
    name: geological_forces
    perspective: "You represent geological processes..."
  - role: constraint_evaluator  # optional: periodic plausibility check
    name: physics_check
    perspective: "You enforce physical constraints..."
  - role: resolver
    name: arbiter
    perspective: "You synthesize proposals into outcomes..."

rules:
  - name: conservation_of_energy
    description: "Energy cannot be created or destroyed"
    applies_to: ["actor"]

wildcards_enabled: true
wildcards:
  - name: asteroid_impact
    probability: 1.0            # expected occurrences per trajectory
    description: "A major asteroid impact"
    state_impact:
      environment:
        biodiversity: "collapse"

outcome:
  question: "Did intelligent life emerge?"
  classifier:
    - name: intelligent_life
      condition:
        field: "life.intelligence"
        equals: true
    - name: stagnation
      default: true
```

---

## CLI Reference

```bash
# Environment Check
minimal-agora doctor [--self-test] [--format text|json]

# Authoring & Pre-Flight Validation
minimal-agora init <name> [--template default|geopolitics|market-shock|policy-debate|tech-adoption] \
  [--mode ...] [-o PATH] [--force]
minimal-agora validate <scenario.yaml> [--model ...] [--strict] [--format text|json]
minimal-agora diff <scenario_a.yaml> <scenario_b.yaml> [--format text|json]
minimal-agora agents <scenario.yaml>

# Simulation
minimal-agora run <scenario.yaml> [-n N] [--steps N] [-c N] [--max-cost-usd USD] [--provider ...] [--model ...] \
  [--json-mode] [--parse-retries N] [--schema-policy warn|reject_type_mismatch|strict]
minimal-agora sweep <scenario.yaml> --vary key=v1,v2 [--mock] [-o DIR] [-n N] [--steps N] [--format text|json]
minimal-agora benchmark [--mock] [-o runs/benchmark] [-n N] [--steps N] [--templates t1,t2] [--format text|json]
minimal-agora counterfactual <scenario.yaml> --treat key=val [--mock] [-o DIR] [-n N] [--steps N] [--seed 42] [--format text|json]
minimal-agora backtest <backtest.yaml> [--baseline] [--judge] [--mock] [--model-cutoff YYYY-MM-DD] [-o DIR] [-n N] [--steps N] [--max-cost-usd USD] [--format text|json]

# Analysis & Comparison
minimal-agora report [run_dir] [--format text|json]
minimal-agora calibration [run_dir] [--format text|json]
minimal-agora coverage [run_dir] [--format text|json]
minimal-agora compare <dir_a> <dir_b> [--alpha 0.05] [--format text|json]
minimal-agora bundle <run_or_sweep_dir> [-o archive.zip] [--include-trajectories] [--format text|json]
minimal-agora verify-bundle <archive.zip> [--format text|json]
minimal-agora export-cases <run_or_backtest_dir> [-o cases.json] [--format text|json]

# Dashboard
minimal-agora dashboard [run_dir] [--static] [--open] [-p PORT]
```

---

## Features

- **Decision-case export** — `minimal-agora export-cases` exports runs or backtests into the portable `minimal-agora.decision-cases/v1` JSON schema with actor positions, Wilson 95% CIs, and Brier/log-loss ground-truth metadata
- **Historical backtesting, vintage-LLM temporal leakage guards & cost circuit-breaker** — `minimal-agora backtest scenarios/examples/historical_backtest.yaml --mock --model-cutoff 1990-01-01` scores predicted outcome distributions against ground-truth historical outcomes (Brier score, log-loss, ECE), automatically classifies `clean_out_of_sample` vs. `potential_hindsight_leakage` vs. `unknown_cutoff` using `event_date` + `--model-cutoff` / `MODEL_CUTOFF_REGISTRY`, and enforces `--max-cost-usd` hard budget caps across `run` and `backtest`
- **Paired counterfactuals & seeded RNG reproducibility** — `minimal-agora counterfactual <scenario.yaml> --treat key=val [--mock]` runs paired control vs. treatment trajectories under identical external wildcard shocks/seeds (Common Random Numbers) with exact McNemar p-values, Holm adjustment, and Wilson/paired 95% CIs; checkpoint resumes persist and restore RNG state cleanly
- **Multi-scenario benchmark suite** — `minimal-agora benchmark --mock --out runs/benchmark` runs all 5 built-in scenario templates in <5s (or live LLM mode), computes dominant outcomes with Wilson 95% CIs, cache hit rates, and costs, and writes `benchmark_report.md`, `benchmark_summary.json`
- **Reproducible research bundles** — `minimal-agora bundle` packages a run or sweep with strict path/symlink containment and a cryptographic `repro_manifest.json` (versions, timestamps, scenario SHA-256, per-file SHA-256 checksums), verified offline via `minimal-agora verify-bundle`
- **Parameter sweep & sensitivity analysis** — `minimal-agora sweep <scenario.yaml> --vary key=v1,v2 [--mock] [-o DIR]` runs Cartesian parameter grids (live or offline `--mock`), ranks outcome sensitivity, and writes summary and sensitivity reports
- **Pre-flight static validator, cost estimator & scenario diff** — `minimal-agora validate` checks actors, state schema field references, wildcards, and estimates token/USD costs with prompt-caching savings; `minimal-agora diff` shows structural changes across config, initial state, agents, wildcards, and termination rules before launching a sweep
- **System/user prompt caching** — Anthropic `cache_control: ephemeral` and OpenRouter/DeepSeek prefix caching with 90% cache-read cost accounting
- **Structured-output reliability & schema enforcement** — balanced JSON extraction, bounded parse-failure repair retries, optional native JSON mode, `StepQuality` telemetry, and configurable `schema_policy` (`warn` | `reject_type_mismatch` | `strict`)
- **Three simulation modes** — counterfactual, population, open-ended
- **Conflict-gated resolution** — auto-merge when actors agree, resolver when they conflict, full evaluation on review steps
- **Pluggable LLM providers** — Anthropic API, OpenRouter (DeepSeek V4.1 Flash default), LiteLLM (100+ models), Claude CLI subprocess
- **Agora Debate Replay & Side-by-Side Divergence View** — step-by-step replay scrubber, bifurcation detection, paired trajectory diff, and one-click HTML export
- **Atomic checkpointing & particle filtering** — crash-safe writes, contiguous resume validation, and ESS-triggered importance resampling in `run`; reported rates are importance-weighted and state an effective sample size (`backtest`, `sweep` and `benchmark` use plain independent runs)

---

## Documentation

- [Design Guide](docs/guide.md) — architecture, configuration, flow diagrams
- [Simulation Structure](docs/simulation-structure.md) — detailed internals
- [Code Review](docs/code-review-2026-09-23.md) — current findings and follow-up work
- [Example Scenarios](scenarios/examples/) — 8 ready-to-run scenarios with validation results

---

## License

[MIT](LICENSE)
