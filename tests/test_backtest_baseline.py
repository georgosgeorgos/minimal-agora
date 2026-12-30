"""Backtests must not tell agents the answer, and must report a baseline to beat."""

from __future__ import annotations

import json
from pathlib import Path

from minimal_agora.agents import get_default_provider, set_default_provider
from minimal_agora.backtest import run_backtest_suite
from minimal_agora.providers.protocol import AgentInvocationResult

SUITE = (
    Path(__file__).resolve().parent.parent / "scenarios" / "examples" / "historical_backtest.yaml"
)
SECRETS = ("cuban", "deescalation", "liquidity-contagion", "open-web")


class Recorder:
    supports_workspace_io = False

    def __init__(self) -> None:
        self.seen: list[str] = []

    async def invoke(
        self, prompt, workspace, timeout=300, model=None, temperature=None, system_prompt=None
    ):
        self.seen.append(f"{system_prompt or ''}\n{prompt}\n{workspace}")
        output = "{}"
        if "A simulation has ended" in prompt:
            output = json.dumps({"outcome": "diplomatic_treaty"})
        if "Estimate the probability" in prompt:
            output = json.dumps({"probabilities": {"diplomatic_treaty": 3, "open_conflict": 1}})
        return AgentInvocationResult(output=output)


def test_agents_never_see_case_names_and_baselines_are_scored(tmp_path: Path):
    recorder, previous = Recorder(), get_default_provider()
    set_default_provider(recorder)
    try:
        summary = run_backtest_suite(SUITE, tmp_path, n_trajectories=1, steps=1, baseline=True)
    finally:
        set_default_provider(previous)

    assert recorder.seen
    for text in recorder.seen:
        relative = text.replace(str(tmp_path), "")
        assert not any(secret in relative.lower() for secret in SECRETS), relative

    first = summary["cases"][0]["baselines"]
    assert first["single_model"]["p_actual"] == 0.75
    assert first["uniform"]["p_actual"] < 0.5
    assert set(summary["baseline_metrics"]) == {"uniform", "single_model"}
    assert "## Baselines" in (tmp_path / "backtest_report.md").read_text()


def test_mock_backtest_reports_only_the_uniform_baseline(tmp_path: Path):
    summary = run_backtest_suite(SUITE, tmp_path, n_trajectories=1, steps=1, mock=True)
    assert set(summary["baseline_metrics"]) == {"uniform"}


def test_runs_that_meet_no_condition_are_flagged(tmp_path: Path):
    """A run where nothing happens must not read as a confident forecast."""
    recorder, previous = Recorder(), get_default_provider()
    set_default_provider(recorder)
    try:
        summary = run_backtest_suite(SUITE, tmp_path, n_trajectories=1, steps=1)
    finally:
        set_default_provider(previous)

    assert all("1/1 runs met no outcome condition" in c["fallback_note"] for c in summary["cases"])
    assert "## Fallback outcomes" in (tmp_path / "backtest_report.md").read_text()


def test_judge_scores_runs_without_replacing_flag_scores(tmp_path: Path):
    recorder, previous = Recorder(), get_default_provider()
    set_default_provider(recorder)
    try:
        summary = run_backtest_suite(SUITE, tmp_path, n_trajectories=1, steps=1, judge=True)
    finally:
        set_default_provider(previous)

    first = summary["cases"][0]
    assert first["baselines"]["simulation_judged"]["p_actual"] == 1.0
    assert first["top_outcome"] == "frozen_standoff"
    judged = [t for t in recorder.seen if "A simulation has ended" in t]
    assert judged and not any(
        secret in t.lower().replace(str(tmp_path), "") for t in judged for secret in SECRETS
    )
