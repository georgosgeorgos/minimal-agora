from __future__ import annotations

import inspect
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import NotRequired, TypedDict, Unpack

import structlog

from minimal_agora.models import (
    AgentConfig,
    AgentRole,
    Conflict,
    ConflictSource,
    Critique,
    EntityConfig,
    Proposal,
    ResamplingScore,
    Resolution,
    SimRule,
)
from minimal_agora.providers.protocol import AgentInvocationResult, AgentProvider
from minimal_agora.providers.subprocess_provider import ClaudeSubprocessProvider

logger = structlog.stdlib.get_logger(__name__)


class PromptContext(TypedDict):
    state: NotRequired[dict]
    narrative: NotRequired[str]
    wildcard: NotRequired[dict | None]
    proposals: NotRequired[list[dict]]
    critiques: NotRequired[list[dict]]
    conflicts: NotRequired[list[Conflict]]


_default_provider: AgentProvider = ClaudeSubprocessProvider()


def set_default_provider(provider: AgentProvider) -> None:
    """Set the module-level default provider for all agent invocations."""
    global _default_provider
    _default_provider = provider


def get_default_provider() -> AgentProvider:
    """Return the current module-level default provider."""
    return _default_provider


async def invoke_agent(
    agent: AgentConfig,
    workspace: Path,
    step: int,
    prompt: str,
    timeout: int = 300,
    provider: AgentProvider | None = None,
    temperature: float | None = None,
    system_prompt: str | None = None,
) -> AgentInvocationResult:
    active = provider or _default_provider

    logger.debug(
        "provider.invoke",
        agent=agent.name,
        step=step,
        provider_type=type(active).__name__,
        has_system_prompt=bool(system_prompt),
    )

    invoke_fn = active.invoke
    if system_prompt is not None:
        try:
            params = inspect.signature(invoke_fn).parameters
            accepts_sys = "system_prompt" in params or any(
                p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()
            )
        except (ValueError, TypeError):
            accepts_sys = False
        if accepts_sys:
            result = await invoke_fn(
                prompt,
                workspace,
                timeout,
                model=agent.model,
                temperature=temperature,
                system_prompt=system_prompt,
            )
        else:
            result = await invoke_fn(
                f"{system_prompt}\n\n{prompt}",
                workspace,
                timeout,
                model=agent.model,
                temperature=temperature,
            )
    else:
        result = await invoke_fn(
            prompt, workspace, timeout, model=agent.model, temperature=temperature
        )

    logger.debug(
        "provider.invoke.done",
        agent=agent.name,
        step=step,
        tokens_used=result.tokens_used,
        model=result.model,
        input_tokens=result.input_tokens,
        output_tokens=result.output_tokens,
        cache_read_tokens=result.cache_read_tokens,
    )

    return result


def _format_rules(rules: list[SimRule], agent_name: str, agent_role: str) -> str:
    applicable = [
        r
        for r in rules
        if not r.applies_to or agent_name in r.applies_to or agent_role in r.applies_to
    ]
    if not applicable:
        return ""
    lines = [
        "## Governing Rules",
        "These rules define the dynamics of this simulation. All proposals,",
        "critiques, and resolutions MUST respect these rules.",
        "",
    ]
    for r in applicable:
        lines.append(f"**{r.name}**: {r.description}")
        lines.append("")
    return "\n".join(lines)


def _get_entity_state(state: dict, entity: EntityConfig) -> dict:
    if not entity.state_prefix:
        return {}
    keys = entity.state_prefix.split(".")
    current = state
    for key in keys:
        if not isinstance(current, dict) or key not in current:
            return {}
        current = current[key]
    return current if isinstance(current, dict) else {}


def build_interaction_context(
    entity: EntityConfig,
    all_entities: list[EntityConfig],
    state: dict,
    step: int,
) -> str:
    from minimal_agora.models import InteractionMode, TrajectoryType

    if entity.interaction.mode == InteractionMode.NEVER:
        return ""

    if (
        entity.interaction.mode == InteractionMode.SCHEDULED
        and step % entity.interaction.every_n_steps != 0
    ):
        return ""

    visible = entity.can_interact_with
    if not visible:
        return ""

    neighbors = [
        e for e in all_entities if e.name in visible and e.type == TrajectoryType.POPULATION
    ]
    if not neighbors:
        return ""

    lines = [
        "## Neighboring Entities",
        "You can observe the following entities. Consider their state",
        "when making your proposals — interactions may include competition,",
        "cooperation, conflict, trade, or other dynamics.",
        "",
    ]

    for n in neighbors:
        n_state = _get_entity_state(state, n)
        if n_state:
            lines.append(f"### {n.name.title()}")
            for k, v in n_state.items():
                lines.append(f"- **{k}**: {v}")
            lines.append("")
        else:
            lines.append(f"### {n.name.title()}")
            lines.append("- No observable state")
            lines.append("")

    return "\n".join(lines)


DIVERSITY_LENSES = [
    "Focus on the most probable outcome given current conditions.",
    "Explore unlikely but plausible outcomes — what if a low-probability event shapes this step?",
    "Emphasize long-term consequences over short-term effects.",
    "Consider second-order effects: how do changes in one domain cascade to others?",
    "Prioritize stability and equilibrium — what resists change?",
    "Focus on competition and conflict as drivers of change.",
    "Emphasize cooperation, trade, and mutual benefit as drivers.",
    "Consider environmental and resource constraints as primary shapers.",
    "Explore the role of random variation and contingency.",
    "Focus on internal dynamics: how do divisions within a system drive change?",
]


def _diversity_prefix(trajectory_id: int, custom_lenses: list[str] | None = None) -> str:
    lenses = custom_lenses if custom_lenses else DIVERSITY_LENSES
    lens = lenses[trajectory_id % len(lenses)]
    return f"**Exploration lens (trajectory {trajectory_id})**: {lens}"


def _flatten_keys(d: dict, prefix: str = "") -> dict[str, object]:
    items: dict[str, object] = {}
    for k, v in d.items():
        key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            items.update(_flatten_keys(v, key))
        else:
            items[key] = v
    return items


def _values_disagree(sources: list[ConflictSource]) -> bool:
    if len(sources) <= 1:
        return False
    first = sources[0].proposed_value
    return any(s.proposed_value != first for s in sources[1:])


def detect_conflicts(proposals: list[Proposal]) -> list[Conflict]:
    field_sources: dict[str, list[ConflictSource]] = defaultdict(list)
    for p in proposals:
        for field, value in _flatten_keys(p.proposed_changes).items():
            field_sources[field].append(ConflictSource(agent_name=p.agent, proposed_value=value))
    return [
        Conflict(field=field, sources=sources)
        for field, sources in field_sources.items()
        if _values_disagree(sources)
    ]


def _format_conflicts(conflicts: list[Conflict]) -> str:
    lines = [
        "## Conflicts Requiring Resolution",
        "",
    ]
    for c in conflicts:
        lines.append(f"**{c.field}**: Contested by {len(c.sources)} actors")
        for s in c.sources:
            lines.append(f"  - {s.agent_name} proposes: {s.proposed_value}")
        lines.append("")
    lines.append("You MUST explicitly resolve each conflict above.")
    lines.append("")
    return "\n".join(lines)


def _format_wildcard(wildcard: dict | None) -> str:
    if not wildcard:
        return ""
    impact = wildcard.get("state_impact", {})
    impact_str = f"\nImpact: {json.dumps(impact, indent=2)}" if impact else ""
    return (
        f"\n## Active Wildcard Event\n"
        f"**{wildcard['name']}**: {wildcard.get('description', '')}{impact_str}\n"
        f"This is a major external shock that MUST be accounted for in your proposal.\n"
    )


def build_actor_prompt(
    agent: AgentConfig,
    step: int,
    rules: list[SimRule] | None = None,
    interaction_context: str = "",
    trajectory_id: int | None = None,
    state: dict | None = None,
    narrative: str | None = None,
    wildcard: dict | None = None,
    diversity_lenses: list[str] | None = None,
) -> str:
    logger.debug(
        "prompt.build_actor",
        agent=agent.name,
        step=step,
        has_wildcard=wildcard is not None,
        has_interaction_context=bool(interaction_context),
        embedded_state=state is not None,
    )
    rules_block = _format_rules(rules or [], agent.name, agent.role.value)
    interaction_block = f"\n{interaction_context}\n" if interaction_context else ""
    diversity_block = (
        f"\n{_diversity_prefix(trajectory_id, diversity_lenses or None)}\n"
        if trajectory_id is not None
        else ""
    )
    wildcard_block = _format_wildcard(wildcard)

    if state is not None:
        state_section = (
            f"## Simulation Step {step}\n\n"
            f"## Current World State\n```json\n{json.dumps(state, indent=2)}\n```\n"
        )
        narrative_section = f"\n## Narrative History\n{narrative or '(No narrative yet.)'}\n"
        instructions = (
            f"{wildcard_block}"
            f"\n## Instructions\n"
            f"Based on the current state, any active wildcard, and your perspective, propose\n"
            f"what happens next in this time step.\n\n"
            f"Respond with ONLY a JSON object (no markdown fences, no explanation):\n"
            f'{{"agent": "{agent.name}", "role": "actor", '
            f'"proposed_changes": {{"path.to.field": "new_value"}}, '
            f'"reasoning": "Brief explanation (under 100 words)", "confidence": 0.7}}\n\n'
            f"Only include fields you want to change. Keep reasoning concise.\n"
        )
    else:
        state_section = ""
        narrative_section = ""
        instructions = (
            f"## Instructions\n"
            f"1. Read the current world state from `board/state.json`\n"
            f"2. Read the narrative history from `board/narrative.md`\n"
            f"3. Read the scenario description from `board/scenario.md`\n\n"
            f"Check if a wildcard event file exists at `board/wildcard_step_{step:03d}.json`.\n"
            f"If present, this is a major external shock (asteroid, pandemic, war, etc.)\n"
            f"that MUST be accounted for in your proposal. The wildcard's `state_impact`\n"
            f"suggests direct effects, but you should also reason about cascading consequences.\n\n"
            f"Based on the current state, any active wildcard, and your perspective, propose\n"
            f"what happens next in this time step. Think carefully about what changes are\n"
            f"most likely given your domain of influence.\n\n"
            f"4. Write your proposal as a JSON file to `proposals/step_{step:03d}_{agent.name}.json`\n\n"
            f"The JSON must have this structure:\n"
            f"```json\n"
            f"{{\n"
            f'  "agent": "{agent.name}",\n'
            f'  "role": "actor",\n'
            f'  "proposed_changes": {{\n'
            f'    "path.to.field": "new_value"\n'
            f"  }},\n"
            f'  "reasoning": "Why these changes happen",\n'
            f'  "confidence": 0.7\n'
            f"}}\n"
            f"```\n\n"
            f"The `proposed_changes` should be a flat or nested dict matching the structure\n"
            f"of state.json. Only include fields you want to change.\n"
        )

    return (
        f"You are **{agent.name}**, an actor agent in a world simulation.\n"
        f"{diversity_block}\n"
        f"## Your Perspective\n"
        f"{agent.perspective}\n\n"
        f"{state_section}"
        f"{narrative_section}"
        f"{rules_block}{interaction_block}"
        f"{instructions}"
    )


def build_constraint_evaluator_prompt(
    agent: AgentConfig,
    step: int,
    rules: list[SimRule] | None = None,
    state: dict | None = None,
    narrative: str | None = None,
    proposals: list[dict] | None = None,
    wildcard: dict | None = None,
) -> str:
    logger.debug(
        "prompt.build_constraint_evaluator",
        agent=agent.name,
        step=step,
        embedded_state=state is not None,
    )
    rules_block = _format_rules(rules or [], agent.name, agent.role.value)
    wildcard_block = _format_wildcard(wildcard)

    if state is not None:
        proposals_json = json.dumps(proposals or [], indent=2)
        return (
            f"You are **{agent.name}**, a constraint evaluator agent in a world simulation.\n\n"
            f"## Your Perspective\n{agent.perspective}\n\n"
            f"## Current World State\n```json\n{json.dumps(state, indent=2)}\n```\n\n"
            f"## Narrative History\n{narrative or '(No narrative yet.)'}\n\n"
            f"## Proposals for Step {step}\n```json\n{proposals_json}\n```\n\n"
            f"{rules_block}"
            f"{wildcard_block}"
            f"\n## Instructions\n"
            f"Evaluate proposals across these categories. Score each 0.0-1.0:\n"
            f"- **physical**: Are changes physically/scientifically possible?\n"
            f"- **consistency**: Do proposals contradict each other or the current state?\n"
            f"- **pacing**: Are changes plausible within one step_scale?\n"
            f"- **rules**: Do proposals respect the governing rules?\n\n"
            f"Be concise. List only critical issues.\n\n"
            f"Respond with ONLY a JSON object (no markdown fences):\n"
            f'{{"agent": "{agent.name}", "target_proposals": ["agent1", "agent2"], '
            f'"scores": {{"physical": 0.9, "consistency": 0.7, "pacing": 0.8, "rules": 1.0}}, '
            f'"plausibility": 0.8, '
            f'"issues": ["One-line issue"]}}\n'
        )

    return (
        f"You are **{agent.name}**, a constraint evaluator agent in a world simulation.\n\n"
        f"## Your Perspective\n{agent.perspective}\n\n"
        f"{rules_block}\n"
        f"## Instructions\n"
        f"1. Read the current world state from `board/state.json`\n"
        f"2. Read the narrative history from `board/narrative.md`\n"
        f"3. Read ALL proposals in `proposals/` for step {step:03d}\n\n"
        f"Check if a wildcard event file exists at `board/wildcard_step_{step:03d}.json`.\n"
        f"If present, evaluate whether proposals adequately account for its impact.\n\n"
        f"Evaluate each proposal for plausibility, consistency, and realism.\n"
        f"Flag anything impossible, contradictory, or highly unlikely.\n\n"
        f"4. Write your evaluation as a JSON file to `critiques/step_{step:03d}_{agent.name}.json`\n\n"
        f"The JSON must have this structure:\n"
        f"```json\n"
        f"{{\n"
        f'  "agent": "{agent.name}",\n'
        f'  "target_proposals": ["proposal_agent_1", "proposal_agent_2"],\n'
        f'  "assessment": "Overall assessment of the proposals",\n'
        f'  "plausibility": 0.8,\n'
        f'  "issues": ["Issue 1", "Issue 2"]\n'
        f"}}\n"
        f"```\n"
    )


def build_resolver_prompt(
    agent: AgentConfig,
    step: int,
    rules: list[SimRule] | None = None,
    state: dict | None = None,
    narrative: str | None = None,
    proposals: list[dict] | None = None,
    critiques: list[dict] | None = None,
    wildcard: dict | None = None,
    conflicts: list | None = None,
) -> str:
    logger.debug(
        "prompt.build_resolver",
        agent=agent.name,
        step=step,
        embedded_state=state is not None,
    )
    rules_block = _format_rules(rules or [], agent.name, agent.role.value)
    wildcard_block = _format_wildcard(wildcard)

    if state is not None:
        proposals_json = json.dumps(proposals or [], indent=2)

        if critiques:
            evaluation_block = (
                f"## Constraint Evaluations for Step {step}\n```json\n"
                f"{json.dumps(critiques, indent=2)}\n```\n\n"
            )
            instruction_preamble = (
                "Synthesize the proposals into a single coherent outcome for this\n"
                "time step. Consider the constraint evaluations when resolving\n"
                "conflicts between proposals. Weight proposals by their plausibility\n"
                "as assessed by constraint evaluators.\n\n"
            )
        elif conflicts:
            evaluation_block = f"\n{_format_conflicts(conflicts)}\n"
            instruction_preamble = (
                "No constraint evaluation was performed this step. Evaluate\n"
                "plausibility yourself. The conflicts listed above were detected\n"
                "between proposals and MUST be explicitly resolved.\n\n"
            )
        else:
            evaluation_block = ""
            instruction_preamble = (
                "Synthesize the proposals into a single coherent outcome for this\ntime step.\n\n"
            )

        return (
            f"You are **{agent.name}**, the resolver agent in a world simulation.\n\n"
            f"## Your Perspective\n{agent.perspective}\n\n"
            f"## Current World State\n```json\n{json.dumps(state, indent=2)}\n```\n\n"
            f"## Narrative History\n{narrative or '(No narrative yet.)'}\n\n"
            f"## Proposals for Step {step}\n```json\n{proposals_json}\n```\n\n"
            f"{evaluation_block}"
            f"{rules_block}"
            f"{wildcard_block}"
            f"\n## Instructions\n"
            f"{instruction_preamble}"
            f"The `state_delta` will be deep-merged into the current state. Only include\n"
            f"fields that change. Keep the narrative under 200 words — write as a\n"
            f"historical account, not a technical description.\n\n"
            f"Respond with ONLY a JSON object (no markdown fences, no explanation):\n"
            f'{{"state_delta": {{"path.to.field": "new_value"}}, '
            f'"narrative": "What happened (under 200 words)", '
            f'"reasoning": "Brief conflict resolution rationale"}}\n'
        )

    return (
        f"You are **{agent.name}**, the resolver agent in a world simulation.\n\n"
        f"## Your Perspective\n{agent.perspective}\n\n"
        f"{rules_block}\n"
        f"## Instructions\n"
        f"1. Read the current world state from `board/state.json`\n"
        f"2. Read the narrative history from `board/narrative.md`\n"
        f"3. Read ALL proposals in `proposals/` for step {step:03d}\n"
        f"4. Read ALL evaluations in `critiques/` for step {step:03d}\n\n"
        f"Check if a wildcard event file exists at `board/wildcard_step_{step:03d}.json`.\n"
        f"If present, ensure the resolution fully accounts for the wildcard's impact,\n"
        f"including applying its `state_impact` and any cascading effects.\n\n"
        f"Synthesize the proposals and evaluations into a single coherent outcome for this\n"
        f"time step. Resolve conflicts between proposals. Weight proposals by their\n"
        f"plausibility as assessed by constraint evaluators.\n\n"
        f"5. Write your resolution as a JSON file to `resolutions/step_{step:03d}_resolution.json`\n\n"
        f"The JSON must have this structure:\n"
        f"```json\n"
        f"{{\n"
        f'  "state_delta": {{\n'
        f'    "path.to.field": "new_value"\n'
        f"  }},\n"
        f'  "narrative": "A paragraph describing what happened this step and why",\n'
        f'  "reasoning": "Why you resolved conflicts this way"\n'
        f"}}\n"
        f"```\n\n"
        f"The `state_delta` will be deep-merged into the current state. Only include\n"
        f"fields that change. The narrative should be written as a historical account,\n"
        f"not a technical description.\n"
    )


def build_resampling_critic_prompt(
    state_or_criteria: dict | list[str],
    narrative_or_step: str | int | None = None,
    trajectory_summaries: list[dict] | None = None,
    *,
    step: int | None = None,
    state: dict | None = None,
    narrative: str | None = None,
) -> str:
    if step is not None and narrative_or_step is None:
        narrative_or_step = step
    if isinstance(state_or_criteria, dict):
        state_json = json.dumps(state_or_criteria, indent=2)
        summaries_json = json.dumps(trajectory_summaries or [], indent=2)
        narrative_text = narrative_or_step
        return (
            "You are a **resampling critic** in a particle-filtering world simulation.\n\n"
            "Your job is to evaluate a set of parallel trajectories and decide which are most\n"
            "promising (should be duplicated) and which are least promising (should be pruned).\n\n"
            f"## Current World State\n```json\n{state_json}\n```\n\n"
            f"## Narrative So Far\n{narrative_text}\n\n"
            "## Trajectory Summaries\n"
            "Each entry describes one trajectory's recent progress, fitness, and outcome so far.\n"
            f"```json\n{summaries_json}\n```\n\n"
            "## Instructions\n"
            "Evaluate each trajectory on:\n"
            "- **Plausibility**: Is the trajectory's progression realistic and internally consistent?\n"
            "- **Diversity**: Does it explore a meaningfully different region of the outcome space?\n"
            "- **Promise**: Is it trending toward an interesting or informative outcome?\n\n"
            "Return your assessment as JSON on stdout with this structure:\n"
            "```json\n"
            "{\n"
            '  "scores": [\n'
            "    {\n"
            '      "trajectory_id": 0,\n'
            '      "score": 0.85,\n'
            '      "reasoning": "Why this trajectory is or isn\'t promising"\n'
            "    }\n"
            "  ],\n"
            '  "recommendation": "Which trajectories to duplicate and which to prune",\n'
            '  "overall_assessment": "Brief assessment of trajectory diversity and quality"\n'
            "}\n"
            "```\n\n"
            "Score each trajectory from 0.0 (prune) to 1.0 (duplicate). Higher scores mean\n"
            "the trajectory should receive more copies in the resampled population.\n"
        )
    criteria = state_or_criteria
    if not isinstance(narrative_or_step, int):
        raise TypeError("A step number is required for criterion-based resampling prompts")
    critic_step = narrative_or_step
    criteria_lines = "\n".join(f"{i + 1}. {c}" for i, c in enumerate(criteria))
    if state is not None:
        context = (
            f"## Current World State\n```json\n{json.dumps(state, indent=2)}\n```\n\n"
            f"## Narrative So Far\n{narrative or '(none)'}\n\n"
        )
        instructions = "Return your result as JSON on stdout."
    else:
        context = ""
        instructions = (
            "Read the current world state from `board/state.json` and the narrative "
            "history from `board/narrative.md`. Write your result as a JSON file to "
            f"`critiques/resample_step_{critic_step:03d}.json`."
        )
    return f"""You are a **resampling critic** evaluating trajectory quality at step {critic_step}.

{context}
## Instructions
For each criterion below, score 0 (no) or 1 (yes):

{criteria_lines}

{instructions}

The JSON must have this structure:
```json
{{
  "scores": [0, 1, 1, ...],
  "total": 4,
  "notes": "Brief explanation of your scoring"
}}
```

The `scores` array must have exactly {len(criteria)} elements (one per criterion above).
The `total` must equal the sum of the scores array.
"""


def build_system_prompt(
    agent: AgentConfig,
    rules: list[SimRule] | None = None,
    trajectory_id: int | None = None,
    diversity_lenses: list[str] | None = None,
) -> str:
    """Build the static, cacheable system prompt for an agent (identity, perspective, rules)."""
    role_desc = {
        AgentRole.ACTOR: "an actor agent",
        AgentRole.CONSTRAINT_EVALUATOR: "a constraint evaluator agent",
        AgentRole.RESOLVER: "the resolver agent",
        AgentRole.RESAMPLING_CRITIC: "a resampling critic",
    }.get(agent.role, "an agent")

    parts = [f"You are **{agent.name}**, {role_desc} in a world simulation."]
    if agent.role == AgentRole.ACTOR and trajectory_id is not None:
        parts.append(_diversity_prefix(trajectory_id, diversity_lenses or None))
    parts.append(f"## Your Perspective\n{agent.perspective}")
    rules_block = _format_rules(rules or [], agent.name, agent.role.value)
    if rules_block:
        parts.append(rules_block.strip())
    return "\n\n".join(parts)


def build_prompt_parts(
    agent: AgentConfig,
    step: int,
    rules: list[SimRule] | None = None,
    interaction_context: str = "",
    trajectory_id: int | None = None,
    diversity_lenses: list[str] | None = None,
    **kwargs: Unpack[PromptContext],
) -> tuple[str, str]:
    """Return (system_prompt, user_prompt) split for provider prompt caching.

    Static identity, perspective, exploration lens, and governing rules go in
    ``system_prompt`` so providers can cache the prefix across steps.
    Dynamic per-step world state, narrative, wildcards, and proposals go in
    ``user_prompt``.
    """
    system_prompt = build_system_prompt(agent, rules, trajectory_id, diversity_lenses)
    state = kwargs.get("state")
    narrative = kwargs.get("narrative")
    wildcard = kwargs.get("wildcard")
    wildcard_block = _format_wildcard(wildcard)

    if state is None:
        # File-mode prompts are short and already omit state; keep full prompt in user turn.
        return "", build_prompt(
            agent,
            step,
            rules,
            interaction_context,
            trajectory_id,
            diversity_lenses,
            **kwargs,
        )

    if agent.role == AgentRole.ACTOR:
        interaction_block = f"\n{interaction_context}\n" if interaction_context else ""
        user_prompt = (
            f"## Simulation Step {step}\n\n"
            f"## Current World State\n```json\n{json.dumps(state, indent=2)}\n```\n\n"
            f"## Narrative History\n{narrative or '(No narrative yet.)'}\n"
            f"{interaction_block}"
            f"{wildcard_block}"
            f"\n## Instructions\n"
            f"Based on the current state, any active wildcard, and your perspective, propose\n"
            f"what happens next in this time step.\n\n"
            f"Respond with ONLY a JSON object (no markdown fences, no explanation):\n"
            f'{{"agent": "{agent.name}", "role": "actor", '
            f'"proposed_changes": {{"path.to.field": "new_value"}}, '
            f'"reasoning": "Brief explanation (under 100 words)", "confidence": 0.7}}\n\n'
            f"Only include fields you want to change. Keep reasoning concise.\n"
        )
        return system_prompt, user_prompt

    if agent.role == AgentRole.CONSTRAINT_EVALUATOR:
        proposals_json = json.dumps(kwargs.get("proposals") or [], indent=2)
        user_prompt = (
            f"## Current World State\n```json\n{json.dumps(state, indent=2)}\n```\n\n"
            f"## Narrative History\n{narrative or '(No narrative yet.)'}\n\n"
            f"## Proposals for Step {step}\n```json\n{proposals_json}\n```\n\n"
            f"{wildcard_block}"
            f"\n## Instructions\n"
            f"Evaluate proposals across these categories. Score each 0.0-1.0:\n"
            f"- **physical**: Are changes physically/scientifically possible?\n"
            f"- **consistency**: Do proposals contradict each other or the current state?\n"
            f"- **pacing**: Are changes plausible within one step_scale?\n"
            f"- **rules**: Do proposals respect the governing rules?\n\n"
            f"Be concise. List only critical issues.\n\n"
            f"Respond with ONLY a JSON object (no markdown fences):\n"
            f'{{"agent": "{agent.name}", "target_proposals": ["agent1", "agent2"], '
            f'"scores": {{"physical": 0.9, "consistency": 0.7, "pacing": 0.8, "rules": 1.0}}, '
            f'"plausibility": 0.8, '
            f'"issues": ["One-line issue"]}}\n'
        )
        return system_prompt, user_prompt

    if agent.role == AgentRole.RESOLVER:
        proposals_json = json.dumps(kwargs.get("proposals") or [], indent=2)
        critiques = kwargs.get("critiques")
        conflicts = kwargs.get("conflicts")
        if critiques:
            evaluation_block = (
                f"## Constraint Evaluations for Step {step}\n```json\n"
                f"{json.dumps(critiques, indent=2)}\n```\n\n"
            )
            instruction_preamble = (
                "Synthesize the proposals into a single coherent outcome for this\n"
                "time step. Consider the constraint evaluations when resolving\n"
                "conflicts between proposals. Weight proposals by their plausibility\n"
                "as assessed by constraint evaluators.\n\n"
            )
        elif conflicts:
            evaluation_block = f"\n{_format_conflicts(conflicts)}\n"
            instruction_preamble = (
                "No constraint evaluation was performed this step. Evaluate\n"
                "plausibility yourself. The conflicts listed above were detected\n"
                "between proposals and MUST be explicitly resolved.\n\n"
            )
        else:
            evaluation_block = ""
            instruction_preamble = (
                "Synthesize the proposals into a single coherent outcome for this\ntime step.\n\n"
            )
        user_prompt = (
            f"## Current World State\n```json\n{json.dumps(state, indent=2)}\n```\n\n"
            f"## Narrative History\n{narrative or '(No narrative yet.)'}\n\n"
            f"## Proposals for Step {step}\n```json\n{proposals_json}\n```\n\n"
            f"{evaluation_block}"
            f"{wildcard_block}"
            f"\n## Instructions\n"
            f"{instruction_preamble}"
            f"The `state_delta` will be deep-merged into the current state. Only include\n"
            f"fields that change. Keep the narrative under 200 words — write as a\n"
            f"historical account, not a technical description.\n\n"
            f"Respond with ONLY a JSON object (no markdown fences, no explanation):\n"
            f'{{"state_delta": {{"path.to.field": "new_value"}}, '
            f'"narrative": "What happened (under 200 words)", '
            f'"reasoning": "Brief conflict resolution rationale"}}\n'
        )
        return system_prompt, user_prompt

    raise ValueError(f"Unsupported role for prompt parts: {agent.role}")


def build_prompt(
    agent: AgentConfig,
    step: int,
    rules: list[SimRule] | None = None,
    interaction_context: str = "",
    trajectory_id: int | None = None,
    diversity_lenses: list[str] | None = None,
    **kwargs: Unpack[PromptContext],
) -> str:
    if agent.role == AgentRole.ACTOR:
        return build_actor_prompt(
            agent,
            step,
            rules,
            interaction_context,
            trajectory_id,
            state=kwargs.get("state"),
            narrative=kwargs.get("narrative"),
            wildcard=kwargs.get("wildcard"),
            diversity_lenses=diversity_lenses,
        )
    elif agent.role == AgentRole.CONSTRAINT_EVALUATOR:
        return build_constraint_evaluator_prompt(
            agent,
            step,
            rules,
            state=kwargs.get("state"),
            narrative=kwargs.get("narrative"),
            proposals=kwargs.get("proposals"),
            wildcard=kwargs.get("wildcard"),
        )
    elif agent.role == AgentRole.RESOLVER:
        return build_resolver_prompt(
            agent,
            step,
            rules,
            state=kwargs.get("state"),
            narrative=kwargs.get("narrative"),
            proposals=kwargs.get("proposals"),
            critiques=kwargs.get("critiques"),
            wildcard=kwargs.get("wildcard"),
            conflicts=kwargs.get("conflicts"),
        )
    elif agent.role == AgentRole.RESAMPLING_CRITIC:
        raise ValueError(
            "RESAMPLING_CRITIC must be invoked via build_resampling_critic_prompt() directly, "
            "not through build_prompt(), because it requires state, narrative, and trajectory_summaries parameters"
        )
    raise ValueError(f"Unknown role: {agent.role}")


def parse_proposal(workspace: Path, agent_name: str, step: int) -> Proposal | None:
    path = workspace / "proposals" / f"step_{step:03d}_{agent_name}.json"
    if not path.exists():
        logger.warning("Proposal file missing: %s", path)
        return None
    try:
        with open(path) as f:
            result = Proposal.model_validate_json(f.read())
        logger.debug("parse.proposal.success", agent_name=agent_name, step=step)
        return result
    except (ValueError, OSError, KeyError) as e:
        logger.warning("Failed to parse proposal %s: %s", path.name, e)
        return None


def parse_critique(workspace: Path, agent_name: str, step: int) -> Critique | None:
    path = workspace / "critiques" / f"step_{step:03d}_{agent_name}.json"
    if not path.exists():
        logger.warning("Critique file missing: %s", path)
        return None
    try:
        with open(path) as f:
            result = Critique.model_validate_json(f.read())
        logger.debug("parse.critique.success", agent_name=agent_name, step=step)
        return result
    except (ValueError, OSError, KeyError) as e:
        logger.warning("Failed to parse critique %s: %s", path.name, e)
        return None


def parse_resolution(workspace: Path, step: int) -> Resolution | None:
    path = workspace / "resolutions" / f"step_{step:03d}_resolution.json"
    if not path.exists():
        logger.warning("Resolution file missing: %s", path)
        return None
    try:
        with open(path) as f:
            result = Resolution.model_validate_json(f.read())
        logger.debug("parse.resolution.success", step=step)
        return result
    except (ValueError, OSError, KeyError) as e:
        logger.warning("Failed to parse resolution %s: %s", path.name, e)
        return None


def _extract_balanced_json_object(text: str) -> str | None:
    """Scan for the first balanced JSON object inside prose text."""
    start = text.find("{")
    while start != -1:
        depth = 0
        in_string = False
        escaped = False
        for i in range(start, len(text)):
            ch = text[i]
            if in_string:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_string = False
                continue
            if ch == '"':
                in_string = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = text[start : i + 1]
                    try:
                        json.loads(candidate)
                        return candidate
                    except (json.JSONDecodeError, ValueError):
                        break
        start = text.find("{", start + 1)
    return None


def _extract_json_from_text(text: str) -> str | None:
    """Try to extract JSON from text, handling markdown code blocks and surrounding prose."""
    text = text.strip()
    if not text:
        return None
    try:
        json.loads(text)
        return text
    except (json.JSONDecodeError, ValueError):
        pass
    for match in re.finditer(r"```(?:json)?\s*\n?(.*?)\n?```", text, re.DOTALL):
        candidate = match.group(1).strip()
        try:
            json.loads(candidate)
            return candidate
        except (json.JSONDecodeError, ValueError):
            continue
    return _extract_balanced_json_object(text)


def parse_proposal_from_text(text: str, agent_name: str) -> Proposal | None:
    extracted = _extract_json_from_text(text)
    if extracted is None:
        logger.warning("parse.proposal_from_text.no_json", agent_name=agent_name)
        return None
    try:
        return Proposal.model_validate_json(extracted)
    except (ValueError, KeyError) as e:
        logger.warning("parse.proposal_from_text.invalid", agent_name=agent_name, error=str(e))
        return None


def parse_critique_from_text(text: str, agent_name: str) -> Critique | None:
    extracted = _extract_json_from_text(text)
    if extracted is None:
        logger.warning("parse.critique_from_text.no_json", agent_name=agent_name)
        return None
    try:
        return Critique.model_validate_json(extracted)
    except (ValueError, KeyError) as e:
        logger.warning("parse.critique_from_text.invalid", agent_name=agent_name, error=str(e))
        return None


def parse_resolution_from_text(text: str) -> Resolution | None:
    extracted = _extract_json_from_text(text)
    if extracted is None:
        logger.warning("parse.resolution_from_text.no_json")
        return None
    try:
        return Resolution.model_validate_json(extracted)
    except (ValueError, KeyError) as e:
        logger.warning("parse.resolution_from_text.invalid", error=str(e))
        return None


def parse_resampling_score(
    workspace: Path, step: int, trajectory_id: int
) -> ResamplingScore | None:
    path = workspace / "critiques" / f"resample_step_{step:03d}.json"
    if not path.exists():
        logger.warning("Resampling score file missing: %s", path)
        return None
    try:
        with open(path) as f:
            data = json.load(f)
        return ResamplingScore(
            trajectory_id=trajectory_id,
            scores=data["scores"],
            total=data["total"],
            notes=data.get("notes", ""),
        )
    except (ValueError, OSError, KeyError) as e:
        logger.warning("Failed to parse resampling score %s: %s", path.name, e)
        return None


def parse_resampling_score_from_text(
    text: str, trajectory_id: int, criteria_count: int
) -> ResamplingScore | None:
    extracted = _extract_json_from_text(text)
    if extracted is None:
        logger.warning("parse.resampling_score_from_text.no_json", trajectory_id=trajectory_id)
        return None
    try:
        data = json.loads(extracted)
        score = ResamplingScore(
            trajectory_id=trajectory_id,
            scores=data["scores"],
            total=data["total"],
            notes=data.get("notes", ""),
        )
        if (
            len(score.scores) != criteria_count
            or any(value not in (0, 1) for value in score.scores)
            or score.total != sum(score.scores)
        ):
            raise ValueError("scores must contain one 0/1 value per criterion and sum to total")
        return score
    except (ValueError, KeyError, TypeError) as exc:
        logger.warning(
            "parse.resampling_score_from_text.invalid",
            trajectory_id=trajectory_id,
            error=str(exc),
        )
        return None
