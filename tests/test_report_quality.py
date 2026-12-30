"""Lost or rejected model output must be visible in the report (#73, #76)."""

from __future__ import annotations

from minimal_agora.analysis import aggregate_outcomes, format_report
from minimal_agora.models import Scenario, SchemaPolicy, Trajectory, TrajectoryOutcome
from minimal_agora.schema import enforce_state_delta, infer_schema


def test_type_violations_are_rejected_by_default():
    scenario = Scenario(name="s", mode="counterfactual", initial_state={"volume": 3})
    assert scenario.schema_policy == SchemaPolicy.REJECT_TYPE_MISMATCH

    result = enforce_state_delta(
        {"volume": "lots"}, infer_schema(scenario.initial_state), scenario.schema_policy
    )
    assert result.sanitized_delta == {}


def test_report_carries_quality_counters():
    quality = {
        "expected_proposals": 4,
        "parsed_proposals": 3,
        "dropped_proposals": 1,
        "parse_retries": 2,
        "fallback_resolutions": 1,
        "schema_warnings": 1,
        "schema_rejections": 1,
    }
    trajectories = [
        Trajectory(scenario_name="s", trajectory_id=i, metadata={"quality": quality})
        for i in range(2)
    ]

    result = aggregate_outcomes(trajectories)

    assert result.quality is not None
    assert result.quality["dropped_proposals"] == 2
    assert result.quality["fallback_resolutions"] == 2
    assert "Degraded model output" in format_report(result)


def test_mean_steps_counts_steps_rather_than_the_last_index():
    trajectory = Trajectory(
        scenario_name="s",
        trajectory_id=0,
        outcome=TrajectoryOutcome(classification="a", final_step=2, final_state={}),
    )
    assert aggregate_outcomes([trajectory]).mean_steps_per_outcome == {"a": 3.0}
