from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from minimal_agora.agents import _extract_json_from_text, parse_proposal_from_text
from minimal_agora.board import Board
from minimal_agora.loop import (
    _aggregate_trajectory_quality,
    _aggregate_trajectory_tokens,
    _run_flat_step,
    estimate_token_cost,
)
from minimal_agora.models import (
    AgentCallTokens,
    AgentConfig,
    AgentRole,
    Scenario,
    SchemaPolicy,
    SimMode,
    Step,
    StepQuality,
    StepTokenUsage,
)
from minimal_agora.providers.litellm_provider import LiteLLMProvider
from minimal_agora.providers.protocol import AgentInvocationResult
from minimal_agora.schema import enforce_state_delta, infer_schema


def _setup_workspace(tmp_path: Path, initial_state: dict) -> Path:
    ws = tmp_path / "workspace"
    for d in ["board", "proposals", "critiques", "resolutions", "history"]:
        (ws / d).mkdir(parents=True)
    (ws / "board" / "state.json").write_text(json.dumps(initial_state))
    (ws / "board" / "narrative.md").write_text("")
    (ws / "board" / "scenario.md").write_text("")
    return ws


class TestRobustJsonExtraction:
    def test_extracts_json_surrounded_by_prose(self) -> None:
        raw = (
            "Here is my analysis for this step.\n"
            '{"agent": "actor1", "role": "actor", "proposed_changes": {"x": 2}, '
            '"reasoning": "growth", "confidence": 0.8}\n'
            "Let me know if you need more detail."
        )
        extracted = _extract_json_from_text(raw)
        assert extracted is not None
        proposal = parse_proposal_from_text(raw, "actor1")
        assert proposal is not None
        assert proposal.proposed_changes == {"x": 2}

    def test_handles_braces_inside_strings(self) -> None:
        raw = (
            "Note: ignore {this invalid snippet}.\n"
            '{"agent": "a", "role": "actor", "proposed_changes": {"note": "a {b} c"}, '
            '"reasoning": "escaped \\"quote\\"", "confidence": 0.7}'
        )
        proposal = parse_proposal_from_text(raw, "a")
        assert proposal is not None
        assert proposal.proposed_changes == {"note": "a {b} c"}


class TestSchemaEnforcementPolicy:
    def test_reject_type_mismatch_keeps_valid_and_new_fields(self) -> None:
        schema = infer_schema({"world": {"population": 100, "climate": "warm"}})
        delta = {
            "world": {"population": "many", "climate": "hot"},
            "emergent": {"trade_routes": 3},
        }
        res = enforce_state_delta(delta, schema, SchemaPolicy.REJECT_TYPE_MISMATCH)
        assert res.rejected_fields == ["world.population"]
        assert res.sanitized_delta == {
            "world": {"climate": "hot"},
            "emergent": {"trade_routes": 3},
        }
        assert len(res.warnings) == 2

    def test_strict_policy_rejects_new_fields_and_type_mismatches(self) -> None:
        schema = infer_schema({"world": {"population": 100, "climate": "warm"}})
        delta = {
            "world": {"population": "many", "climate": "hot"},
            "emergent": {"trade_routes": 3},
        }
        res = enforce_state_delta(delta, schema, SchemaPolicy.STRICT)
        assert set(res.rejected_fields) == {"world.population", "emergent.trade_routes"}
        assert res.sanitized_delta == {"world": {"climate": "hot"}}

    def test_auto_merge_enforces_schema_policy(self, tmp_path: Path) -> None:
        initial_state = {"population": 100, "climate": "warm"}
        ws = _setup_workspace(tmp_path, initial_state)
        scenario = Scenario(
            name="schema-auto-merge",
            mode=SimMode.COUNTERFACTUAL,
            initial_state=initial_state,
            review_interval=5,
            schema_policy=SchemaPolicy.REJECT_TYPE_MISMATCH,
            agents=[
                AgentConfig(role=AgentRole.ACTOR, name="actor1", perspective="test"),
                AgentConfig(role=AgentRole.RESOLVER, name="arbiter", perspective="test"),
            ],
        )
        schema = infer_schema(initial_state)
        bad_proposal_json = json.dumps(
            {
                "agent": "actor1",
                "role": "actor",
                "proposed_changes": {"population": "lots", "climate": "hot"},
                "reasoning": "warming",
                "confidence": 0.8,
            }
        )
        with patch("minimal_agora.loop._invoke_and_collect", new_callable=AsyncMock) as mock_inv:
            mock_inv.return_value = AgentInvocationResult(
                output=bad_proposal_json, input_tokens=50, output_tokens=20
            )
            board = Board(ws)
            step = asyncio.run(
                _run_flat_step(
                    scenario, board, 1, 30, initial_state, max_steps=10, state_schema=schema
                )
            )

        assert step.state_after["population"] == 100
        assert step.state_after["climate"] == "hot"
        assert step.quality is not None
        assert step.quality.schema_rejections == 1


class TestParseRetriesAndQuality:
    def test_actor_parse_retry_recovers_valid_proposal(self, tmp_path: Path) -> None:
        initial_state = {"population": 100}
        ws = _setup_workspace(tmp_path, initial_state)
        scenario = Scenario(
            name="retry-test",
            mode=SimMode.COUNTERFACTUAL,
            initial_state=initial_state,
            review_interval=5,
            max_parse_retries=1,
            agents=[
                AgentConfig(role=AgentRole.ACTOR, name="actor1", perspective="test"),
            ],
        )
        valid_json = json.dumps(
            {
                "agent": "actor1",
                "role": "actor",
                "proposed_changes": {"population": 120},
                "reasoning": "recovered",
                "confidence": 0.9,
            }
        )
        with patch("minimal_agora.loop._invoke_and_collect", new_callable=AsyncMock) as mock_inv:
            mock_inv.side_effect = [
                AgentInvocationResult(output="not json at all", input_tokens=40, output_tokens=10),
                AgentInvocationResult(output=valid_json, input_tokens=60, output_tokens=25),
            ]
            board = Board(ws)
            step = asyncio.run(_run_flat_step(scenario, board, 1, 30, initial_state, max_steps=10))

        assert len(step.proposals) == 1
        assert step.state_after["population"] == 120
        assert step.quality is not None
        assert step.quality.parse_retries == 1
        assert step.quality.dropped_proposals == 0

    def test_aggregate_trajectory_quality(self) -> None:
        steps = [
            Step(
                step_number=0,
                quality=StepQuality(
                    expected_proposals=4,
                    parsed_proposals=3,
                    dropped_proposals=1,
                    parse_retries=1,
                    fallback_resolution=True,
                    schema_warnings=2,
                    schema_rejections=1,
                ),
            ),
            Step(
                step_number=1,
                quality=StepQuality(
                    expected_proposals=4,
                    parsed_proposals=4,
                    dropped_proposals=0,
                ),
            ),
        ]
        summary = _aggregate_trajectory_quality(steps)
        assert summary is not None
        assert summary["expected_proposals"] == 8
        assert summary["parsed_proposals"] == 7
        assert summary["dropped_proposals"] == 1
        assert summary["proposal_capture_rate"] == 0.875
        assert summary["parse_retries"] == 1
        assert summary["fallback_resolutions"] == 1
        assert summary["schema_rejections"] == 1


class TestModelAwarePricingAndJsonMode:
    def test_deepseek_cheaper_than_sonnet(self) -> None:
        ds_cost = estimate_token_cost(
            1_000_000, 1_000_000, "openrouter/deepseek/deepseek-v4.1-flash"
        )
        sonnet_cost = estimate_token_cost(1_000_000, 1_000_000, "claude-sonnet-4-20250514")
        assert ds_cost < sonnet_cost
        assert round(ds_cost, 2) == 0.42
        assert round(sonnet_cost, 2) == 18.0

    def test_aggregate_tokens_uses_call_models(self) -> None:
        steps = [
            Step(
                step_number=0,
                token_usage=StepTokenUsage(
                    agent_calls=[
                        AgentCallTokens(
                            role="actor",
                            input_tokens=1_000_000,
                            output_tokens=1_000_000,
                            model="openrouter/deepseek/deepseek-v4.1-flash",
                        )
                    ],
                    total_input_tokens=1_000_000,
                    total_output_tokens=1_000_000,
                ),
            )
        ]
        agg = _aggregate_trajectory_tokens(steps)
        assert agg is not None
        assert agg["estimated_cost_usd"] == 0.42
        assert agg["models"] == ["openrouter/deepseek/deepseek-v4.1-flash"]

    def test_litellm_json_mode_sets_response_format(self, tmp_path: Path) -> None:
        mock_response = MagicMock()
        mock_response.usage.prompt_tokens = 10
        mock_response.usage.completion_tokens = 5
        mock_response.choices = [MagicMock(message=MagicMock(content='{"ok": true}'))]
        mock_response.model = "openrouter/deepseek/deepseek-v4.1-flash"

        with (
            patch("minimal_agora.providers.litellm_provider._HAS_LITELLM", True),
            patch("minimal_agora.providers.litellm_provider.litellm") as mock_litellm,
        ):
            mock_litellm.acompletion = AsyncMock(return_value=mock_response)
            provider = LiteLLMProvider(model="openai/gpt-4o", json_mode=True)
            asyncio.run(provider.invoke("test", tmp_path))
            kwargs = mock_litellm.acompletion.call_args[1]
            assert kwargs["response_format"] == {"type": "json_object"}
