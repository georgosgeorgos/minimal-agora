from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from minimal_agora.agents import build_prompt_parts, build_system_prompt, invoke_agent
from minimal_agora.loop import _aggregate_trajectory_tokens, estimate_token_cost
from minimal_agora.models import (
    AgentCallTokens,
    AgentConfig,
    AgentRole,
    SimRule,
    Step,
    StepTokenUsage,
)
from minimal_agora.providers.api_provider import AnthropicAPIProvider
from minimal_agora.providers.litellm_provider import LiteLLMProvider
from minimal_agora.providers.mock import MockProvider
from minimal_agora.providers.protocol import AgentInvocationResult


class TestPromptSplit:
    def test_system_prompt_is_step_invariant(self) -> None:
        agent = AgentConfig(
            role=AgentRole.ACTOR,
            name="evolution",
            perspective="Drive biological adaptation.",
        )
        rules = [SimRule(name="thermo", description="Energy is conserved.")]
        sys0, usr0 = build_prompt_parts(
            agent,
            step=0,
            rules=rules,
            trajectory_id=2,
            state={"complexity": 1},
            narrative="Step 0",
        )
        sys5, usr5 = build_prompt_parts(
            agent,
            step=5,
            rules=rules,
            trajectory_id=2,
            state={"complexity": 9},
            narrative="Step 5",
        )
        assert sys0 == sys5
        assert "evolution" in sys0
        assert "Energy is conserved." in sys0
        assert "complexity" not in sys0
        assert '"complexity": 1' in usr0
        assert '"complexity": 9' in usr5

    def test_system_prompt_for_resolver_and_evaluator(self) -> None:
        ev = AgentConfig(
            role=AgentRole.CONSTRAINT_EVALUATOR, name="physics", perspective="Check laws."
        )
        res = AgentConfig(role=AgentRole.RESOLVER, name="arbiter", perspective="Synthesize.")
        assert "constraint evaluator" in build_system_prompt(ev)
        assert "resolver" in build_system_prompt(res)
        sys_r, usr_r = build_prompt_parts(
            res,
            step=1,
            state={"x": 1},
            narrative="N",
            proposals=[{"agent": "a", "proposed_changes": {"x": 2}}],
        )
        assert "Synthesize." in sys_r
        assert "Proposals for Step 1" in usr_r


class TestProviderPromptCaching:
    def test_anthropic_sends_ephemeral_cache_control(self, tmp_path: Path) -> None:
        mock_response = MagicMock()
        mock_response.usage.input_tokens = 1000
        mock_response.usage.output_tokens = 200
        mock_response.usage.cache_read_input_tokens = 800
        mock_response.usage.cache_creation_input_tokens = 0
        text_block = MagicMock(type="text", text='{"ok": true}')
        mock_response.content = [text_block]
        mock_response.model = "claude-sonnet-4-20250514"

        mock_client = MagicMock()
        mock_client.messages.create = AsyncMock(return_value=mock_response)

        with (
            patch("minimal_agora.providers.api_provider._HAS_ANTHROPIC", True),
            patch("minimal_agora.providers.api_provider.anthropic") as mock_anthropic,
        ):
            mock_anthropic.AsyncAnthropic.return_value = mock_client
            provider = AnthropicAPIProvider(prompt_caching=True)
            result = asyncio.run(
                provider.invoke("step state", tmp_path, system_prompt="static perspective")
            )

        kwargs = mock_client.messages.create.call_args[1]
        assert kwargs["system"] == [
            {
                "type": "text",
                "text": "static perspective",
                "cache_control": {"type": "ephemeral"},
            }
        ]
        assert result.cache_read_tokens == 800

    def test_litellm_deepseek_sends_system_message_and_reads_cached_tokens(
        self, tmp_path: Path
    ) -> None:
        mock_response = MagicMock()
        mock_response.usage.prompt_tokens = 1000
        mock_response.usage.completion_tokens = 150
        mock_response.usage.prompt_tokens_details = MagicMock(cached_tokens=700)
        mock_response.choices = [MagicMock(message=MagicMock(content="{}"))]
        mock_response.model = "openrouter/deepseek/deepseek-v4.1-flash"

        with (
            patch("minimal_agora.providers.litellm_provider._HAS_LITELLM", True),
            patch("minimal_agora.providers.litellm_provider.litellm") as mock_litellm,
        ):
            mock_litellm.acompletion = AsyncMock(return_value=mock_response)
            provider = LiteLLMProvider(model="openrouter/deepseek/deepseek-v4.1-flash")
            result = asyncio.run(
                provider.invoke("dynamic state", tmp_path, system_prompt="static rules")
            )

        kwargs = mock_litellm.acompletion.call_args[1]
        assert kwargs["messages"][0] == {"role": "system", "content": "static rules"}
        assert kwargs["messages"][1] == {"role": "user", "content": "dynamic state"}
        assert result.cache_read_tokens == 700

    def test_invoke_agent_falls_back_for_legacy_custom_provider(self, tmp_path: Path) -> None:
        captured: list[str] = []

        class LegacyProvider:
            async def invoke(
                self,
                prompt: str,
                workspace: Path,
                timeout: int = 300,
                model: str | None = None,
                temperature: float | None = None,
            ) -> AgentInvocationResult:
                captured.append(prompt)
                return AgentInvocationResult(output="ok")

        agent = AgentConfig(role=AgentRole.ACTOR, name="a", perspective="p")
        asyncio.run(
            invoke_agent(
                agent,
                tmp_path,
                0,
                "user body",
                provider=LegacyProvider(),  # type: ignore[arg-type]
                system_prompt="sys head",
            )
        )
        assert captured == ["sys head\n\nuser body"]

    def test_mock_provider_captures_system_prompt(self, tmp_path: Path) -> None:
        mp = MockProvider({"rules": "matched"})
        res = asyncio.run(mp.invoke("state", tmp_path, system_prompt="governing rules"))
        assert mp.last_system_prompt == "governing rules"
        assert res.output == "matched"


class TestCacheAwareCost:
    def test_cached_reads_receive_90pct_discount(self) -> None:
        full = estimate_token_cost(1_000_000, 0, "claude-sonnet-4-20250514", cache_read_tokens=0)
        cached = estimate_token_cost(
            1_000_000, 0, "claude-sonnet-4-20250514", cache_read_tokens=1_000_000
        )
        assert round(full, 2) == 3.00
        assert round(cached, 2) == 0.30

    def test_aggregate_tokens_reports_cache_read_totals(self) -> None:
        steps = [
            Step(
                step_number=0,
                token_usage=StepTokenUsage(
                    agent_calls=[
                        AgentCallTokens(
                            role="actor",
                            input_tokens=1_000_000,
                            output_tokens=0,
                            model="claude-sonnet-4-20250514",
                            cache_read_tokens=800_000,
                        )
                    ],
                    total_input_tokens=1_000_000,
                    total_output_tokens=0,
                ),
            )
        ]
        agg = _aggregate_trajectory_tokens(steps)
        assert agg is not None
        assert agg["total_cache_read_tokens"] == 800_000
        assert agg["estimated_cost_usd"] == 0.84
