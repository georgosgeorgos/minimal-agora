from __future__ import annotations

from enum import Enum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SimMode(str, Enum):
    COUNTERFACTUAL = "counterfactual"
    OPEN_ENDED = "open_ended"
    POPULATION = "population"


class BoardAccessMode(str, Enum):
    EMBEDDED = "embedded"
    FILES = "files"


class SchemaPolicy(str, Enum):
    WARN = "warn"
    REJECT_TYPE_MISMATCH = "reject_type_mismatch"
    STRICT = "strict"


class AgentRole(str, Enum):
    ACTOR = "actor"
    CONSTRAINT_EVALUATOR = "constraint_evaluator"
    RESOLVER = "resolver"
    RESAMPLING_CRITIC = "resampling_critic"


class AgentConfig(BaseModel):
    """Configuration for a single LLM agent within a simulation."""

    model_config = ConfigDict(extra="forbid")

    role: AgentRole
    name: str
    perspective: str
    model: str | None = None


class TerminationCondition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    equals: Any = None
    greater_than: float | None = None
    less_than: float | None = None


class OutcomeClass(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    condition: TerminationCondition | None = None
    default: bool = False


class OutcomeConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str
    classifier: list[OutcomeClass]


class TrajectoryType(str, Enum):
    POPULATION = "population"
    FORCE = "force"
    CONSTRAINT_EVALUATOR = "constraint_evaluator"
    RESOLVER = "resolver"


class InteractionMode(str, Enum):
    ALWAYS = "always"
    CONDITIONAL = "conditional"
    SCHEDULED = "scheduled"
    NEVER = "never"


class InteractionConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: InteractionMode = InteractionMode.ALWAYS
    every_n_steps: int = 1
    conditions: list[dict[str, Any]] = Field(default_factory=list)


class EntityConfig(BaseModel):
    """Configuration for an entity (population, force, critic, or evaluator) in population mode."""

    model_config = ConfigDict(extra="forbid")

    name: str
    type: TrajectoryType
    state_prefix: str = ""
    initial_state: dict[str, Any] = Field(default_factory=dict)
    agents: list[AgentConfig] = Field(default_factory=list)
    can_interact_with: list[str] = Field(default_factory=list)
    interaction: InteractionConfig = Field(default_factory=InteractionConfig)


class SimRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    description: str
    applies_to: list[str] = Field(default_factory=list)


class ConditionOperator(str, Enum):
    GT = "gt"
    LT = "lt"
    EQ = "eq"
    GTE = "gte"
    LTE = "lte"


class TriggerCondition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    operator: ConditionOperator
    threshold: float


class WildcardMode(str, Enum):
    RANDOM = "random"
    CONDITIONAL = "conditional"
    HYBRID = "hybrid"


class WildcardEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    probability: float = 0.1
    description: str = ""
    state_impact: dict[str, Any] = Field(default_factory=dict)
    trigger_conditions: list[TriggerCondition] = Field(default_factory=list)
    mode: WildcardMode = WildcardMode.RANDOM
    probability_boost: float = 2.0
    # A scheduled event (a deadline, a data release) fires at this step, no dice.
    at_step: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _validate_conditional_has_conditions(self) -> WildcardEvent:
        if self.mode == WildcardMode.CONDITIONAL and not self.trigger_conditions:
            raise ValueError("CONDITIONAL mode requires at least one trigger_condition")
        return self


class FitnessConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    metric: str
    direction: str = "maximize"


class ResamplingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    interval: int = Field(default=5, ge=1)
    criteria: list[str] = Field(default_factory=list)
    min_particles: int = Field(default=2, ge=1)
    ess_threshold: float = Field(default=0.5, ge=0.0, le=1.0)


class ResamplingScore(BaseModel):
    model_config = ConfigDict(extra="forbid")

    trajectory_id: int
    scores: list[int]
    total: int
    notes: str = ""


DEFAULT_RESAMPLING_CRITERIA = [
    "Did the system state change meaningfully this period?",
    "Did a novel entity, force, or dynamic emerge?",
    "Is there active conflict or tension between forces?",
    "Did complexity increase (new structures, relationships, or hierarchies)?",
    "Did an unexpected or surprising event occur?",
    "Are there unresolved tensions that could drive future change?",
    "Is this trajectory exploring a unique path compared to the initial state?",
    "Did the environment or external conditions change significantly?",
    "Are there second-order effects or cascading consequences unfolding?",
    "Would continuing this trajectory likely produce new information?",
]


class ZoomInConfig(BaseModel):
    """Use a finer scale for ``duration`` steps after ``field`` changes."""

    model_config = ConfigDict(extra="forbid")

    field: str
    scale: str
    duration: int = Field(default=10, ge=1)


class ZoomOutConfig(BaseModel):
    """Use a coarser scale after this many steps without any state change."""

    model_config = ConfigDict(extra="forbid")

    consecutive_no_change: int = Field(ge=1)
    scale: str


class SteppingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    default_scale: str
    zoom_in: ZoomInConfig | None = None
    zoom_out: ZoomOutConfig | None = None


class BranchingConfig(BaseModel):
    """Fork what-if trajectories at chosen steps."""

    model_config = ConfigDict(extra="forbid")

    at_steps: list[int] = Field(min_length=1)
    branches_per_point: int = Field(default=2, ge=2, le=4)  # includes the original
    max_tree_depth: int = Field(default=1, ge=1, le=3)


class AdaptiveStepConfig(BaseModel):
    """Policy for replacing routine LLM steps with deterministic extrapolation."""

    model_config = ConfigDict(extra="forbid")

    reasoning_interval: int = Field(default=5, ge=2)
    change_threshold: float | None = Field(default=None, gt=0.0)


class StepBatchingConfig(BaseModel):
    """Policy for simulating several periods in one call per agent."""

    model_config = ConfigDict(extra="forbid")

    batch_size: int = Field(default=5, ge=2)


class Scenario(BaseModel):
    """Top-level simulation scenario defining agents, rules, and termination conditions."""

    model_config = ConfigDict(extra="forbid")

    name: str
    mode: SimMode
    n_trajectories: int = 1
    step_budget: int = 50
    initial_state: dict[str, Any]
    agents: list[AgentConfig] = Field(default_factory=list)
    entities: list[EntityConfig] = Field(default_factory=list)
    termination: dict[str, Any] = Field(default_factory=dict)
    rules: list[SimRule] = Field(default_factory=list)
    outcome: OutcomeConfig | None = None
    fitness: FitnessConfig | None = None
    wildcards: list[WildcardEvent] = Field(default_factory=list)
    wildcards_enabled: bool = False
    wildcard_warmup: float = Field(default=0.05, ge=0.0, le=1.0)
    narrative_window: int | None = 20
    description: str = ""
    board_access: BoardAccessMode = BoardAccessMode.EMBEDDED
    max_concurrent_agents: int = Field(default=8, ge=1)
    review_interval: int = Field(default=1, ge=1)
    review_threshold: float | None = None
    adaptive_steps: AdaptiveStepConfig | None = None
    stepping: SteppingConfig | None = None
    branching: BranchingConfig | None = None
    step_batching: StepBatchingConfig | None = None
    diversity_lenses: list[str] = Field(default_factory=list)
    resampling: ResamplingConfig | None = None
    temperature_start: float = Field(default=1.0, ge=0.0, le=2.0)
    temperature_end: float = Field(default=1.0, ge=0.0, le=2.0)
    max_parse_retries: int = Field(default=1, ge=0, le=3)
    schema_policy: SchemaPolicy = SchemaPolicy.REJECT_TYPE_MISMATCH
    prompt_caching: bool = True

    @model_validator(mode="after")
    def _validate_branching_compatibility(self) -> Scenario:
        if self.branching is not None and (self.resampling or self.step_batching):
            raise ValueError("branching cannot be combined with resampling or step_batching")
        return self

    @model_validator(mode="after")
    def _validate_stepping_compatibility(self) -> Scenario:
        # Batched and extrapolated steps assume every step spans the same time.
        if self.stepping is not None and (self.step_batching or self.adaptive_steps):
            raise ValueError("stepping cannot be combined with step_batching or adaptive_steps")
        return self

    @model_validator(mode="after")
    def _validate_step_batching_compatibility(self) -> Scenario:
        if self.step_batching is None:
            return self
        if self.entities or self.mode == SimMode.POPULATION:
            raise ValueError("step_batching currently supports flat scenarios only")
        if self.wildcards_enabled:
            raise ValueError("step_batching does not yet support enabled wildcards")
        if self.adaptive_steps is not None:
            raise ValueError("step_batching and adaptive_steps cannot be enabled together")
        if self.resampling is not None:
            raise ValueError("step_batching does not yet support resampling")
        if self.board_access == BoardAccessMode.FILES:
            raise ValueError("step_batching requires embedded board access")
        return self


class ConflictSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_name: str
    proposed_value: Any = None


class Conflict(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    sources: list[ConflictSource] = Field(default_factory=list)


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent: str
    role: AgentRole
    proposed_changes: dict[str, Any] = Field(default_factory=dict)
    reasoning: str = ""
    confidence: float = 0.5


class BatchProposalStep(Proposal):
    step_number: int = Field(ge=0)


class BatchProposal(BaseModel):
    model_config = ConfigDict(extra="forbid")

    steps: list[BatchProposalStep]


class Critique(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent: str
    target_proposals: list[str] = Field(default_factory=list)
    assessment: str = ""
    plausibility: float = 0.5
    scores: dict[str, float] = Field(default_factory=dict)
    issues: list[str] = Field(default_factory=list)


class BatchCritiqueStep(Critique):
    step_number: int = Field(ge=0)


class BatchCritique(BaseModel):
    model_config = ConfigDict(extra="forbid")

    steps: list[BatchCritiqueStep]


class Resolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    state_delta: dict[str, Any] = Field(default_factory=dict)
    narrative: str = ""
    reasoning: str = ""
    validation_warnings: list[str] = Field(default_factory=list)


class BatchResolutionStep(Resolution):
    step_number: int = Field(ge=0)


class BatchResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    steps: list[BatchResolutionStep]


class Evaluation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entity: str
    scores: dict[str, float] = Field(default_factory=dict)
    assessment: str = ""
    rewards: dict[str, float] = Field(default_factory=dict)


class AgentCallTokens(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str
    input_tokens: int
    output_tokens: int
    model: str | None = None
    cache_read_tokens: int = 0
    cache_creation_tokens: int = 0


class StepTokenUsage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_calls: list[AgentCallTokens] = Field(default_factory=list)
    total_input_tokens: int = 0
    total_output_tokens: int = 0


class StepExecutionMode(str, Enum):
    REASONED = "reasoned"
    ROUTINE = "routine"
    BATCHED = "batched"


class StepQuality(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_proposals: int = 0
    parsed_proposals: int = 0
    dropped_proposals: int = 0
    parse_retries: int = 0
    fallback_resolution: bool = False
    schema_warnings: int = 0
    schema_rejections: int = 0


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_number: int
    proposals: list[Proposal] = Field(default_factory=list)
    critiques: list[Critique] = Field(default_factory=list)
    resolution: Resolution | None = None
    state_before: dict[str, Any] = Field(default_factory=dict)
    state_after: dict[str, Any] = Field(default_factory=dict)
    step_scale: str | None = None
    token_usage: StepTokenUsage | None = None
    execution_mode: StepExecutionMode = StepExecutionMode.REASONED
    batch_start_step: int | None = None
    quality: StepQuality | None = None


class TrajectoryOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid")

    classification: str
    final_step: int
    final_state: dict[str, Any] = Field(default_factory=dict)


class Trajectory(BaseModel):
    """Record of a single simulation run including steps and final outcome."""

    model_config = ConfigDict(extra="forbid")

    scenario_name: str
    trajectory_id: int
    steps: list[Step] = Field(default_factory=list)
    outcome: TrajectoryOutcome | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    total_tokens: dict[str, Any] | None = None


class AggregateResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scenario_name: str
    question: str
    n_trajectories: int
    outcomes: dict[str, int] = Field(default_factory=dict)
    outcome_rates: dict[str, float] = Field(default_factory=dict)
    mean_steps_per_outcome: dict[str, float] = Field(default_factory=dict)
    outcome_rates_ci: dict[str, tuple[float, float]] | None = None
    monte_carlo_se: dict[str, float] | None = None
    budget_status: dict[str, Any] | None = None
    quality: dict[str, int] | None = None
    effective_sample_size: float | None = None  # set only for resampled runs


class CrossRunComparison(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_a_name: str
    run_b_name: str
    n_trajectories_a: int
    n_trajectories_b: int
    outcome_comparisons: list[dict[str, Any]] = Field(default_factory=list)
    metric_comparisons: list[dict[str, Any]] = Field(default_factory=list)
    effect_sizes: dict[str, Any] = Field(default_factory=dict)
    summary: str = ""
