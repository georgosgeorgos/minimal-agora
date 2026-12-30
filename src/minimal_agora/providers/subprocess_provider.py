from __future__ import annotations

import asyncio
from contextvars import ContextVar
from pathlib import Path

import structlog

from minimal_agora.providers.protocol import AgentInvocationResult

logger = structlog.stdlib.get_logger(__name__)

# Set for scenarios with ``board_access: files``; agents get no tools otherwise.
# A context variable so concurrent runs cannot change each other's access.
workspace_file_access: ContextVar[bool] = ContextVar("workspace_file_access", default=False)

FILE_TOOLS = "Read,Write,Glob"


class ClaudeSubprocessProvider:
    """Provider that invokes the ``claude -p`` CLI subprocess."""

    supports_workspace_io = True
    minimum_workspace_turns = 3

    def __init__(
        self,
        max_turns: int = 5,
        output_format: str = "text",
        model: str | None = None,
    ) -> None:
        self.model = model
        self.max_turns = max_turns
        self.output_format = output_format

    def build_command(self, prompt: str, workspace: Path) -> list[str]:
        """Build an isolated CLI call.

        ``--safe-mode`` and ``--strict-mcp-config`` keep the host's CLAUDE.md,
        skills, plugins, hooks and MCP servers out of simulation agents.
        """
        command = [
            "claude",
            "-p",
            prompt,
            "--output-format",
            self.output_format,
            "--max-turns",
            str(self.max_turns),
            "--safe-mode",
            "--strict-mcp-config",
        ]
        if not workspace_file_access.get():
            return [*command, "--tools", ""]
        # --restricted confines the file tools to the trajectory workspace.
        return [
            *command,
            "--restricted",
            "--tools",
            FILE_TOOLS,
            "--allowedTools",
            FILE_TOOLS,
            "--add-dir",
            str(workspace),
        ]

    async def invoke(
        self,
        prompt: str,
        workspace: Path,
        timeout: int = 300,
        model: str | None = None,
        temperature: float | None = None,
        system_prompt: str | None = None,
    ) -> AgentInvocationResult:
        full_prompt = f"{system_prompt}\n\n{prompt}" if system_prompt else prompt
        cmd = self.build_command(full_prompt, workspace)
        model = model or self.model
        if model:
            cmd.extend(["--model", model])

        logger.debug("provider.invoke", provider="claude-subprocess", workspace=str(workspace))

        proc = await asyncio.create_subprocess_exec(
            *cmd,
            cwd=str(workspace),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )

        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError:
            proc.kill()
            await proc.communicate()
            raise TimeoutError(f"Agent timed out after {timeout}s")

        if proc.returncode != 0:
            # The CLI often reports limits and API errors on stdout, not stderr.
            err = (stderr or stdout).decode().strip()[-500:] or "no output"
            raise RuntimeError(f"Agent failed (exit {proc.returncode}): {err}")

        output = stdout.decode().strip()

        estimated_input = len(full_prompt) // 4
        estimated_output = len(output) // 4

        logger.debug(
            "provider.invoke.done",
            provider="claude-subprocess",
            output_length=len(output),
            estimated_input_tokens=estimated_input,
            estimated_output_tokens=estimated_output,
        )

        return AgentInvocationResult(
            output=output,
            tokens_used=estimated_input + estimated_output,
            model=model or "claude-via-cli",
            input_tokens=estimated_input,
            output_tokens=estimated_output,
        )
