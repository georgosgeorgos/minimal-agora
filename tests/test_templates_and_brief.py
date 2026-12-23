from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from minimal_agora.brief import generate_executive_brief
from minimal_agora.demo import generate_demo_run
from minimal_agora.models import Scenario
from minimal_agora.templates import TEMPLATE_NAMES, build_scenario_template
from minimal_agora.validator import validate_scenario

PRESETS = (
    "default",
    "geopolitics",
    "market-shock",
    "policy-debate",
    "tech-adoption",
)


@pytest.mark.parametrize("preset", PRESETS)
def test_scenario_presets_validate_strictly(preset: str) -> None:
    assert preset in TEMPLATE_NAMES
    raw = build_scenario_template(f"test-{preset}", template=preset)
    scenario = Scenario.model_validate(raw)
    report = validate_scenario(scenario)
    assert report.valid is True
    assert report.issues == []


def test_cli_init_geopolitics_passes_strict_validate(tmp_path: Path) -> None:
    scenario_path = tmp_path / "geo_crisis.yaml"
    init_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "init",
            "geo_crisis",
            "--template",
            "geopolitics",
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
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert val_proc.returncode == 0, val_proc.stdout + val_proc.stderr


def test_generate_executive_brief_contains_expected_sections(tmp_path: Path) -> None:
    manifest = generate_demo_run(tmp_path, n_trajectories=3, steps=6, seed=5)
    run_dir = Path(manifest["run_dir"])

    brief_md = generate_executive_brief(run_dir)
    assert "# Executive Brief:" in brief_md
    assert "## Outcome Distribution" in brief_md
    assert "## Key Actor Perspectives" in brief_md
    assert "prompt-cache hit rate" in brief_md
    assert "proposal capture" in brief_md


def test_cli_brief_writes_markdown_file(tmp_path: Path) -> None:
    manifest = generate_demo_run(tmp_path, n_trajectories=3, steps=6, seed=5)
    run_dir = Path(manifest["run_dir"])
    out_md = tmp_path / "executive_brief.md"

    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "brief",
            str(run_dir),
            "-o",
            str(out_md),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert out_md.is_file()
    content = out_md.read_text()
    assert "# Executive Brief:" in content
    assert "## Outcome Distribution" in content
