"""Tests for CostBudgetTracker (--max-cost-usd) and historical backtesting."""

from __future__ import annotations

import asyncio
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import pytest

from minimal_agora.agents import get_default_provider, set_default_provider
from minimal_agora.analysis import aggregate_outcomes, format_report, save_report
from minimal_agora.backtest import (
    compute_expected_calibration_error,
    run_backtest_suite,
    score_prediction,
)
from minimal_agora.loop import CostBudgetTracker
from minimal_agora.models import (
    AgentConfig,
    AgentRole,
    Critique,
    OutcomeClass,
    OutcomeConfig,
    Proposal,
    Resolution,
    Scenario,
    SimMode,
    TerminationCondition,
)
from minimal_agora.providers.protocol import AgentInvocationResult
from minimal_agora.runner import run_batch

BACKTEST_EXAMPLE = (
    Path(__file__).resolve().parent.parent / "scenarios" / "examples" / "historical_backtest.yaml"
)


class _BudgetMockProvider:
    """Minimal mock provider returning valid JSON payloads and non-zero token usage."""

    supports_workspace_io = False

    def __init__(self) -> None:
        self.call_count = 0

    async def invoke(
        self,
        prompt: str,
        workspace: Path,
        timeout: int = 300,
        model: str | None = None,
        temperature: float | None = None,
        system_prompt: str | None = None,
    ) -> AgentInvocationResult:
        self.call_count += 1
        name_match = re.search(r"You are \*\*(\w+)\*\*", prompt)
        agent_name = name_match.group(1) if name_match else "agent"
        step_match = (
            re.search(r"Simulation Step (\d+)", prompt)
            or re.search(r"Proposals for Step (\d+)", prompt)
            or re.search(r"step_(\d{3})", prompt)
        )
        step_num = int(step_match.group(1)) if step_match else 0

        if "an actor agent" in prompt:
            output = Proposal(
                agent=agent_name,
                role=AgentRole.ACTOR,
                proposed_changes={"time": {"step": step_num + 1}},
                reasoning="Budget test actor proposal",
                confidence=0.8,
            ).model_dump_json()
        elif "a constraint evaluator agent" in prompt:
            output = Critique(
                agent=agent_name,
                target_proposals=[agent_name],
                assessment="Plausible",
                plausibility=0.9,
                issues=[],
            ).model_dump_json()
        elif "the resolver agent" in prompt:
            output = Resolution(
                state_delta={"time": {"step": step_num + 1}},
                narrative=f"Step {step_num} resolved.",
                reasoning="Resolved cleanly.",
            ).model_dump_json()
        else:
            output = "Mock response"

        return AgentInvocationResult(
            output=output,
            tokens_used=150,
            model=model or "mock-model",
            input_tokens=100,
            output_tokens=50,
        )


def _budget_test_scenario() -> Scenario:
    return Scenario(
        name="budget-circuit-breaker-test",
        mode=SimMode.COUNTERFACTUAL,
        n_trajectories=4,
        step_budget=3,
        initial_state={"time": {"step": 0}},
        agents=[
            AgentConfig(role=AgentRole.ACTOR, name="actor_1", perspective="Actor"),
            AgentConfig(
                role=AgentRole.CONSTRAINT_EVALUATOR,
                name="critic_1",
                perspective="Critic",
            ),
            AgentConfig(role=AgentRole.RESOLVER, name="judge_1", perspective="Judge"),
        ],
        termination={"max_steps": 3},
        outcome=OutcomeConfig(
            question="Did the simulation complete?",
            classifier=[
                OutcomeClass(
                    name="progressed",
                    condition=TerminationCondition(field="time.step", greater_than=0),
                ),
                OutcomeClass(name="stalled", default=True),
            ],
        ),
    )


def test_cost_budget_tracker_and_report_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for bad_cap in (0.0, -1.5, float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValueError):
            CostBudgetTracker(max_cost_usd=bad_cap)

    unbounded = CostBudgetTracker(max_cost_usd=None)
    assert not unbounded.add_cost(999.0)
    assert unbounded.is_exceeded is False

    unit_tracker = CostBudgetTracker(max_cost_usd=0.10)
    assert unit_tracker.is_exceeded is False
    assert unit_tracker.add_cost(0.04) is False
    assert unit_tracker.spent_usd == pytest.approx(0.04)
    assert unit_tracker.is_exceeded is False
    assert unit_tracker.add_cost(0.06) is True
    assert unit_tracker.is_exceeded is True
    unit_tracker.halted_trajectories = 1
    unit_tracker.skipped_trajectories = 2
    assert unit_tracker.to_dict() == {
        "max_cost_usd": 0.10,
        "spent_usd": 0.1,
        "budget_exceeded": True,
        "halted_trajectories": 1,
        "skipped_trajectories": 2,
    }

    monkeypatch.setattr("minimal_agora.loop.estimate_token_cost", lambda *args, **kwargs: 0.05)

    original_provider = get_default_provider()
    set_default_provider(_BudgetMockProvider())
    try:
        scenario = _budget_test_scenario()
        budget = CostBudgetTracker(max_cost_usd=0.04)
        trajectories = asyncio.run(
            run_batch(
                scenario,
                tmp_path / "batch_run",
                concurrency=1,
                budget=budget,
            )
        )
    finally:
        set_default_provider(original_provider)

    assert budget.is_exceeded is True
    assert budget.halted_trajectories + budget.skipped_trajectories >= 1
    total_steps = sum(len(t.steps) for t in trajectories)
    assert total_steps < 4 * 3

    result = aggregate_outcomes(
        trajectories,
        question=scenario.outcome.question if scenario.outcome else "",
        budget_status=budget.to_dict(),
    )
    report_path = save_report(result, tmp_path / "batch_run")
    report_data = json.loads(report_path.read_text(encoding="utf-8"))
    assert report_data["budget_status"]["budget_exceeded"] is True
    assert report_data["budget_status"]["max_cost_usd"] == 0.04

    formatted = format_report(result)
    assert "Budget circuit-breaker triggered" in formatted


def test_score_prediction_and_ece() -> None:
    perfect = score_prediction({"treaty": 1.0}, "treaty")
    assert perfect["brier_score"] == 0.0
    assert perfect["log_loss"] < 0.001
    assert perfect["calibration_error"] == 0.0
    assert perfect["top_hit"] is True

    wrong = score_prediction({"conflict": 1.0}, "treaty")
    assert wrong["brier_score"] == 2.0
    assert math.isfinite(wrong["log_loss"])
    assert wrong["log_loss"] > 10.0
    assert wrong["calibration_error"] == 1.0
    assert wrong["top_hit"] is False

    uniform = score_prediction({"a": 0.5, "b": 0.5}, "a")
    assert uniform["brier_score"] == 0.5
    assert uniform["calibration_error"] == 0.5

    assert compute_expected_calibration_error([{"top_prob": 1.0, "top_hit": True}]) == 0.0
    assert compute_expected_calibration_error([{"top_prob": 1.0, "top_hit": False}]) == 1.0
    assert compute_expected_calibration_error([perfect]) == 0.0
    assert compute_expected_calibration_error([wrong]) == 1.0


def test_run_backtest_suite_on_curated_historical_example(tmp_path: Path) -> None:
    bt_dir = tmp_path / "bt"
    summary = run_backtest_suite(
        BACKTEST_EXAMPLE,
        bt_dir,
        n_trajectories=3,
        steps=4,
        mock=True,
        seed=42,
    )

    assert (bt_dir / "backtest_report.md").is_file()
    assert (bt_dir / "backtest_summary.json").is_file()

    metrics = summary["metrics"]
    assert metrics["n_cases"] == 3
    assert len(summary["cases"]) == 3
    for key in (
        "mean_brier_score",
        "mean_log_loss",
        "expected_calibration_error",
        "top1_hit_rate",
    ):
        assert key in metrics

    for case in summary["cases"]:
        lo, hi = case["actual_ci_95"]
        assert 0.0 <= lo <= case["p_actual"] <= hi <= 1.0

    capped_dir = tmp_path / "bt_capped"
    capped = run_backtest_suite(
        BACKTEST_EXAMPLE,
        capped_dir,
        n_trajectories=3,
        steps=4,
        max_cost_usd=0.001,
        mock=True,
        seed=42,
    )
    assert capped["budget_status"] is not None
    assert capped["budget_status"]["budget_exceeded"] is True
    assert capped["metrics"]["n_cases"] < 3


def test_cli_backtest_mock_json_purity_and_errors(tmp_path: Path) -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "backtest",
            str(BACKTEST_EXAMPLE),
            "--mock",
            "-o",
            str(tmp_path / "cli_bt"),
            "-n",
            "2",
            "--steps",
            "3",
            "--format",
            "json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert proc.stderr == ""
    payload = json.loads(proc.stdout)
    assert payload["metrics"]["n_cases"] == 3

    text_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "backtest",
            str(BACKTEST_EXAMPLE),
            "--mock",
            "-o",
            str(tmp_path / "cli_bt_text"),
            "-n",
            "2",
            "--steps",
            "3",
            "--format",
            "text",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert text_proc.returncode == 0
    assert "Historical Backtest Complete" in text_proc.stdout
    assert "Mean Brier:" in text_proc.stdout
    assert "Mean Log-Loss:" in text_proc.stdout
    assert "ECE:" in text_proc.stdout

    err_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "backtest",
            str(tmp_path / "does_not_exist.yaml"),
            "--format",
            "json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert err_proc.returncode == 1
    err_payload = json.loads(err_proc.stdout)
    assert "error" in err_payload
