# Quality Document

A quality snapshot for each product domain and architectural layer. Both agents
and humans can use this document to quickly understand where the codebase is
strong and where it needs work.

**Update cadence:** After each significant session, or before starting a new
phase of work.

**Grading scale:**

- **A**: All verification passing, clean architecture, agent-legible, stable tests
- **B**: Verification passing, mostly clean, minor gaps in legibility or test coverage
- **C**: Partially working, known gaps, some code areas hard for agents to understand
- **D**: Not working, or major structural issues

---

## Product Domains

| Domain | Grade | Verification | Agent Legibility | Test Stability | Key Gaps | Last Updated |
|--------|-------|-------------|-----------------|---------------|----------|-------------|
| Models & Validation | A | Full strict Pydantic v2 + schema policy | Clean enums, `SchemaPolicy`, `StepQuality` | Stable | Optional runtime range constraints | 2026-12-22 |
| Board Management | A | Atomic writes, snapshots, wildcards | Clear Board class API | Stable | None major | 2026-12-22 |
| Agent Prompts & Invocation | A- | Robust JSON extraction, parse retries, JSON mode | Readable prompt builders & lazy providers | Stable | System/user prompt caching split | 2026-12-22 |
| Simulation Loop | A | Shared resolution pipeline + extracted `checkpoint.py` & `termination.py` | Deduplicated `_resolve_and_apply_step` | Stable | None major | 2026-12-23 |
| Scenario Config | A | Strict YAML/JSON validation + compatibility checks | Self-documenting YAML | Stable | None major | 2026-12-22 |
| Analysis & Reporting | A | Aggregation, bootstrap CIs, calibration, coverage | Pure functions | Stable | 5 benign degenerate-data scipy warnings in tests | 2026-12-22 |
| Dashboard & Visualizations | A | Editorial dashboard + Agora Debate Replay + 3D Explorer | Modular `dashboard.py` + `dashboard_template.py` | Stable | Live browser screenshot automation | 2026-12-22 |
| CLI & Onboarding | A | `doctor`, `demo`, `init`, `validate`, `run`, `compare --html`, `dashboard`, `explore-3d` | Fast lazy-loaded CLI (< 0.4s) + zero-key `demo` | Stable | None major | 2026-12-23 |

## Architectural Layers

| Layer | Grade | Boundary Enforcement | Agent Legibility | Key Gaps | Last Updated |
|-------|-------|---------------------|-----------------|----------|-------------|
| Models (`models.py`) | A | Pydantic `extra=forbid` | Clean enums and types | `dict[str, Any]` for arbitrary scenario state | 2026-12-22 |
| Schema (`schema.py`) | A | `warn` / `reject_type_mismatch` / `strict` policies | Pure validation & sanitization | Custom numeric bounds not yet declarative | 2026-12-22 |
| Board (`board.py`) | A | Atomic file-based interface | Clear read/write/snapshot pattern | None major | 2026-12-22 |
| Agents (`agents.py`) | A- | Provider protocol + balanced JSON extraction | Clear prompt & conflict logic | Prompt caching prefix split | 2026-12-22 |
| Loop (`loop.py`) | A- | Unified Path A/B/C + parse retries + quality metrics | Much cleaner after deduplication | Legacy retry helpers kept for test compatibility | 2026-12-22 |
| Runner (`runner.py`) | A | Semaphore concurrency + particle filter schema/tokens | Focused batch & particle orchestration | Per-particle early stop vs all-particle stop | 2026-12-22 |
| Visualization (`dashboard.py`, `explorer_3d.py`) | A | Separated template, hardware-conscious WebGL | Clean data/UI split | None major | 2026-12-22 |

## Change History

### 2026-12-22

- Changes: Fixed core bugs (UTF-8 `Content-Length`, identical-value conflicts, Anthropic timeout, resolver semaphore, particle filter schema/tokens/termination); added parse-failure retries, balanced JSON extraction, `json_mode`, `StepQuality`, and `SchemaPolicy` enforcement across all paths; deduplicated flat/entity resolution in `loop.py`; added model-aware pricing; upgraded dashboard with editorial design + Agora Debate Replay; enhanced 3D Explorer with ribbon tubes, camera presets, legend focus, and Chronicle HUD; added zero-key `minimal-agora demo` and lazy provider loading.
- Domains promoted: All domains promoted to A / A-.

### 2026-08-13

- Changes: Initial implementation of full engine.
