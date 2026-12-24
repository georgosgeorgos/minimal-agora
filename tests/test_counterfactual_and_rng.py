from __future__ import annotations

import json
import random
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from minimal_agora.checkpoint import load_rng_state, save_rng_state
from minimal_agora.counterfactual import (
    compute_paired_counterfactual_stats,
    parse_treat_specs,
    run_paired_counterfactual,
)
from minimal_agora.models import Scenario, Trajectory, TrajectoryOutcome, WildcardEvent
from minimal_agora.stats_utils import exact_mcnemar_two_sided
from minimal_agora.templates import build_scenario_template
from minimal_agora.termination import roll_wildcard


def _make_trajectory(tid: int, classification: str) -> Trajectory:
    return Trajectory(
        scenario_name="synthetic-cf",
        trajectory_id=tid,
        steps=[],
        outcome=TrajectoryOutcome(
            classification=classification,
            final_step=0,
            final_state={},
        ),
    )


def test_roll_wildcard_explicit_rng_isolation_and_determinism() -> None:
    events = [
        WildcardEvent(name="shock_alpha", probability=0.5, description="First shock"),
        WildcardEvent(name="shock_beta", probability=0.5, description="Second shock"),
    ]

    rng_a = random.Random(123)
    seq_a: list[str | None] = []
    for step in range(20):
        random.seed(999 + step)
        _ = random.random()
        hit = roll_wildcard(events, max_steps=1, state={}, step_num=step, warmup=0.0, rng=rng_a)
        seq_a.append(hit.name if hit is not None else None)

    random.seed(999)
    _ = random.random()

    rng_b = random.Random(123)
    seq_b: list[str | None] = []
    for step in range(20):
        random.seed(12345 + step)
        _ = random.random()
        hit = roll_wildcard(events, max_steps=1, state={}, step_num=step, warmup=0.0, rng=rng_b)
        seq_b.append(hit.name if hit is not None else None)

    assert seq_a == seq_b
    assert any(name is not None for name in seq_a)
    assert any(name is None for name in seq_a)


def test_checkpoint_rng_state_roundtrip_and_resume_reproducibility(tmp_path: Path) -> None:
    rng_full = random.Random(77)
    rng_copy = random.Random(77)

    full_draws: list[float] = []
    for step in range(5):
        if step == 2:
            saved_path = save_rng_state(tmp_path, 2, rng_copy)
            assert saved_path.is_file()
        full_draws.append(rng_full.random())
        if step < 2:
            rng_copy.random()

    restored = load_rng_state(tmp_path, 2)
    assert restored is not None
    resumed_draws = [restored.random() for _ in range(3)]
    assert resumed_draws == full_draws[2:]

    assert load_rng_state(tmp_path, 99) is None

    corrupt_path = tmp_path / "history" / "step_005_rng.json"
    corrupt_path.parent.mkdir(parents=True, exist_ok=True)
    corrupt_path.write_text(json.dumps({"version": 3, "state": [1, 2]}), encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid RNG checkpoint state"):
        load_rng_state(tmp_path, 5)


def test_exact_mcnemar_and_paired_counterfactual_stats() -> None:
    assert exact_mcnemar_two_sided(0, 0) == 1.0
    assert exact_mcnemar_two_sided(5, 5) == 1.0
    assert exact_mcnemar_two_sided(10, 0) < 0.005
    assert exact_mcnemar_two_sided(0, 10) == exact_mcnemar_two_sided(10, 0)

    ctrl_strong = [_make_trajectory(tid, "stagnation") for tid in range(10)]
    trt_strong = [_make_trajectory(tid, "treaty") for tid in range(10)]
    strong_stats = compute_paired_counterfactual_stats(ctrl_strong, trt_strong, seed=42)

    assert strong_stats["n_pairs"] == 10
    assert strong_stats["any_significant"] is True

    treaty_row = strong_stats["outcomes"]["treaty"]
    assert treaty_row["pairs"]["treatment_gained"] == 10
    assert treaty_row["pairs"]["treatment_lost"] == 0
    assert treaty_row["rate_delta"] == 1.0
    assert treaty_row["significant"] is True
    assert treaty_row["paired_p_adjusted"] < 0.01

    for ci_key in ("control_ci_95", "treatment_ci_95"):
        ci = treaty_row[ci_key]
        assert len(ci) == 2
        assert 0.0 <= ci[0] <= ci[1] <= 1.0
    delta_ci = treaty_row["paired_delta_ci_95"]
    assert len(delta_ci) == 2
    assert -1.0 <= delta_ci[0] <= treaty_row["rate_delta"] <= delta_ci[1] <= 1.0

    ctrl_small = [_make_trajectory(0, "stagnation"), _make_trajectory(1, "stagnation")]
    trt_small = [_make_trajectory(0, "treaty"), _make_trajectory(1, "stagnation")]
    small_stats = compute_paired_counterfactual_stats(ctrl_small, trt_small, seed=42)

    assert small_stats["n_pairs"] == 2
    assert small_stats["outcomes"]["treaty"]["pairs"]["treatment_gained"] == 1
    assert small_stats["outcomes"]["treaty"]["pairs"]["treatment_lost"] == 0
    assert small_stats["outcomes"]["treaty"]["significant"] is False
    assert small_stats["any_significant"] is False


def test_run_paired_counterfactual_shared_wildcards_and_artifacts(tmp_path: Path) -> None:
    cfg = build_scenario_template("geo-cf", template="geopolitics")
    cfg["wildcards_enabled"] = True
    scenario = Scenario.model_validate(cfg)

    cf_dir = tmp_path / "cf"
    summary = run_paired_counterfactual(
        scenario,
        {
            "prompt_caching": False,
            "initial_state.diplomacy.escalation_risk": 0.75,
        },
        cf_dir,
        n_trajectories=4,
        steps=6,
        mock=True,
        seed=42,
    )

    assert summary["paired_stats"]["n_pairs"] == 4

    total_wildcard_files = 0
    for tid in range(4):
        ctrl_wcs = sorted(
            (cf_dir / "control" / f"trajectory_{tid:03d}" / "board").glob("wildcard_step_*.json")
        )
        trt_wcs = sorted(
            (cf_dir / "treatment" / f"trajectory_{tid:03d}" / "board").glob("wildcard_step_*.json")
        )
        assert [p.name for p in ctrl_wcs] == [p.name for p in trt_wcs]
        for ctrl_file, trt_file in zip(ctrl_wcs, trt_wcs, strict=True):
            assert ctrl_file.read_text(encoding="utf-8") == trt_file.read_text(encoding="utf-8")
        total_wildcard_files += len(ctrl_wcs)
    assert total_wildcard_files > 0

    report_md = cf_dir / "counterfactual_report.md"
    summary_json = cf_dir / "counterfactual_summary.json"
    comp_html = cf_dir / "comparison_dashboard.html"
    index_html = cf_dir / "index.html"

    assert report_md.is_file()
    assert summary_json.is_file()
    assert comp_html.is_file()
    assert index_html.is_file()

    report_text = report_md.read_text(encoding="utf-8")
    assert "Paired Outcome Deltas" in report_text
    assert "Exact McNemar p" in report_text

    with pytest.raises(ValueError, match="At least one"):
        parse_treat_specs([])
    with pytest.raises(ValueError, match="expected key=val"):
        parse_treat_specs(["prompt_caching"])
    with pytest.raises(ValueError, match="Duplicate"):
        parse_treat_specs(["prompt_caching=false", "prompt_caching=true"])
    with pytest.raises(ValueError, match="Empty value"):
        parse_treat_specs(["prompt_caching="])
    with pytest.raises(ValueError, match="Empty value"):
        parse_treat_specs(["prompt_caching=   "])
    with pytest.raises(ValueError, match="Empty parameter key"):
        parse_treat_specs(["=false"])


def test_cli_counterfactual_mock_json_purity_and_errors(tmp_path: Path) -> None:
    yaml_path = tmp_path / "geo.yaml"
    cfg = build_scenario_template("geo-cli", template="geopolitics")
    yaml_path.write_text(yaml.dump(cfg, sort_keys=False), encoding="utf-8")

    proc_json = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "counterfactual",
            str(yaml_path),
            "--treat",
            "prompt_caching=false",
            "--mock",
            "-o",
            str(tmp_path / "out_json"),
            "-n",
            "3",
            "--steps",
            "4",
            "--format",
            "json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_json.returncode == 0, proc_json.stderr
    assert proc_json.stderr == ""
    payload = json.loads(proc_json.stdout)
    assert payload["paired_stats"]["n_pairs"] == 3

    proc_text = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "counterfactual",
            str(yaml_path),
            "--treat",
            "prompt_caching=false",
            "--mock",
            "-o",
            str(tmp_path / "out_text"),
            "-n",
            "3",
            "--steps",
            "4",
            "--format",
            "text",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_text.returncode == 0, proc_text.stderr
    assert "Paired Counterfactual Complete" in proc_text.stdout

    proc_err = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "counterfactual",
            str(tmp_path / "missing.yaml"),
            "--treat",
            "prompt_caching=false",
            "--mock",
            "-o",
            str(tmp_path / "out_err"),
            "--format",
            "json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_err.returncode == 1
    err_payload = json.loads(proc_err.stdout)
    assert "error" in err_payload
