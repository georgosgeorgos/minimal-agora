"""Tell every agent what the simulation is about.

Without this an embedded agent sees only its name, a one-line perspective and the
state: not the question's subject, the date, or how much time is left.
"""

from __future__ import annotations

from minimal_agora.models import Scenario, SimRule

RULE_NAME = "briefing"


def briefing_rule(scenario: Scenario, step_num: int, max_steps: int) -> SimRule:
    lines = [scenario.description.strip()] if scenario.description else []
    others = ", ".join(agent.name for agent in scenario.agents)
    if others:
        lines.append(f"Participants: {others}.")
    left = max_steps - step_num - 1
    lines.append(f"This is step {step_num + 1} of {max_steps}; {left} remain after it.")
    schedule = [
        f"step {w.at_step + 1}: {w.description or w.name}"
        for w in scenario.wildcards
        if scenario.wildcards_enabled and w.at_step is not None and w.at_step >= step_num
    ]
    if schedule:
        lines.append("Known schedule: " + " ".join(schedule))
    return SimRule(name=RULE_NAME, description="\n".join(lines))


def with_briefing(scenario: Scenario, step_num: int, max_steps: int) -> Scenario:
    rule = briefing_rule(scenario, step_num, max_steps)
    return scenario.model_copy(update={"rules": [rule, *scenario.rules]})
