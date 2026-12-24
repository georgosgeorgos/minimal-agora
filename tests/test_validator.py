from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from minimal_agora.models import (
    AgentConfig,
    AgentRole,
    OutcomeClass,
    OutcomeConfig,
    Scenario,
    SimMode,
    TerminationCondition,
    WildcardEvent,
)
from minimal_agora.validator import (
    estimate_scenario_cost,
    validate_scenario,
    validate_scenario_file,
)


class TestScenarioValidator:
    def test_valid_scenario_passes_cleanly_with_cost_estimates(self) -> None:
        scenario = Scenario(
            name="clean-test",
            mode=SimMode.COUNTERFACTUAL,
            n_trajectories=4,
            step_budget=20,
            review_interval=5,
            prompt_caching=True,
            initial_state={"world": {"stability": 0.6, "breakthrough": False}},
            agents=[
                AgentConfig(role=AgentRole.ACTOR, name="a1", perspective="Drive change."),
                AgentConfig(role=AgentRole.ACTOR, name="a2", perspective="Maintain balance."),
                AgentConfig(
                    role=AgentRole.CONSTRAINT_EVALUATOR, name="ev1", perspective="Check rules."
                ),
                AgentConfig(role=AgentRole.RESOLVER, name="res1", perspective="Synthesize."),
            ],
            wildcards_enabled=True,
            wildcards=[
                WildcardEvent(name="shock", probability=1.0, description="External shock"),
            ],
            outcome=OutcomeConfig(
                question="Does breakthrough occur?",
                classifier=[
                    OutcomeClass(
                        name="breakthrough",
                        condition=TerminationCondition(field="world.breakthrough", equals=True),
                    ),
                    OutcomeClass(name="stagnation", default=True),
                ],
            ),
        )

        report = validate_scenario(scenario)
        assert report.valid is True
        assert report.issues == []
        assert report.n_actors == 2
        assert report.n_evaluators == 1
        assert report.n_resolvers == 1
        assert report.n_state_fields == 2
        assert len(report.cost_estimates) == 2
        for est in report.cost_estimates:
            assert est.estimated_calls > 0
            assert est.estimated_cache_read_tokens > 0
            assert est.cached_cost_usd < est.uncached_cost_usd
            assert est.cache_savings_pct > 0

    def test_detects_missing_actors_and_schema_field_typos(self) -> None:
        scenario = Scenario(
            name="broken-test",
            mode=SimMode.COUNTERFACTUAL,
            n_trajectories=2,
            step_budget=10,
            initial_state={"world": {"stability": 0.5}},
            agents=[],
            termination={
                "max_steps": 10,
                "conditions": [{"field": "world.typo_field", "equals": 1}],
            },
            wildcards_enabled=True,
            wildcards=[WildcardEvent(name="bad_wc", probability=-0.5)],
            outcome=OutcomeConfig(
                question="Q",
                classifier=[
                    OutcomeClass(
                        name="win",
                        condition=TerminationCondition(field="world.missing_field", equals=True),
                    )
                ],
            ),
        )

        report = validate_scenario(scenario)
        assert report.valid is False
        errors = [i for i in report.issues if i.severity == "error"]
        warnings = [i for i in report.issues if i.severity == "warning"]
        assert any("at least one actor" in e.message for e in errors)
        assert any("negative probability" in e.message for e in errors)
        assert any("typo_field" in w.message for w in warnings)
        assert any("missing_field" in w.message for w in warnings)
        assert any("default: true" in w.message for w in warnings)

    def test_prompt_caching_off_yields_zero_cache_savings(self) -> None:
        scenario = Scenario(
            name="uncached",
            mode=SimMode.COUNTERFACTUAL,
            n_trajectories=3,
            step_budget=10,
            prompt_caching=False,
            initial_state={"x": 1},
            agents=[AgentConfig(role=AgentRole.ACTOR, name="a", perspective="p")],
        )
        est = estimate_scenario_cost(scenario, "claude-sonnet-4-20250514")
        assert est.estimated_cache_read_tokens == 0
        assert est.cache_savings_usd == 0.0
        assert est.cached_cost_usd == est.uncached_cost_usd

    def test_example_scenarios_validate_without_errors(self) -> None:
        from minimal_agora.backtest import load_backtest_config

        examples_dir = Path(__file__).parent.parent / "scenarios" / "examples"
        for yaml_file in sorted(examples_dir.glob("*.yaml")):
            if yaml_file.name.endswith("_backtest.yaml"):
                cfg = load_backtest_config(yaml_file)
                assert cfg.cases
                continue
            report = validate_scenario_file(yaml_file)
            assert report.valid is True, f"{yaml_file.name} failed validation: {report.issues}"


class TestInitAndValidateCLI:
    def test_init_scaffolds_clean_scenario_that_passes_strict_validate(
        self, tmp_path: Path
    ) -> None:
        scenario_path = tmp_path / "my_world.yaml"
        init_proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "minimal_agora.cli",
                "init",
                "my_world",
                "-o",
                str(scenario_path),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert init_proc.returncode == 0, init_proc.stderr
        assert scenario_path.is_file()

        val_proc = subprocess.run(
            [
                sys.executable,
                "-m",
                "minimal_agora.cli",
                "validate",
                str(scenario_path),
                "--strict",
                "--format",
                "json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        assert val_proc.returncode == 0, val_proc.stdout + val_proc.stderr
        payload = json.loads(val_proc.stdout)
        assert payload["valid"] is True
        assert payload["issues"] == []
        assert payload["prompt_caching"] is True
        assert payload["schema_policy"] == "reject_type_mismatch"
        assert len(payload["cost_estimates"]) == 2
