"""Pluggable agent provider abstraction for LLM invocation backends."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from minimal_agora.providers.mock import MockProvider
from minimal_agora.providers.protocol import AgentInvocationResult, AgentProvider
from minimal_agora.providers.subprocess_provider import ClaudeSubprocessProvider

if TYPE_CHECKING:
    from minimal_agora.providers.api_provider import AnthropicAPIProvider
    from minimal_agora.providers.litellm_provider import LiteLLMProvider
    from minimal_agora.providers.openrouter_provider import OpenRouterProvider

__all__ = [
    "AgentInvocationResult",
    "AgentProvider",
    "AnthropicAPIProvider",
    "ClaudeSubprocessProvider",
    "LiteLLMProvider",
    "MockProvider",
    "OpenRouterProvider",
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
