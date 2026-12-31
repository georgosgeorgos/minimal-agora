"""Every rule in the example scenarios must reach at least one agent."""

from pathlib import Path

import pytest

from minimal_agora.agents import _format_rules
from minimal_agora.scenario import load_scenario

EXAMPLES = [
    p
    for p in sorted(Path("scenarios/examples").glob("*.yaml"))
    if p.name != "historical_backtest.yaml"
]


@pytest.mark.parametrize("path", EXAMPLES, ids=lambda p: p.stem)
def test_every_rule_reaches_an_agent(path):
    scenario = load_scenario(path)
    agents = [*scenario.agents, *(a for e in scenario.entities for a in e.agents)]
    for rule in scenario.rules:
        assert any(_format_rules([rule], a.name, a.role.value) for a in agents), rule.name
