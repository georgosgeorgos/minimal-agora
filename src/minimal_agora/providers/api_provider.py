from __future__ import annotations

import time
from pathlib import Path

import structlog

from minimal_agora.providers.protocol import AgentInvocationResult

logger = structlog.stdlib.get_logger(__name__)

try:
    import anthropic  # type: ignore[import-not-found]

    _HAS_ANTHROPIC = True
except ImportError:
    _HAS_ANTHROPIC = False


class AnthropicAPIProvider:
    """Provider that invokes the Anthropic Messages API via the official SDK.

    The HTTP client is constructed once (lazily, on first use) and reused
    across invocations so that connection pools are shared under concurrent
    runs. ``api_key`` / ``base_url`` default to ``None``, which lets the SDK
    fall back to ``ANTHROPIC_API_KEY`` / ``ANTHROPIC_BASE_URL`` environment
    variables — pass them explicitly (e.g. via the CLI ``--api-key`` /
    ``--api-base`` flags) to override.
    """

    supports_workspace_io = False

    def __init__(
        self,
        model: str = "claude-sonnet-4-20250514",
        max_tokens: int = 2048,
        temperature: float = 1.0,
        max_retries: int = 2,
        api_key: str | None = None,
        base_url: str | None = None,
        prompt_caching: bool = True,
    ) -> None:
        self.model = model
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.max_retries = max_retries
        self.api_key = api_key
        self.base_url = base_url
        self.prompt_caching = prompt_caching
        # Constructed lazily so the provider can be instantiated without the
        # `anthropic` extra installed (mirrors the LiteLLMProvider pattern).
        self._client = None

    def _get_client(self):  # type: ignore[no-untyped-def]
        """Return the shared AsyncAnthropic client, creating it on first use."""
        if self._client is None:
            if not _HAS_ANTHROPIC:
                raise RuntimeError(
                    "anthropic package not installed — install with: "
                    "pip install 'minimal-agora[api]'"
                )
            self._client = anthropic.AsyncAnthropic(
                api_key=self.api_key,
                base_url=self.base_url,
                max_retries=self.max_retries,
            )
        return self._client

    async def invoke(
        self,
        prompt: str,
        workspace: Path,
        timeout: int = 300,
        model: str | None = None,
        temperature: float | None = None,
        system_prompt: str | None = None,
    ) -> AgentInvocationResult:
        effective_model = model or self.model
        effective_temperature = temperature if temperature is not None else self.temperature
        client = self._get_client()

        logger.debug(
            "provider.invoke",
            provider="anthropic-api",
            model=effective_model,
            temperature=effective_temperature,
            has_system_prompt=bool(system_prompt),
            workspace=str(workspace),
        )

        t0 = time.monotonic()

        create_kwargs: dict = {
            "model": effective_model,
            "max_tokens": self.max_tokens,
            "temperature": effective_temperature,
            "messages": [{"role": "user", "content": prompt}],
            "timeout": timeout,
        }
        if system_prompt:
            if self.prompt_caching:
                create_kwargs["system"] = [
                    {
                        "type": "text",
                        "text": system_prompt,
                        "cache_control": {"type": "ephemeral"},
                    }
                ]
            else:
                create_kwargs["system"] = system_prompt

        response = await client.messages.create(**create_kwargs)

        elapsed = time.monotonic() - t0
        tokens_used = response.usage.input_tokens + response.usage.output_tokens
        raw_cache_read = getattr(response.usage, "cache_read_input_tokens", None)
        raw_cache_create = getattr(response.usage, "cache_creation_input_tokens", None)
        cache_read_tokens = raw_cache_read if isinstance(raw_cache_read, int) else None
        cache_creation_tokens = raw_cache_create if isinstance(raw_cache_create, int) else None

        logger.debug(
            "provider.invoke.done",
            provider="anthropic-api",
            model=response.model,
            tokens_used=tokens_used,
            cache_read_tokens=cache_read_tokens,
            elapsed_s=round(elapsed, 2),
            output_length=sum(
                len(block.text) for block in response.content if block.type == "text"
            ),
        )

        output = next(
            (block.text for block in response.content if block.type == "text"),
            "",
        )

        return AgentInvocationResult(
            output=output,
            tokens_used=tokens_used,
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            cache_read_tokens=cache_read_tokens,
            cache_creation_tokens=cache_creation_tokens,
        )
