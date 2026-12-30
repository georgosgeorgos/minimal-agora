"""Resampling steers where compute goes; it must not change the reported probabilities."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from minimal_agora import runner
from minimal_agora.analysis import aggregate_outcomes, compare_runs, weighted_rates
from minimal_agora.models import (
    OutcomeClass,
    OutcomeConfig,
    ResamplingConfig,
    Scenario,
    SimMode,
    Step,
    TerminationCondition,
)


def test_favoured_particles_are_down_weighted(monkeypatch, tmp_path: Path):
    """One of four particles is a 'yes'. The critic loves it and it gets cloned."""
    scenario = Scenario(
        name="biased-resampling",
        mode=SimMode.COUNTERFACTUAL,
        n_trajectories=4,
        step_budget=3,
        initial_state={"yes": False},
        resampling=ResamplingConfig(interval=2, min_particles=2, ess_threshold=1.0),
        outcome=OutcomeConfig(
            question="yes?",
            classifier=[
                OutcomeClass(name="yes", condition=TerminationCondition(field="yes", equals=True)),
                OutcomeClass(name="no", default=True),
            ],
        ),
    )

    async def fake_step(scenario, board, step_num, timeout, *, trajectory_id, **kwargs):
        before = board.read_state()
        after = {"yes": trajectory_id == 0 if step_num == 0 else before["yes"]}
        board.write_state(after)
        return Step(step_number=step_num, state_before=before, state_after=after)

    async def favour_yes(scenario, workspaces, step, timeout, agent_semaphore):
        return [0.7, 0.1, 0.1, 0.1]

    monkeypatch.setattr(runner, "_run_step", fake_step)
    monkeypatch.setattr(runner, "score_particles", favour_yes)
    monkeypatch.setattr(runner, "_resampling_offset", lambda rng: 0.5)

    trajectories = asyncio.run(runner.run_particle_filter(scenario, tmp_path))
    result = aggregate_outcomes(trajectories, "yes?")

    assert result.outcomes == {"yes": 3, "no": 1}  # raw particle counts
    assert result.outcome_rates["yes"] == pytest.approx(0.3)  # 3*(1/0.7) vs 1*(1/0.1)
    assert result.outcome_rates["no"] == pytest.approx(0.7)
    assert result.effective_sample_size < 2  # three clones are not three observations
    low, high = result.outcome_rates_ci["yes"]
    assert high - low > 0.5

    rates, _ = weighted_rates(trajectories)
    assert rates["yes"] == pytest.approx(0.3)
    comparison = compare_runs(trajectories, trajectories)
    by_cat = {c["category"]: c for c in comparison.outcome_comparisons}
    assert by_cat["yes"]["rate_a"] == pytest.approx(0.3)
