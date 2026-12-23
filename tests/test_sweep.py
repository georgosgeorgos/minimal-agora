from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from minimal_agora.scenario import load_scenario
from minimal_agora.sweep import (
    _format_sweep_markdown,
    apply_scenario_overrides,
    compute_sweep_sensitivity,
    parse_sweep_value,
    parse_vary_specs,
    run_parameter_sweep,
)

REPO_ROOT = Path(__file__).parent.parent
INTELLIGENCE_SCENARIO = REPO_ROOT / "scenarios" / "examples" / "intelligence.yaml"


def test_parse_sweep_value_types() -> None:
    assert parse_sweep_value("true") is True
    assert parse_sweep_value("FALSE") is False
    assert parse_sweep_value(" True ") is True

    int_val = parse_sweep_value("42")
    assert int_val == 42
    assert type(int_val) is int

    neg_int = parse_sweep_value("-3")
    assert neg_int == -3
    assert type(neg_int) is int

    float_val = parse_sweep_value("0.75")
    assert float_val == pytest.approx(0.75)
    assert type(float_val) is float

    assert parse_sweep_value("strict") == "strict"
    assert parse_sweep_value("  custom_label ") == "custom_label"


def test_parse_vary_specs_valid_and_invalid() -> None:
    single = parse_vary_specs(["review_interval=1,5"])
    assert single == {"review_interval": [1, 5]}

    multi = parse_vary_specs(
        ["prompt_caching=true,false", "temperature_start=0.5,1.2", "schema_policy=warn,strict"]
    )
    assert multi == {
        "prompt_caching": [True, False],
        "temperature_start": [0.5, 1.2],
        "schema_policy": ["warn", "strict"],
    }

    with pytest.raises(ValueError):
        parse_vary_specs([])

    with pytest.raises(ValueError):
        parse_vary_specs(["badspec"])

    with pytest.raises(ValueError):
        parse_vary_specs(["=1,2"])

    with pytest.raises(ValueError):
        parse_vary_specs(["review_interval="])

    with pytest.raises(ValueError):
        parse_vary_specs(["review_interval= , "])

    with pytest.raises(ValueError, match="Duplicate"):
        parse_vary_specs(["review_interval=1,2", "review_interval=3,4"])


@pytest.mark.parametrize("raw", ["nan", "NaN", "inf", "-inf", "Infinity"])
def test_parse_sweep_value_rejects_non_finite(raw: str) -> None:
    with pytest.raises(ValueError, match="Non-finite"):
        parse_sweep_value(raw)


def test_apply_scenario_overrides() -> None:
    base = load_scenario(INTELLIGENCE_SCENARIO)
    orig_interval = base.review_interval
    orig_caching = base.prompt_caching
    orig_climate = base.initial_state["planet"]["climate"]

    updated = apply_scenario_overrides(
        base,
        {
            "review_interval": 12,
            "prompt_caching": False,
            "initial_state.planet.climate": "arid",
            "initial_state.environment.mass_extinctions": 2,
        },
    )

    assert updated.review_interval == 12
    assert updated.prompt_caching is False
    assert updated.initial_state["planet"]["climate"] == "arid"
    assert updated.initial_state["environment"]["mass_extinctions"] == 2

    # Base scenario remains unmodified
    assert base.review_interval == orig_interval
    assert base.prompt_caching == orig_caching
    assert base.initial_state["planet"]["climate"] == orig_climate

    with pytest.raises(ValueError, match="Unknown scenario field"):
        apply_scenario_overrides(base, {"nonexistent_field": 1})

    with pytest.raises(ValueError, match="Invalid dotted override path"):
        apply_scenario_overrides(base, {"initial_state..x": 1})

    with pytest.raises(TypeError, match="Cannot traverse non-dict"):
        apply_scenario_overrides(base, {"initial_state.planet.climate.sub": "x"})


def test_compute_sweep_sensitivity_empty_grid() -> None:
    result = compute_sweep_sensitivity([], ["x"])
    assert result["most_sensitive_parameter"] is None
    assert result["parameters"] == {}
    assert result["all_outcomes"] == []


def test_compute_sweep_sensitivity_cis_and_fisher_significance() -> None:
    sig_grid = [
        {
            "name": "r_high",
            "overrides": {"mode": "fast"},
            "n_trajectories": 10,
            "outcomes": {
                "success": {"count": 9, "rate": 0.9},
                "failure": {"count": 1, "rate": 0.1},
            },
            "leading_outcome": "success",
            "leading_rate": 0.9,
            "estimated_cost_usd": 0.12,
            "cache_hit_rate": 0.5,
        },
        {
            "name": "r_low",
            "overrides": {"mode": "slow"},
            "n_trajectories": 10,
            "outcomes": {
                "success": {"count": 1, "rate": 0.1},
                "failure": {"count": 9, "rate": 0.9},
            },
            "leading_outcome": "failure",
            "leading_rate": 0.9,
            "estimated_cost_usd": 0.25,
            "cache_hit_rate": 0.1,
        },
    ]
    sig_res = compute_sweep_sensitivity(sig_grid, ["mode"])
    param_sig = sig_res["parameters"]["mode"]
    assert param_sig["significant"] is True
    assert param_sig["min_p_value"] < 0.01
    assert len(param_sig["pairwise_tests"]) == 2
    for val in ("fast", "slow"):
        vstats = param_sig["values"][val]
        assert set(vstats["outcome_cis"]) == {"success", "failure"}
        assert len(vstats["cost_ci_95"]) == 2
        assert vstats["cost_ci_95"][0] <= vstats["mean_cost_usd"] <= vstats["cost_ci_95"][1]

    # Small-n noise shift (1/2 vs 0/2) should not be significant
    noise_grid = [
        {
            "name": "n_a",
            "overrides": {"mode": "a"},
            "n_trajectories": 2,
            "outcomes": {
                "success": {"count": 1, "rate": 0.5},
                "failure": {"count": 1, "rate": 0.5},
            },
            "leading_outcome": "success",
            "leading_rate": 0.5,
            "estimated_cost_usd": 0.05,
            "cache_hit_rate": 0.0,
        },
        {
            "name": "n_b",
            "overrides": {"mode": "b"},
            "n_trajectories": 2,
            "outcomes": {
                "success": {"count": 0, "rate": 0.0},
                "failure": {"count": 2, "rate": 1.0},
            },
            "leading_outcome": "failure",
            "leading_rate": 1.0,
            "estimated_cost_usd": 0.06,
            "cache_hit_rate": 0.0,
        },
    ]
    noise_res = compute_sweep_sensitivity(noise_grid, ["mode"])
    param_noise = noise_res["parameters"]["mode"]
    assert param_noise["significant"] is False
    assert param_noise["min_p_value"] > 0.05

    md = _format_sweep_markdown(
        {
            "scenario": "test_scenario",
            "runs": sig_grid,
            "grid": {"mode": ["fast", "slow"]},
            "sensitivity": sig_res,
        }
    )
    assert "Parameter Sensitivity & 95% Wilson CIs" in md
    assert "exact min p" in md
    assert "[" in md and "]" in md


def test_run_parameter_sweep_mock_2x2_grid(tmp_path: Path) -> None:
    scenario = load_scenario(INTELLIGENCE_SCENARIO)
    scenario.n_trajectories = 2
    scenario.step_budget = 4

    vary_specs = parse_vary_specs(["prompt_caching=true,false", "temperature_start=0.5,1.2"])
    summary = run_parameter_sweep(scenario, vary_specs, tmp_path, mock=True)

    assert len(summary["runs"]) == 4
    assert (tmp_path / "sweep_summary.json").is_file()
    assert (tmp_path / "sweep_summary.md").is_file()
    assert (tmp_path / "comparison_dashboard.html").is_file()
    assert (tmp_path / "index.html").is_file()

    for run_info in summary["runs"]:
        run_dir = Path(run_info["run_dir"])
        assert run_dir.is_dir()
        assert (run_dir / "dashboard.html").is_file()
        assert (run_dir / "brief.md").is_file()

    sensitivity = summary["sensitivity"]
    assert "parameters" in sensitivity
    assert set(sensitivity["parameters"]) == {"prompt_caching", "temperature_start"}
    assert sensitivity["most_sensitive_parameter"] in {"prompt_caching", "temperature_start"}

    pc_values = sensitivity["parameters"]["prompt_caching"]["values"]
    assert pc_values["True"]["mean_cache_hit_rate"] > pc_values["False"]["mean_cache_hit_rate"]


def test_cli_sweep_mock_json(tmp_path: Path) -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "sweep",
            "scenarios/examples/intelligence.yaml",
            "--vary",
            "prompt_caching=true,false",
            "-n",
            "2",
            "--steps",
            "3",
            "--mock",
            "-o",
            str(tmp_path),
            "--format",
            "json",
        ],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr

    payload = json.loads(proc.stdout)
    assert len(payload["runs"]) == 2
    assert Path(payload["comparison_dashboard"]).is_file()
    assert Path(payload["runs_index"]).is_file()


def test_cli_sweep_invalid_vary_exits_one(tmp_path: Path) -> None:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "sweep",
            str(INTELLIGENCE_SCENARIO),
            "--vary",
            "badspec",
            "--mock",
            "-o",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    assert "Invalid --vary specification" in proc.stdout
