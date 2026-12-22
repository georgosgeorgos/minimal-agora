from __future__ import annotations

import json
from pathlib import Path

from minimal_agora.explorer_3d import extract_state_vectors, generate_explorer
from minimal_agora.models import Resolution, Step, Trajectory, TrajectoryOutcome


def test_explorer_extracts_narratives_and_generates_enhanced_html(tmp_path: Path) -> None:
    traj = Trajectory(
        scenario_name="demo",
        trajectory_id=0,
        steps=[
            Step(
                step_number=0,
                state_before={"x": 0.0, "y": 0.0, "z": 0.0},
                state_after={"x": 1.0, "y": 2.0, "z": 3.0},
                resolution=Resolution(
                    state_delta={"x": 1.0, "y": 2.0, "z": 3.0},
                    narrative="Early divergence begins.",
                ),
            ),
            Step(
                step_number=1,
                state_before={"x": 1.0, "y": 2.0, "z": 3.0},
                state_after={"x": 2.5, "y": 4.0, "z": 5.0},
                resolution=Resolution(
                    state_delta={"x": 2.5, "y": 4.0, "z": 5.0},
                    narrative="Breakthrough accelerates.",
                ),
            ),
        ],
        outcome=TrajectoryOutcome(
            classification="breakthrough",
            final_step=1,
            final_state={"x": 2.5, "y": 4.0, "z": 5.0},
        ),
    )
    tdir = tmp_path / "trajectory_000"
    (tdir / "board").mkdir(parents=True)
    (tdir / "trajectory.json").write_text(traj.model_dump_json(indent=2))
    (tdir / "board" / "wildcard_step_001.json").write_text(json.dumps({"name": "solar_flare"}))

    vectors = extract_state_vectors(tmp_path)
    assert vectors["fields"] == ["x", "y", "z"]
    assert vectors["trajectories"][0]["steps"][0]["narrative"] == "Early divergence begins."
    assert len(vectors["wildcards"]) == 1

    out = generate_explorer(tmp_path)
    html = out.read_text()
    assert "TubeGeometry" in html
    assert "chronicle-hud" in html
    assert "cam-orbit" in html
    assert "Early divergence begins." in html
