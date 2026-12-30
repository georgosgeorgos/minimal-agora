"""Regressions for wildcard increments, interval estimates and particle termination."""

from __future__ import annotations

import asyncio
import math
from pathlib import Path

from minimal_agora import runner
from minimal_agora.analysis import outcome_rate_with_ci
from minimal_agora.board import apply_state_impact
from minimal_agora.models import (
    ResamplingConfig,
    Scenario,
    SimMode,
    Step,
    Trajectory,
    TrajectoryOutcome,
)


def test_signed_number_strings_increment_numeric_fields():
    state = {"env": {"extinctions": 1, "level": 2.5, "biodiversity": "low", "flag": True}}
    impact = {"env": {"extinctions": "+1", "level": "-0.5", "biodiversity": "collapse"}}

    apply_state_impact(state, impact)
    apply_state_impact(state, {"env": {"extinctions": "+2", "new": "+3", "flag": "+1"}})

    assert state["env"] == {
        "extinctions": 4,
        "level": 2.0,
        "biodiversity": "collapse",
        "flag": "+1",
        "new": 3,
    }


def test_interval_is_finite_and_non_degenerate_when_all_runs_agree():
    for hits, n in ((0, 3), (5, 5), (1, 1)):
        trajectories = [
            Trajectory(
                scenario_name="x",
                trajectory_id=i,
                outcome=TrajectoryOutcome(
                    classification="yes" if i < hits else "no", final_step=0, final_state={}
                ),
            )
            for i in range(n)
        ]
        result = outcome_rate_with_ci(trajectories, "yes")
        assert math.isfinite(result["ci_lower"]) and math.isfinite(result["ci_upper"])
        assert result["ci_lower"] <= result["rate"] <= result["ci_upper"]
        assert result["ci_upper"] - result["ci_lower"] > 0.3


def test_terminated_particle_is_not_stepped_again(monkeypatch, tmp_path: Path):
    scenario = Scenario(
        name="particle-termination",
        mode=SimMode.COUNTERFACTUAL,
        n_trajectories=2,
        step_budget=4,
        initial_state={"done": False, "step": 0},
        termination={"conditions": [{"field": "done", "equals": True}]},
        resampling=ResamplingConfig(interval=10, min_particles=2),
    )

    async def fake_step(scenario, board, step_num, timeout, *, trajectory_id, **kwargs):
        before = board.read_state()
        after = {"done": trajectory_id == 0, "step": step_num + 1}
        board.write_state(after)
        return Step(step_number=step_num, state_before=before, state_after=after)

    monkeypatch.setattr(runner, "_run_step", fake_step)

    finished, running = asyncio.run(runner.run_particle_filter(scenario, tmp_path))

    assert len(finished.steps) == 1
    assert finished.outcome.final_state == {"done": True, "step": 1}
    assert len(running.steps) == 4
