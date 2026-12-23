"""Fast, offline environment and provider self-check for minimal-agora."""

from __future__ import annotations

import importlib.metadata
import importlib.util
import os
import shutil
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Literal


@dataclass
class DoctorCheck:
    name: str
    category: Literal["runtime", "dependency", "provider", "workspace"]
    status: Literal["ok", "warn", "fail"]
    detail: str
    hint: str = ""


@dataclass
class DoctorReport:
    ok: bool
    python_version: str
    package_version: str
    checks: list[DoctorCheck] = field(default_factory=list)
    ready_providers: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _has_module(module_name: str) -> bool:
    return importlib.util.find_spec(module_name) is not None


def _pkg_version(dist_name: str) -> str:
    try:
        return importlib.metadata.version(dist_name)
    except importlib.metadata.PackageNotFoundError:
        return "unknown"


def run_doctor(workspace: Path | None = None) -> DoctorReport:
    """Inspect Python runtime, dependencies, LLM providers, and workspace health."""
    root = workspace or Path.cwd()
    checks: list[DoctorCheck] = []
    ready_providers: list[str] = []

    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    py_ok = sys.version_info >= (3, 12)
    checks.append(
        DoctorCheck(
            name="python",
            category="runtime",
            status="ok" if py_ok else "fail",
            detail=f"Python {py_ver}",
            hint="" if py_ok else "Install Python 3.12 or newer.",
        )
    )

    pkg_ver = _pkg_version("minimal-agora")
    checks.append(
        DoctorCheck(
            name="minimal-agora",
            category="runtime",
            status="ok",
            detail=f"v{pkg_ver}",
        )
    )

    # Core dependencies (use find_spec so doctor stays sub-second and offline)
    core_deps = [
        ("pydantic", "pydantic"),
        ("pyyaml", "yaml"),
        ("scipy", "scipy"),
        ("statsmodels", "statsmodels"),
        ("structlog", "structlog"),
        ("python-dotenv", "dotenv"),
    ]
    missing_core = [pkg for pkg, mod in core_deps if not _has_module(mod)]
    checks.append(
        DoctorCheck(
            name="core-dependencies",
            category="dependency",
            status="ok" if not missing_core else "fail",
            detail=(
                f"All {len(core_deps)} core packages installed"
                if not missing_core
                else f"Missing: {', '.join(missing_core)}"
            ),
            hint="" if not missing_core else "Run: uv sync --group dev",
        )
    )

    # Optional extras
    optional_deps = [
        ("anthropic", "anthropic", "uv pip install 'minimal-agora[api]'"),
        ("litellm", "litellm", "uv pip install 'minimal-agora[litellm]'"),
        ("matplotlib", "matplotlib", "uv pip install 'minimal-agora[viz]'"),
        ("plotly", "plotly", "uv pip install 'minimal-agora[viz]'"),
    ]
    for pkg, mod, install_hint in optional_deps:
        installed = _has_module(mod)
        checks.append(
            DoctorCheck(
                name=f"extra:{pkg}",
                category="dependency",
                status="ok" if installed else "warn",
                detail="installed" if installed else "not installed (optional)",
                hint="" if installed else f"Optional: {install_hint}",
            )
        )

    # Providers (never expose secret values!)
    has_anthropic_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
    has_anthropic_sdk = _has_module("anthropic")
    if has_anthropic_key and has_anthropic_sdk:
        ready_providers.append("anthropic")
        base_note = " (custom base URL)" if os.environ.get("ANTHROPIC_BASE_URL") else ""
        checks.append(
            DoctorCheck(
                name="provider:anthropic",
                category="provider",
                status="ok",
                detail=f"ANTHROPIC_API_KEY set + SDK installed{base_note}",
            )
        )
    else:
        detail = (
            "ANTHROPIC_API_KEY set, but anthropic SDK missing"
            if has_anthropic_key
            else "ANTHROPIC_API_KEY not set"
        )
        checks.append(
            DoctorCheck(
                name="provider:anthropic",
                category="provider",
                status="warn",
                detail=detail,
                hint="Set ANTHROPIC_API_KEY in .env and install minimal-agora[api]",
            )
        )

    has_openrouter_key = bool(os.environ.get("OPENROUTER_API_KEY"))
    has_litellm_sdk = _has_module("litellm")
    if has_openrouter_key and has_litellm_sdk:
        ready_providers.append("openrouter")
        checks.append(
            DoctorCheck(
                name="provider:openrouter",
                category="provider",
                status="ok",
                detail="OPENROUTER_API_KEY set + litellm installed (DeepSeek V4.1 Flash default)",
            )
        )
    else:
        detail = (
            "OPENROUTER_API_KEY set, but litellm missing"
            if has_openrouter_key
            else "OPENROUTER_API_KEY not set"
        )
        checks.append(
            DoctorCheck(
                name="provider:openrouter",
                category="provider",
                status="warn",
                detail=detail,
                hint="Set OPENROUTER_API_KEY in .env and install minimal-agora[litellm]",
            )
        )

    claude_bin = shutil.which("claude")
    if claude_bin:
        ready_providers.append("subprocess")
        checks.append(
            DoctorCheck(
                name="provider:claude-cli",
                category="provider",
                status="ok",
                detail=f"found at {claude_bin}",
            )
        )
    else:
        checks.append(
            DoctorCheck(
                name="provider:claude-cli",
                category="provider",
                status="warn",
                detail="claude CLI not found on PATH",
                hint="Install Claude Code CLI or use --provider anthropic / openrouter",
            )
        )

    # Always-available zero-key demo engine
    ready_providers.append("demo")

    # Workspace health
    examples_dir = root / "scenarios" / "examples"
    if examples_dir.is_dir():
        n_examples = len(list(examples_dir.glob("*.yaml")))
        checks.append(
            DoctorCheck(
                name="workspace:scenarios",
                category="workspace",
                status="ok" if n_examples > 0 else "warn",
                detail=f"{n_examples} example scenario(s) in {examples_dir}",
            )
        )
    else:
        checks.append(
            DoctorCheck(
                name="workspace:scenarios",
                category="workspace",
                status="warn",
                detail=f"No scenarios/examples/ directory under {root}",
                hint="Run: minimal-agora init my-world",
            )
        )

    runs_dir = root / "runs"
    writable = os.access(runs_dir if runs_dir.exists() else root, os.W_OK)
    n_runs = sum(1 for d in runs_dir.iterdir() if d.is_dir()) if runs_dir.is_dir() else 0
    checks.append(
        DoctorCheck(
            name="workspace:runs",
            category="workspace",
            status="ok" if writable else "fail",
            detail=f"{'writable' if writable else 'not writable'} ({n_runs} saved run dir(s))",
            hint="" if writable else f"Check write permissions on {runs_dir}",
        )
    )

    overall_ok = all(c.status != "fail" for c in checks)
    return DoctorReport(
        ok=overall_ok,
        python_version=py_ver,
        package_version=pkg_ver,
        checks=checks,
        ready_providers=ready_providers,
    )


def format_doctor_report(report: DoctorReport) -> str:
    """Format a DoctorReport as a crisp, scannable terminal summary."""
    status_label = "HEALTHY" if report.ok else "ISSUES FOUND"
    lines = [
        f"=== minimal-agora doctor ({status_label}) ===",
        f"Ready backends: {', '.join(report.ready_providers)}",
        "",
    ]
    icons = {"ok": "✓", "warn": "⚠", "fail": "✗"}
    for check in report.checks:
        icon = icons[check.status]
        lines.append(f"  {icon} {check.name:<22} {check.detail}")
        if check.hint:
            lines.append(f"      -> {check.hint}")
    lines.append("")
    if len(report.ready_providers) == 1 and report.ready_providers[0] == "demo":
        lines.append("Tip: Try `minimal-agora demo --open` right now with zero API keys.")
    return "\n".join(lines)
