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
    category: Literal["runtime", "dependency", "provider", "workspace", "self-test"]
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


def run_self_test() -> list[DoctorCheck]:
    """Run an isolated tempdir end-to-end smoke check across templates, sweep, bundle, and Studio."""
    import contextlib
    import http.client
    import io
    import json
    import tempfile
    import threading
    import zipfile

    try:
        import structlog
        import yaml
        from pydantic import ValidationError

        from minimal_agora.bundle import create_research_bundle, verify_research_bundle
        from minimal_agora.models import Scenario
        from minimal_agora.studio import create_studio_server
        from minimal_agora.sweep import run_parameter_sweep
        from minimal_agora.templates import TEMPLATE_NAMES, build_scenario_template
        from minimal_agora.validator import validate_scenario
    except ImportError as exc:
        return [
            DoctorCheck(
                name="self-test:init",
                category="self-test",
                status="fail",
                detail=f"Self-test unavailable (missing dependency): {exc}",
                hint="Run: uv sync --group dev",
            )
        ]

    checks: list[DoctorCheck] = []

    # 1. Validate all built-in templates strictly
    try:
        failed_templates: list[str] = []
        for tpl_name in TEMPLATE_NAMES:
            cfg = build_scenario_template(f"selftest-{tpl_name}", template=tpl_name)
            scenario = Scenario.model_validate(cfg)
            report = validate_scenario(scenario)
            if not report.valid or report.issues:
                failed_templates.append(tpl_name)
        if failed_templates:
            checks.append(
                DoctorCheck(
                    name="self-test:templates",
                    category="self-test",
                    status="fail",
                    detail=f"Template validation issues in: {', '.join(failed_templates)}",
                )
            )
        else:
            checks.append(
                DoctorCheck(
                    name="self-test:templates",
                    category="self-test",
                    status="ok",
                    detail=f"All {len(TEMPLATE_NAMES)} built-in templates passed strict validation",
                )
            )
    except (ValidationError, ValueError, TypeError, KeyError, OSError) as exc:
        checks.append(
            DoctorCheck(
                name="self-test:templates",
                category="self-test",
                status="fail",
                detail=f"Template self-test error: {exc}",
            )
        )

    try:
        tmp_ctx = tempfile.TemporaryDirectory(prefix="agora-self-test-")
    except OSError as exc:
        checks.append(
            DoctorCheck(
                name="self-test:tempdir",
                category="self-test",
                status="fail",
                detail=f"Could not create temporary directory: {exc}",
            )
        )
        return checks

    with tmp_ctx as tmp_str:
        tmp_root = Path(tmp_str)
        sweep_dir = tmp_root / "smoke-sweep"
        sweep_ok = False

        # 2. Tiny 1x1 mock sweep
        try:
            cfg = build_scenario_template("selftest-sweep", template="geopolitics")
            cfg["n_trajectories"] = 1
            cfg["step_budget"] = 2
            cfg["termination"] = {"max_steps": 2}
            scenario = Scenario.model_validate(cfg)
            sweep_dir.mkdir(parents=True, exist_ok=True)
            (sweep_dir / "scenario.yaml").write_text(
                yaml.dump(cfg, default_flow_style=False, sort_keys=False)
            )
            with (
                structlog.testing.capture_logs(),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                summary = run_parameter_sweep(
                    scenario,
                    {"prompt_caching": [True]},
                    sweep_dir,
                    mock=True,
                    seed=7,
                )
            required = [
                sweep_dir / "sweep_summary.json",
                sweep_dir / "sweep_summary.md",
                sweep_dir / "index.html",
            ]
            missing = [p.name for p in required if not p.is_file()]
            if missing or len(summary.get("runs", [])) != 1:
                checks.append(
                    DoctorCheck(
                        name="self-test:sweep",
                        category="self-test",
                        status="fail",
                        detail=f"Mock sweep incomplete (missing: {', '.join(missing) or 'none'})",
                    )
                )
            else:
                sweep_ok = True
                checks.append(
                    DoctorCheck(
                        name="self-test:sweep",
                        category="self-test",
                        status="ok",
                        detail="1x1 mock sweep generated summary, sensitivity, and Runs Hub",
                    )
                )
        except (ValidationError, ValueError, TypeError, KeyError, OSError, RuntimeError) as exc:
            checks.append(
                DoctorCheck(
                    name="self-test:sweep",
                    category="self-test",
                    status="fail",
                    detail=f"Mock sweep error: {exc}",
                )
            )

        # 3. Create + verify research bundle
        if not sweep_ok:
            checks.append(
                DoctorCheck(
                    name="self-test:bundle",
                    category="self-test",
                    status="fail",
                    detail="Skipped because mock sweep failed",
                )
            )
        else:
            try:
                bundle_zip = tmp_root / "smoke-sweep.zip"
                create_research_bundle(sweep_dir, output_path=bundle_zip)
                ver = verify_research_bundle(bundle_zip)
                if ver["valid"] and ver["checked_files"] >= 3:
                    checks.append(
                        DoctorCheck(
                            name="self-test:bundle",
                            category="self-test",
                            status="ok",
                            detail=f"Created & verified bundle ({ver['checked_files']} files SHA-256 OK)",
                        )
                    )
                else:
                    checks.append(
                        DoctorCheck(
                            name="self-test:bundle",
                            category="self-test",
                            status="fail",
                            detail=f"Bundle verification failed: {'; '.join(ver['errors'])}",
                        )
                    )
            except (ValueError, OSError, zipfile.BadZipFile, KeyError) as exc:
                checks.append(
                    DoctorCheck(
                        name="self-test:bundle",
                        category="self-test",
                        status="fail",
                        detail=f"Bundle self-test error: {exc}",
                    )
                )

        # 4. Studio /api/health + /api/validate live HTTP check
        server = None
        thread = None
        thread_started = False
        try:
            with (
                structlog.testing.capture_logs(),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                server, _ = create_studio_server(tmp_root, host="127.0.0.1", port=0)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            thread_started = True

            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            try:
                conn.request("GET", "/api/health")
                health_resp = conn.getresponse()
                health_body = json.loads(health_resp.read().decode("utf-8"))

                tpl_yaml = yaml.dump(
                    build_scenario_template("selftest-api", template="geopolitics"),
                    default_flow_style=False,
                    sort_keys=False,
                )
                req_body = json.dumps({"yaml": tpl_yaml, "strict": True}).encode("utf-8")
                conn.request(
                    "POST",
                    "/api/validate",
                    body=req_body,
                    headers={
                        "Content-Type": "application/json",
                        "Content-Length": str(len(req_body)),
                    },
                )
                val_resp = conn.getresponse()
                val_body = json.loads(val_resp.read().decode("utf-8"))
            finally:
                conn.close()

            health_ok = health_resp.status == 200 and health_body.get("status") == "ok"
            val_ok = val_resp.status == 200 and val_body.get("valid") is True
            if health_ok and val_ok:
                checks.append(
                    DoctorCheck(
                        name="self-test:studio",
                        category="self-test",
                        status="ok",
                        detail="Studio /api/health (200 ok) and /api/validate (valid=true) verified",
                    )
                )
            else:
                checks.append(
                    DoctorCheck(
                        name="self-test:studio",
                        category="self-test",
                        status="fail",
                        detail=(
                            f"Studio check failed (health={health_resp.status}, "
                            f"validate={val_resp.status}, valid={val_body.get('valid')})"
                        ),
                    )
                )
        except (
            OSError,
            RuntimeError,
            http.client.HTTPException,
            json.JSONDecodeError,
            ValueError,
            UnicodeDecodeError,
        ) as exc:
            checks.append(
                DoctorCheck(
                    name="self-test:studio",
                    category="self-test",
                    status="fail",
                    detail=f"Studio self-test error: {exc}",
                )
            )
        finally:
            if server is not None:
                if thread_started:
                    server.shutdown()
                server.server_close()
            if thread is not None and thread_started:
                thread.join(timeout=5)

    return checks


def run_doctor(workspace: Path | None = None, *, self_test: bool = False) -> DoctorReport:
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
        ("manim", "manim", "uv pip install 'minimal-agora[viz]'"),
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

    if self_test:
        checks.extend(run_self_test())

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
