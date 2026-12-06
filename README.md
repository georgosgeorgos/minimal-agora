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
disagree. This produces more plausible trajectories than any single prompt
could.

Agents are stateless. They share context through a filesystem board
(state, narrative, proposals). No fine-tuning, no memory, no agent
frameworks — just prompts, roles, and domain rules.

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

minimal-agora supports three LLM backends. Pick one:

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

### Claude CLI subprocess (default)

```bash
# Requires Claude Code CLI installed and authenticated
uv run minimal-agora run scenarios/examples/pandemic.yaml -n 3 --steps 10
```

### Environment variables

All credentials go in `.env` (gitignored):

| Variable | Provider | Purpose |
|----------|----------|---------|
| `ANTHROPIC_API_KEY` | anthropic | API key |
| `ANTHROPIC_BASE_URL` | anthropic | Custom endpoint URL |
| `HTTPS_PROXY` | any | Route through a proxy |

CLI flags `--api-key` and `--api-base` override env vars.

---

## Quick Start

```bash
# Run a simulation
uv run minimal-agora run scenarios/examples/intelligence.yaml \
  -n 3 --steps 10 --provider anthropic

# View results
uv run minimal-agora report

# Open the live dashboard at http://127.0.0.1:8765
uv run minimal-agora dashboard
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

Explore saved runs in the live dashboard, or export standalone HTML files to share.

### Dashboard

The dashboard compares sibling simulation runs, summarizes their outcomes in
plain language, and shows field timelines, wildcard impact, agent activity,
token usage, and the event log. The live view updates as new steps are saved;
the static export includes sibling runs in one HTML file.

```bash
uv run minimal-agora dashboard runs/my-batch/intelligence
# Open http://127.0.0.1:8765 and select another run in the same batch.

uv run minimal-agora dashboard runs/my-batch/intelligence --static
# Open runs/my-batch/intelligence/dashboard.html to view a saved snapshot.
```

![Dashboard showing the intelligence and Mediterranean simulation results, text summary, outcome chart, field timeline, and event log](assets/dashboard-results.png)

Screenshot from two OpenRouter DeepSeek V4.1 Flash example runs with three
trajectories and 20 steps each. The counts describe these saved runs only.

### Interactive Report

Plotly interactive charts: outcome distributions, 3D state-space trajectories,
field timelines, resolution path visualization, constraint evaluator scores,
agent calibration, outcome coverage.

```bash
minimal-agora explore runs/nuclear-war --open
```

### 3D State-Space Explorer

Three.js 3D view of trajectory paths. Axis picker dropdowns, time scrubber
with play/pause, orbit controls, wildcard markers. Trajectories colored by outcome.

```bash
minimal-agora explore-3d runs/nuclear-war --open
```

### Analysis CLI

```bash
minimal-agora calibration runs/nuclear-war    # agent acceptance rates, confidence calibration
minimal-agora coverage runs/nuclear-war       # outcome entropy, trajectory divergence
minimal-agora report runs/nuclear-war         # outcome summary
```

---

## Output Quality

Live model runs can exit 0 while leaning on fallbacks. Every trajectory therefore records
`metadata.quality` (also summed into `report.json` under `quality` and printed by the CLI):
missing proposals/critiques, resolutions that used the fallback, missing resampling scores,
invalid-output retries (and how many recovered), and state fields repaired or rejected.
`state_delta_policy` decides what happens to schema violations before state mutates:
`repair` coerces losslessly (`"1,200"` → `1200`) and drops the rest, `reject` discards the
whole delta, `warn` keeps the legacy apply-and-warn behavior. Use
`minimal-agora run ... --strict-quality` to exit with status 3 when a run was degraded.

## Scenario Configuration

```yaml
name: "my-scenario"
mode: counterfactual
n_trajectories: 10
step_budget: 200
review_interval: 5              # constraint evaluation every N steps
board_access: embedded           # embedded (all providers) | files (Claude CLI)
adaptive_steps:                 # optional performance policy
  reasoning_interval: 10        # always reason every 10th step
  change_threshold: 0.25        # reason early after 25% mean numeric drift
# Alternative for flat scenarios without wildcards/resampling:
# step_batching:
#   batch_size: 10              # one call per agent for 10 simulated steps
state_delta_policy: repair      # repair (default) | reject | warn: enforce the initial-state schema
allow_new_state_fields: true    # false strips fields absent from initial_state
output_retries: 1               # re-ask an agent this many times after unparseable output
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
# Simulation
minimal-agora run <scenario.yaml> [-n N] [--steps N] [-c N] [--provider ...] [--model ...]
minimal-agora validate <scenario.yaml>
minimal-agora init-scenario <name> [--mode ...]
minimal-agora agents <scenario.yaml>

# Analysis
minimal-agora report [run_dir] [--format text|json]
minimal-agora calibration [run_dir] [--format text|json]
minimal-agora coverage [run_dir] [--format text|json]
minimal-agora compare <dir_a> <dir_b> [--alpha 0.05]

# Visualization
minimal-agora dashboard [run_dir] [--static] [--open] [-p PORT]
minimal-agora explore [run_dir] [--fields ...] [--open]
minimal-agora explore-3d [run_dir] [--open]
minimal-agora visualize [run_dir] [--types ...] [--fields ...]
```

---

## Features

- **Three simulation modes** — counterfactual, population, open-ended
- **Conflict-gated resolution** — auto-merge when actors agree, resolver when they conflict, full evaluation on review steps
- **Pluggable LLM providers** — Anthropic API, LiteLLM (100+ models), Claude CLI subprocess
- **Multi-model routing** — different models per agent role
- **Temperature scheduling** — exploratory early, conservative late
- **Adaptive review interval** — trigger evaluation when state changes significantly
- **Atomic checkpointing** — crash-safe writes, resume from any step
- **Particle filtering** — sequential importance resampling across trajectories
- **Statistical analysis** — z-test, bootstrap CIs, Cohen's d, cross-run comparison
- **Agent calibration tracking** — acceptance rates, confidence calibration, plausibility scores
- **Outcome coverage metrics** — Shannon entropy, trajectory divergence, PCA projection
- **Three visualization outputs** — Chart.js dashboard, Plotly interactive report, Three.js 3D explorer
- **Structured logging** — structlog with JSON/console rendering

---

## Documentation

- [Design Guide](docs/guide.md) — architecture, configuration, flow diagrams
- [Simulation Structure](docs/simulation-structure.md) — detailed internals
- [Code Review](docs/code-review-2026-09-23.md) — current findings and follow-up work
- [Example Scenarios](scenarios/examples/) — 8 ready-to-run scenarios with validation results

---

## License

[MIT](LICENSE)
