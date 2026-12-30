"""``--mock`` runs must go through the real engine, so they can catch regressions."""

from __future__ import annotations

from pathlib import Path

from minimal_agora import loop
from minimal_agora.models import Scenario
from minimal_agora.sweep import run_parameter_sweep
from minimal_agora.templates import build_scenario_template


def test_mock_sweep_runs_the_engine_loop(monkeypatch, tmp_path: Path):
    calls = []
    real = loop._resolve_and_apply_step

    async def spy(**kwargs):
        calls.append(kwargs["step_num"])
        return await real(**kwargs)

    monkeypatch.setattr(loop, "_resolve_and_apply_step", spy)
    config = build_scenario_template("offline", template="geopolitics")
    config.update(n_trajectories=2, step_budget=3, termination={"max_steps": 3})

    def run(out: Path):
        return run_parameter_sweep(
            Scenario.model_validate(config), {"prompt_caching": [True]}, out, mock=True, seed=5
        )

    first, second = run(tmp_path / "a"), run(tmp_path / "b")

    assert len(calls) == 12  # 2 runs x 2 trajectories x 3 steps
    assert first["runs"][0]["outcomes"] == second["runs"][0]["outcomes"]
