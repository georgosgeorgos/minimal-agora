from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol, runtime_checkable


@dataclass
class AgentInvocationResult:
    """Result returned by an AgentProvider invocation."""

    output: str
    tokens_used: int | None = field(default=None)
    model: str | None = field(default=None)
    input_tokens: int | None = field(default=None)
    output_tokens: int | None = field(default=None)
    cache_read_tokens: int | None = field(default=None)
    cache_creation_tokens: int | None = field(default=None)


@runtime_checkable
class AgentProvider(Protocol):
    """Structural interface for LLM agent invocation backends."""

    async def invoke(
        self,
        prompt: str,
        workspace: Path,
        timeout: int = 300,
        model: str | None = None,
        temperature: float | None = None,
        system_prompt: str | None = None,
    ) -> AgentInvocationResult: ...


class OutOfQuota(RuntimeError):
    """The account's usage limit is reached. Missing replies must not count as answers."""


def stop_if_out_of_quota(exc: Exception) -> None:
    """Call before retrying or recording a fault."""
    if "hit your" in str(exc) and "limit" in str(exc):
        raise OutOfQuota(str(exc)[:300]) from exc
