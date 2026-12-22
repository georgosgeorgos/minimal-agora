"""minimal-agora: counterfactual world simulation engine using LLM agent debate."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from minimal_agora.agents import set_default_provider
from minimal_agora.loop import run_trajectory
from minimal_agora.models import (
    AdaptiveStepConfig,
    AgentConfig,
    BoardAccessMode,
    EntityConfig,
    Scenario,
    SchemaPolicy,
    StepBatchingConfig,
    Trajectory,
)
from minimal_agora.providers import (
    AgentInvocationResult,
    AgentProvider,
    ClaudeSubprocessProvider,
    MockProvider,
)
from minimal_agora.runner import run_batch
from minimal_agora.scenario import load_scenario

if TYPE_CHECKING:
    from minimal_agora.providers.api_provider import AnthropicAPIProvider
    from minimal_agora.providers.litellm_provider import LiteLLMProvider
    from minimal_agora.providers.openrouter_provider import OpenRouterProvider

__all__ = [
    "AdaptiveStepConfig",
    "AgentConfig",
    "AgentInvocationResult",
    "AgentProvider",
    "AnthropicAPIProvider",
    "BoardAccessMode",
    "ClaudeSubprocessProvider",
    "EntityConfig",
    "LiteLLMProvider",
    "MockProvider",
    "OpenRouterProvider",
    "Scenario",
    "SchemaPolicy",
    "StepBatchingConfig",
    "Trajectory",
    "load_scenario",
    "run_batch",
    "run_trajectory",
    "set_default_provider",
]

_LAZY_PROVIDERS = {
    "AnthropicAPIProvider": "minimal_agora.providers.api_provider",
    "LiteLLMProvider": "minimal_agora.providers.litellm_provider",
    "OpenRouterProvider": "minimal_agora.providers.openrouter_provider",
}


def __getattr__(name: str) -> Any:
    if name in _LAZY_PROVIDERS:
        import importlib

        module = importlib.import_module(_LAZY_PROVIDERS[name])
        return getattr(module, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
