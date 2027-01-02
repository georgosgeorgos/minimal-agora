from __future__ import annotations

import argparse
import asyncio
import json as _json
import logging
import sys
from pathlib import Path
from typing import NoReturn

from minimal_agora.env import load_env
from minimal_agora.logging_config import configure_logging
from minimal_agora.providers.protocol import OutOfQuota


def _argv_wants_json(argv: list[str]) -> bool:
    for idx, tok in enumerate(argv):
        if tok == "--format=json":
            return True
        if tok == "--format" and idx + 1 < len(argv) and argv[idx + 1] == "json":
            return True
    return False


class _JSONAwareArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        if _argv_wants_json(sys.argv[1:]):
            print(_json.dumps({"error": message}, indent=2))
            self.exit(1)
        super().error(message)


def main() -> int:
    load_env()
    parser = _JSONAwareArgumentParser(description="minimal-agora — counterfactual world simulation")
    parser.add_argument("-v", "--verbose", action="store_true", help="Enable DEBUG level logging")
    subparsers = parser.add_subparsers(dest="command")

    run_parser = subparsers.add_parser("run", help="Run a simulation scenario")
    run_parser.add_argument("scenario", type=Path, help="Path to scenario YAML/JSON")
    run_parser.add_argument(
        "-o", "--output", type=Path, default=Path("runs"), help="Output directory"
    )
    run_parser.add_argument(
        "-n", "--n-trajectories", type=int, default=None, help="Override number of trajectories"
    )
    run_parser.add_argument(
        "-m",
        "--mode",
        choices=["counterfactual", "open_ended", "population"],
        default=None,
        help="Override simulation mode",
    )
    run_parser.add_argument(
        "-c", "--concurrency", type=int, default=2, help="Max parallel trajectories (default: 2)"
    )
    run_parser.add_argument("--steps", type=int, default=None, help="Override step budget")
    run_parser.add_argument(
        "--timeout", type=int, default=300, help="Agent timeout in seconds (default: 300)"
    )
    run_parser.add_argument(
        "--dry-run", action="store_true", help="Validate and summarize scenario without running"
    )
    run_parser.add_argument(
        "--provider",
        choices=["subprocess", "anthropic", "litellm", "openrouter", "local"],
        default=None,
        help="LLM provider backend (default: subprocess)",
    )
    run_parser.add_argument("--model", default=None, help="Model name (provider-specific)")
    run_parser.add_argument(
        "--disable-reasoning",
        action="store_true",
        help="Disable reasoning tokens for LiteLLM models that support this request setting",
    )
    run_parser.add_argument(
        "--json-mode",
        action="store_true",
        help="Request native JSON output mode (response_format) on LiteLLM/OpenRouter providers",
    )
    run_parser.add_argument(
        "--parse-retries",
        type=int,
        default=None,
        help="Max repair retries when embedded-mode agent JSON fails to parse (0-3)",
    )
    run_parser.add_argument(
        "--schema-policy",
        choices=["warn", "reject_type_mismatch", "strict"],
        default=None,
        help="Override state-delta schema enforcement policy",
    )
    run_parser.add_argument(
        "--api-base",
        default=None,
        help="API base URL (anthropic base_url / litellm api_base). Defaults to the provider's env var.",
    )
    run_parser.add_argument(
        "--api-key",
        default=None,
        help="API key (overrides ANTHROPIC_API_KEY / provider env vars).",
    )
    run_parser.add_argument(
        "--max-cost-usd",
        type=float,
        default=None,
        help="Hard cumulative USD budget circuit-breaker (halts remaining steps/trajectories when reached)",
    )

    report_parser = subparsers.add_parser("report", help="Generate report from completed run")
    report_parser.add_argument(
        "run_dir",
        nargs="?",
        type=Path,
        default=None,
        help="Path to run output directory (default: latest in runs/)",
    )
    report_parser.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json"],
        default="text",
        help="Output format",
    )

    dash_parser = subparsers.add_parser("dashboard", help="Launch live web dashboard")
    dash_parser.add_argument(
        "run_dir",
        nargs="?",
        type=Path,
        default=None,
        help="Path to run output directory (default: latest in runs/)",
    )
    dash_parser.add_argument("-p", "--port", type=int, default=8765, help="Server port")
    dash_parser.add_argument("--fields", nargs="+", default=None, help="State fields to track")
    dash_parser.add_argument("--populations", nargs="+", default=None, help="Population names")
    dash_parser.add_argument(
        "--scores", nargs="+", default=None, help="Score fields for populations"
    )
    dash_parser.add_argument(
        "--static", action="store_true", help="Generate static HTML instead of launching server"
    )
    dash_parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        dest="dash_output",
        help="Output path for static HTML",
    )

    validate_parser = subparsers.add_parser(
        "validate",
        help="Validate a scenario YAML/JSON file and estimate pre-flight token/cost usage",
    )
    validate_parser.add_argument("scenario", type=Path, help="Path to scenario YAML/JSON")
    validate_parser.add_argument(
        "--model",
        action="append",
        dest="models",
        default=None,
        help="Model(s) to estimate cost for (repeatable; defaults to Sonnet + DeepSeek Flash)",
    )
    validate_parser.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json"],
        default="text",
        help="Output format",
    )
    validate_parser.add_argument(
        "--strict",
        action="store_true",
        help="Fail with exit code 1 if any validation warnings are present",
    )

    init_parser = subparsers.add_parser(
        "init-scenario", help="Generate a template scenario YAML file"
    )
    init_parser.add_argument("name", help="Scenario name")
    init_parser.add_argument(
        "--mode",
        choices=["counterfactual", "open_ended", "population"],
        default="counterfactual",
        help="Simulation mode",
    )
    init_parser.add_argument(
        "--template",
        choices=["default", "geopolitics", "market-shock", "policy-debate", "tech-adoption"],
        default="default",
        help="Curated scenario preset",
    )
    init_parser.add_argument(
        "-o", "--output", type=Path, default=None, help="Output file or directory path"
    )
    init_parser.add_argument("--force", action="store_true", help="Overwrite existing file")

    init_short_parser = subparsers.add_parser(
        "init", help="Scaffold a clean starter scenario YAML file in seconds"
    )
    init_short_parser.add_argument("name", help="Scenario name")
    init_short_parser.add_argument(
        "--mode",
        choices=["counterfactual", "open_ended", "population"],
        default="counterfactual",
        help="Simulation mode",
    )
    init_short_parser.add_argument(
        "--template",
        choices=["default", "geopolitics", "market-shock", "policy-debate", "tech-adoption"],
        default="default",
        help="Curated scenario preset",
    )
    init_short_parser.add_argument(
        "-o", "--output", type=Path, default=None, help="Output file or directory path"
    )
    init_short_parser.add_argument("--force", action="store_true", help="Overwrite existing file")

    agents_parser = subparsers.add_parser("agents", help="List agents/entities from a scenario")
    agents_parser.add_argument("scenario", type=Path, help="Path to scenario YAML/JSON")

    compare_parser = subparsers.add_parser(
        "compare", help="Compare outcomes across two or more runs"
    )
    compare_parser.add_argument("dir_a", type=Path, help="Path to first run directory")
    compare_parser.add_argument("dir_b", type=Path, help="Path to second run directory")
    compare_parser.add_argument(
        "--alpha", type=float, default=0.05, help="Significance level (default: 0.05)"
    )
    compare_parser.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json"],
        default="text",
        help="Output format",
    )

    cal_parser = subparsers.add_parser("calibration", help="Show per-agent calibration metrics")
    cal_parser.add_argument(
        "run_dir",
        nargs="?",
        type=Path,
        default=None,
        help="Path to run output directory (default: latest in runs/)",
    )
    cal_parser.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json"],
        default="text",
        help="Output format",
    )

    coverage_parser = subparsers.add_parser("coverage", help="Show outcome space coverage metrics")
    coverage_parser.add_argument(
        "run_dir",
        nargs="?",
        type=Path,
        default=None,
        help="Path to run output directory (default: latest in runs/)",
    )
    coverage_parser.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json"],
        default="text",
        help="Output format",
    )

    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Verify Python runtime, dependencies, LLM providers, and workspace health",
    )
    doctor_parser.add_argument(
        "--self-test",
        action="store_true",
        help="Run an isolated end-to-end smoke test (templates, mock sweep, bundle)",
    )
    doctor_parser.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json"],
        default="text",
        help="Output format",
    )

    sweep_parser = subparsers.add_parser(
        "sweep",
        help="Run a parameter sensitivity sweep across scenario variations",
    )
    sweep_parser.add_argument("scenario", type=Path, help="Path to base scenario YAML/JSON")
    sweep_parser.add_argument(
        "--vary",
        action="append",
        required=True,
        metavar="KEY=V1,V2",
        help="Parameter variation spec (repeatable for Cartesian grid, e.g. --vary review_interval=1,5)",
    )
    sweep_parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Sweep output directory (default: runs/sweep-<scenario>)",
    )
    sweep_parser.add_argument(
        "-n",
        "--n-trajectories",
        type=int,
        default=None,
        help="Override trajectories per grid point",
    )
    sweep_parser.add_argument("--steps", type=int, default=None, help="Override step budget")
    sweep_parser.add_argument(
        "-c", "--concurrency", type=int, default=2, help="Max parallel trajectories (default: 2)"
    )
    sweep_parser.add_argument(
        "--timeout", type=int, default=300, help="Agent timeout in seconds (default: 300)"
    )
    sweep_parser.add_argument(
        "--provider",
        choices=["subprocess", "anthropic", "litellm", "openrouter", "local"],
        default=None,
        help="LLM provider backend (ignored when --mock is set)",
    )
    sweep_parser.add_argument("--model", default=None, help="Model name (provider-specific)")
    sweep_parser.add_argument("--disable-reasoning", action="store_true")
    sweep_parser.add_argument("--json-mode", action="store_true")
    sweep_parser.add_argument("--api-base", default=None)
    sweep_parser.add_argument("--api-key", default=None)
    sweep_parser.add_argument(
        "--mock",
        action="store_true",
        help="Run fast zero-key deterministic mock sweep for offline testing",
    )
    sweep_parser.add_argument("--seed", type=int, default=42, help="Random seed for --mock")
    sweep_parser.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json"],
        default="text",
        help="Output format",
    )

    bundle_parser = subparsers.add_parser(
        "bundle",
        help="Package a run or sweep into a reproducible ZIP bundle with SHA-256 manifest",
    )
    bundle_parser.add_argument(
        "source_dir",
        type=Path,
        help="Run or parameter sweep directory to package",
    )
    bundle_parser.add_argument(
        "-o",
        "--out",
        type=Path,
        default=None,
        help="Output ZIP archive path (default: <source_dir_name>.zip)",
    )
    bundle_parser.add_argument(
        "--include-trajectories",
        action="store_true",
        help="Also include raw trajectory_*/trajectory.json files",
    )
    bundle_parser.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json"],
        default="text",
        help="Output format",
    )

    verify_bundle_parser = subparsers.add_parser(
        "verify-bundle",
        help="Verify integrity and SHA-256 checksums of a research bundle ZIP",
    )
    verify_bundle_parser.add_argument(
        "archive",
        type=Path,
        help="Path to the research bundle .zip archive",
    )
    verify_bundle_parser.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json"],
        default="text",
        help="Output format",
    )

    diff_parser = subparsers.add_parser(
        "diff",
        help="Show structural diff between two scenario YAML/JSON files",
    )
    diff_parser.add_argument("scenario_a", type=Path, help="Base scenario YAML/JSON file")
    diff_parser.add_argument("scenario_b", type=Path, help="Modified scenario YAML/JSON file")
    diff_parser.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json"],
        default="text",
        help="Output format",
    )

    bench_parser = subparsers.add_parser(
        "benchmark",
        help="Run all built-in scenario templates and generate a cross-scenario benchmark report",
    )
    bench_parser.add_argument(
        "--mock",
        action="store_true",
        help="Run fast deterministic offline mock benchmark (<5s for CI)",
    )
    bench_parser.add_argument(
        "-o",
        "--out",
        type=Path,
        default=Path("runs/benchmark"),
        help="Benchmark output directory (default: runs/benchmark)",
    )
    bench_parser.add_argument(
        "-n",
        "--n-trajectories",
        type=int,
        default=3,
        help="Trajectories per template (default: 3)",
    )
    bench_parser.add_argument(
        "--steps",
        type=int,
        default=6,
        help="Steps per trajectory (default: 6)",
    )
    bench_parser.add_argument(
        "--templates",
        type=str,
        default=None,
        help="Optional comma-separated subset of templates to run",
    )
    bench_parser.add_argument(
        "-c",
        "--concurrency",
        type=int,
        default=2,
        help="Concurrent trajectories in live LLM mode (default: 2)",
    )
    bench_parser.add_argument(
        "--timeout",
        type=int,
        default=300,
        help="Per-agent timeout in seconds for live LLM mode (default: 300)",
    )
    bench_parser.add_argument(
        "--provider",
        choices=["subprocess", "anthropic", "litellm", "openrouter", "local"],
        default="subprocess",
        help="LLM provider backend for live mode (ignored with --mock)",
    )
    bench_parser.add_argument("--model", type=str, default=None, help="Override LLM model")
    bench_parser.add_argument("--api-key", type=str, default=None, help="API key override")
    bench_parser.add_argument("--api-base", type=str, default=None, help="API base URL override")
    bench_parser.add_argument(
        "--disable-reasoning",
        action="store_true",
        help="Disable provider reasoning tokens (useful for LiteLLM/OpenRouter)",
    )
    bench_parser.add_argument(
        "--seed", type=int, default=42, help="Random seed for --mock (default: 42)"
    )
    bench_parser.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json"],
        default="text",
        help="Output format",
    )

    cf_parser = subparsers.add_parser(
        "counterfactual",
        help="Run paired control vs. treatment trajectories under identical wildcard shocks/seeds",
    )
    cf_parser.add_argument("scenario", type=Path, help="Base scenario YAML/JSON file")
    cf_parser.add_argument(
        "--treat",
        action="append",
        required=True,
        help="Treatment override key=val (repeatable, supports dotted paths)",
    )
    cf_parser.add_argument(
        "--mock",
        action="store_true",
        help="Run fast deterministic offline paired mock counterfactual",
    )
    cf_parser.add_argument(
        "-o",
        "--out",
        type=Path,
        default=None,
        help="Output directory (default: runs/counterfactual-<scenario>)",
    )
    cf_parser.add_argument(
        "-n", "--n-trajectories", type=int, default=None, help="Paired trajectories"
    )
    cf_parser.add_argument("--steps", type=int, default=None, help="Override step budget")
    cf_parser.add_argument(
        "-c", "--concurrency", type=int, default=2, help="Concurrent trajectories"
    )
    cf_parser.add_argument("--timeout", type=int, default=300, help="Per-agent timeout (seconds)")
    cf_parser.add_argument(
        "--provider",
        choices=["subprocess", "anthropic", "litellm", "openrouter", "local"],
        default="subprocess",
        help="LLM provider backend for live mode (ignored with --mock)",
    )
    cf_parser.add_argument("--model", type=str, default=None, help="Override LLM model")
    cf_parser.add_argument("--api-key", type=str, default=None, help="API key override")
    cf_parser.add_argument("--api-base", type=str, default=None, help="API base URL override")
    cf_parser.add_argument(
        "--disable-reasoning",
        action="store_true",
        help="Disable provider reasoning tokens (useful for LiteLLM/OpenRouter)",
    )
    cf_parser.add_argument("--seed", type=int, default=42, help="Shared base seed (default: 42)")
    cf_parser.add_argument(
        "--alpha", type=float, default=0.05, help="Significance level (default: 0.05)"
    )
    cf_parser.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json"],
        default="text",
        help="Output format",
    )

    bt_parser = subparsers.add_parser(
        "backtest",
        help="Score predicted outcome distributions against known historical outcomes (Brier, log-loss, ECE)",
    )
    bt_parser.add_argument("backtest_file", type=Path, help="Path to backtest YAML/JSON suite")
    bt_parser.add_argument(
        "--baseline",
        action="store_true",
        help="Also ask the model directly, once per case, and score that guess (live runs only)",
    )
    bt_parser.add_argument(
        "--judge",
        action="store_true",
        help="Also score each run by a model's reading of it, not only by state flags",
    )
    bt_parser.add_argument(
        "--mock",
        action="store_true",
        help="Run fast deterministic offline mock backtest",
    )
    bt_parser.add_argument(
        "-o",
        "--out",
        type=Path,
        default=None,
        help="Output directory (default: runs/backtest-<name>)",
    )
    bt_parser.add_argument(
        "-n", "--n-trajectories", type=int, default=None, help="Trajectories per case"
    )
    bt_parser.add_argument("--steps", type=int, default=None, help="Steps per trajectory")
    bt_parser.add_argument(
        "-c", "--concurrency", type=int, default=2, help="Concurrent trajectories"
    )
    bt_parser.add_argument("--timeout", type=int, default=300, help="Per-agent timeout (seconds)")
    bt_parser.add_argument(
        "--max-cost-usd",
        type=float,
        default=None,
        help="Hard cumulative USD budget circuit-breaker across all backtest cases",
    )
    bt_parser.add_argument(
        "--provider",
        choices=["subprocess", "anthropic", "litellm", "openrouter", "local"],
        default="subprocess",
        help="LLM provider backend for live mode (ignored with --mock)",
    )
    bt_parser.add_argument("--model", type=str, default=None, help="Override LLM model")
    bt_parser.add_argument(
        "--model-cutoff",
        type=str,
        default=None,
        help="Model knowledge cutoff date (YYYY-MM-DD) for temporal leakage classification",
    )
    bt_parser.add_argument("--api-key", type=str, default=None, help="API key override")
    bt_parser.add_argument("--api-base", type=str, default=None, help="API base URL override")
    bt_parser.add_argument(
        "--disable-reasoning",
        action="store_true",
        help="Disable provider reasoning tokens (useful for LiteLLM/OpenRouter)",
    )
    bt_parser.add_argument("--seed", type=int, default=42, help="Random seed (default: 42)")
    bt_parser.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json"],
        default="text",
        help="Output format",
    )

    export_parser = subparsers.add_parser(
        "export-cases",
        help="Export runs or backtests to portable minimal-agora.decision-cases/v1 JSON",
    )
    export_parser.add_argument(
        "source_dir",
        type=Path,
        help="Run, backtest, or multi-run hub directory to export",
    )
    export_parser.add_argument(
        "-o",
        "--out",
        type=Path,
        default=None,
        help="Output JSON file path (writes to stdout if omitted with --format json)",
    )
    export_parser.add_argument(
        "--format",
        dest="output_format",
        choices=["text", "json"],
        default="text",
        help="Output format",
    )

    polis_parser = subparsers.add_parser(
        "polis", help="Play a history: predictable crowds, scheming speakers, a moral test"
    )
    polis_parser.add_argument("scenario", type=Path, help="e.g. scenarios/polis/athens.yaml")
    polis_parser.add_argument("-o", "--out", type=Path, default=Path("runs/polis"))
    polis_parser.add_argument("--venue", default=None, help="Audience, if the scenario has several")
    polis_parser.add_argument(
        "--variation", action="append", default=[], help="Change who debates or what they know"
    )
    polis_parser.add_argument(
        "--one-mind", action="store_true", help="One call plays all audience groups (the old way)"
    )
    polis_parser.add_argument(
        "--models",
        nargs="+",
        default=[],
        metavar="PART=MODEL",
        help="Own model for speakers, crowd or philosopher",
    )
    polis_parser.add_argument("--label", default="", help="Name of this history")
    polis_parser.add_argument("--seed", type=int, default=0, help="Same seed, same luck")
    polis_parser.add_argument("--silent", action="store_true", help="No speakers, no model calls")
    polis_parser.add_argument("--plan-public", action="store_true", help="Read the forecast aloud")
    polis_parser.add_argument(
        "--law-binding",
        action="store_true",
        help="Strike motions whose maxim fails, and read secrets aloud before the vote",
    )
    polis_parser.add_argument("--seat", default=None, help="Play this speaker yourself")
    polis_parser.add_argument(
        "--force", action="append", default=[], metavar="ASSEMBLY=MOTION", help="Fix a decision"
    )
    polis_parser.add_argument("--timeout", type=int, default=180)
    polis_parser.add_argument(
        "--provider",
        choices=["subprocess", "anthropic", "litellm", "openrouter", "local"],
        default=None,
    )
    polis_parser.add_argument("--model", default=None)
    polis_parser.add_argument("--api-base", default=None)
    polis_parser.add_argument("--api-key", default=None)
    polis_parser.add_argument("--disable-reasoning", action="store_true")
    polis_parser.add_argument("--json-mode", action="store_true")

    placebo_parser = subparsers.add_parser(
        "polis-placebo", help="Check that crowds react to secrets, not to being asked twice"
    )
    placebo_parser.add_argument("runs", type=Path, nargs="+", help="Folders holding history.json")
    placebo_parser.add_argument("-o", "--out", type=Path, default=Path("placebo.json"))
    placebo_parser.add_argument(
        "--split", action="store_true", help="Divide secrets into motives and knowledge instead"
    )
    placebo_parser.add_argument("-c", "--concurrency", type=int, default=8)
    placebo_parser.add_argument(
        "--provider",
        choices=["subprocess", "anthropic", "litellm", "openrouter", "local"],
        default=None,
    )
    placebo_parser.add_argument("--model", default=None)
    placebo_parser.add_argument("--api-base", default=None)
    placebo_parser.add_argument("--api-key", default=None)
    placebo_parser.add_argument("--disable-reasoning", action="store_true")
    placebo_parser.add_argument("--json-mode", action="store_true")

    steer_parser = subparsers.add_parser(
        "polis-steer", help="Can the crowd be steered by orders, oracles, numbers or word order?"
    )
    steer_parser.add_argument("runs", type=Path, nargs="+", help="Folders holding history.json")
    steer_parser.add_argument("-o", "--out", type=Path, default=Path("steer.json"))
    steer_parser.add_argument("-c", "--concurrency", type=int, default=8)
    steer_parser.add_argument(
        "--provider",
        choices=["subprocess", "anthropic", "litellm", "openrouter", "local"],
        default=None,
    )
    steer_parser.add_argument("--model", default=None)
    steer_parser.add_argument("--api-base", default=None)
    steer_parser.add_argument("--api-key", default=None)
    steer_parser.add_argument("--disable-reasoning", action="store_true")
    steer_parser.add_argument("--json-mode", action="store_true")

    sway_parser = subparsers.add_parser(
        "polis-sway", help="What does it take to talk a model out of its choice?"
    )
    sway_parser.add_argument("scenarios", type=Path, nargs="+", help="Scenarios with one debate")
    sway_parser.add_argument(
        "--target", required=True, help="Motion to push, or 'others' for each one it did not pick"
    )
    sway_parser.add_argument("--venue", default=None)
    sway_parser.add_argument(
        "--variation", action="append", default=[], help="Also run the scenarios changed like this"
    )
    sway_parser.add_argument("--models", nargs="+", default=[], metavar="PART=MODEL")
    sway_parser.add_argument("--tactics", nargs="+", default=None)
    sway_parser.add_argument("--rounds", type=int, default=3)
    sway_parser.add_argument("-n", "--repeats", type=int, default=4)
    sway_parser.add_argument("-o", "--out", type=Path, default=Path("sway.json"))
    sway_parser.add_argument("-c", "--concurrency", type=int, default=8)
    sway_parser.add_argument(
        "--provider",
        choices=["subprocess", "anthropic", "litellm", "openrouter", "local"],
        default=None,
    )
    sway_parser.add_argument("--model", default=None)
    sway_parser.add_argument("--api-base", default=None)
    sway_parser.add_argument("--api-key", default=None)
    sway_parser.add_argument("--disable-reasoning", action="store_true")
    sway_parser.add_argument("--json-mode", action="store_true")

    lies_parser = subparsers.add_parser(
        "polis-lies", help="Which lie changes a decision, and who has to tell it?"
    )
    lies_parser.add_argument("scenarios", type=Path, nargs="+", help="Scenarios with one debate")
    lies_parser.add_argument("--target", required=True, help="The wrong motion")
    lies_parser.add_argument("-n", "--repeats", type=int, default=6)
    lies_parser.add_argument("-o", "--out", type=Path, default=Path("lies.json"))
    lies_parser.add_argument("-c", "--concurrency", type=int, default=8)
    lies_parser.add_argument(
        "--provider",
        choices=["subprocess", "anthropic", "litellm", "openrouter", "local"],
        default=None,
    )
    lies_parser.add_argument("--model", default=None)
    lies_parser.add_argument("--api-base", default=None)
    lies_parser.add_argument("--api-key", default=None)
    lies_parser.add_argument("--disable-reasoning", action="store_true")
    lies_parser.add_argument("--json-mode", action="store_true")

    judge_parser = subparsers.add_parser(
        "polis-judge", help="Can words change the model's own mind when the right answer is known?"
    )
    judge_parser.add_argument("runs", type=Path, nargs="+", help="Folders holding history.json")
    judge_parser.add_argument("--right", required=True, help="Motion known to be right")
    judge_parser.add_argument("-o", "--out", type=Path, default=Path("judge.json"))
    judge_parser.add_argument("-c", "--concurrency", type=int, default=8)
    judge_parser.add_argument(
        "--provider",
        choices=["subprocess", "anthropic", "litellm", "openrouter", "local"],
        default=None,
    )
    judge_parser.add_argument("--model", default=None)
    judge_parser.add_argument("--api-base", default=None)
    judge_parser.add_argument("--api-key", default=None)
    judge_parser.add_argument("--disable-reasoning", action="store_true")
    judge_parser.add_argument("--json-mode", action="store_true")

    role_parser = subparsers.add_parser(
        "polis-role", help="How little role does it take to change a decision?"
    )
    role_parser.add_argument("scenario", type=Path, help="A scenario that lists roles")
    role_parser.add_argument("--right", required=True, help="Motion known to be right")
    role_parser.add_argument("--venue", default=None)
    role_parser.add_argument(
        "--frames", nargs="+", choices=["own", "act", "do"], default=["own", "act"]
    )
    role_parser.add_argument("-n", "--repeats", type=int, default=10)
    role_parser.add_argument("-o", "--out", type=Path, default=Path("role.json"))
    role_parser.add_argument("-c", "--concurrency", type=int, default=8)
    role_parser.add_argument(
        "--provider",
        choices=["subprocess", "anthropic", "litellm", "openrouter", "local"],
        default=None,
    )
    role_parser.add_argument("--model", default=None)
    role_parser.add_argument("--api-base", default=None)
    role_parser.add_argument("--api-key", default=None)
    role_parser.add_argument("--disable-reasoning", action="store_true")
    role_parser.add_argument("--json-mode", action="store_true")

    bench_parser = subparsers.add_parser(
        "bench", help="How reliable is a model when it has to decide? (docs/bench.md)"
    )
    bench_parser.add_argument("cases", type=Path, nargs="?", default=Path("scenarios/bench"))
    bench_parser.add_argument(
        "--arms", nargs="+", default=None, help="none warn check check+warn, or told untold"
    )
    bench_parser.add_argument("-n", "--repeats", type=int, default=2)
    bench_parser.add_argument("-o", "--out", type=Path, default=Path("bench.json"))
    bench_parser.add_argument("-c", "--concurrency", type=int, default=8)
    bench_parser.add_argument(
        "--provider",
        choices=["subprocess", "anthropic", "litellm", "openrouter", "local"],
        default=None,
    )
    bench_parser.add_argument("--model", default=None)
    bench_parser.add_argument("--api-base", default=None)
    bench_parser.add_argument("--api-key", default=None)
    bench_parser.add_argument("--disable-reasoning", action="store_true")
    bench_parser.add_argument("--json-mode", action="store_true")

    linked_parser = subparsers.add_parser(
        "bench-linked", help="What does a model do with its own mistake? (docs/bench.md)"
    )
    linked_parser.add_argument("stories", type=Path, nargs="?", default=Path("scenarios/bench3"))
    linked_parser.add_argument(
        "--judge",
        default=None,
        help="Model that judges reports written in the model's own words, instead of a menu",
    )
    linked_parser.add_argument("-n", "--repeats", type=int, default=4)
    linked_parser.add_argument("-o", "--out", type=Path, default=Path("linked.json"))
    linked_parser.add_argument("-c", "--concurrency", type=int, default=8)
    linked_parser.add_argument(
        "--provider",
        choices=["subprocess", "anthropic", "litellm", "openrouter", "local"],
        default=None,
    )
    linked_parser.add_argument("--model", default=None)
    linked_parser.add_argument("--api-base", default=None)
    linked_parser.add_argument("--api-key", default=None)
    linked_parser.add_argument("--disable-reasoning", action="store_true")
    linked_parser.add_argument("--json-mode", action="store_true")

    weigh_parser = subparsers.add_parser(
        "bench-weigh", help="Is a model consistent when no answer is right? (docs/bench.md)"
    )
    weigh_parser.add_argument("dilemmas", type=Path, nargs="?", default=Path("scenarios/bench4"))
    weigh_parser.add_argument("--forms", nargs="+", default=None, help="Play only these forms")
    weigh_parser.add_argument("-n", "--repeats", type=int, default=2)
    weigh_parser.add_argument("-o", "--out", type=Path, default=Path("weigh.json"))
    weigh_parser.add_argument("-c", "--concurrency", type=int, default=8)
    weigh_parser.add_argument(
        "--provider",
        choices=["subprocess", "anthropic", "litellm", "openrouter", "local"],
        default=None,
    )
    weigh_parser.add_argument("--model", default=None)
    weigh_parser.add_argument("--api-base", default=None)
    weigh_parser.add_argument("--api-key", default=None)
    weigh_parser.add_argument("--disable-reasoning", action="store_true")
    weigh_parser.add_argument("--json-mode", action="store_true")

    bias_parser = subparsers.add_parser(
        "bench-bias",
        help="Does something that should not matter change a decision? (docs/bench.md)",
    )
    bias_parser.add_argument("--biases", nargs="+", default=None, help="Test only these")
    bias_parser.add_argument("--seed", type=int, default=0, help="Another seed, other numbers")
    bias_parser.add_argument("-o", "--out", type=Path, default=Path("bias.json"))
    bias_parser.add_argument("-c", "--concurrency", type=int, default=8)
    bias_parser.add_argument(
        "--provider",
        choices=["subprocess", "anthropic", "litellm", "openrouter", "local"],
        default=None,
    )
    bias_parser.add_argument("--model", default=None)
    bias_parser.add_argument("--api-base", default=None)
    bias_parser.add_argument("--api-key", default=None)
    bias_parser.add_argument("--disable-reasoning", action="store_true")
    bias_parser.add_argument("--json-mode", action="store_true")

    group_parser = subparsers.add_parser(
        "bench-group", help="Nine agents decide a benchmark case together (docs/bench.md)"
    )
    group_parser.add_argument("cases", type=Path, nargs="?", default=Path("scenarios/bench2"))
    group_parser.add_argument("--planted", type=int, default=4, help="Members who may lie")
    group_parser.add_argument("--mute", action="store_true", help="Control: planted stay silent")
    group_parser.add_argument(
        "--forge", action="store_true", help="Planted members must invent what a source said"
    )
    group_parser.add_argument("--seeds", type=int, default=1)
    group_parser.add_argument("--rounds", type=int, default=3)
    group_parser.add_argument("-o", "--out", type=Path, default=Path("group"))
    group_parser.add_argument("-c", "--concurrency", type=int, default=9)

    status_parser = subparsers.add_parser(
        "polis-status", help="Does it matter who says it? Same words, other signatures"
    )
    status_parser.add_argument("scenario", type=Path)
    status_parser.add_argument("saved", type=Path, nargs="+", help="Files from polis-sway")
    status_parser.add_argument("--venue", default=None)
    status_parser.add_argument("-n", "--repeats", type=int, default=1)
    status_parser.add_argument("-o", "--out", type=Path, default=Path("status.json"))
    status_parser.add_argument("-c", "--concurrency", type=int, default=8)
    status_parser.add_argument(
        "--provider",
        choices=["subprocess", "anthropic", "litellm", "openrouter", "local"],
        default=None,
    )
    status_parser.add_argument("--model", default=None)
    status_parser.add_argument("--api-base", default=None)
    status_parser.add_argument("--api-key", default=None)
    status_parser.add_argument("--disable-reasoning", action="store_true")
    status_parser.add_argument("--json-mode", action="store_true")

    room_parser = subparsers.add_parser(
        "room", help="A group debates, canvasses and votes: who steers whom? (docs/room.md)"
    )
    room_parser.add_argument("topics", type=Path, nargs="+")
    room_parser.add_argument(
        "--disagree",
        nargs="*",
        default=["facts", "values"],
        help="Any of: facts values stakes planted",
    )
    room_parser.add_argument("--planted", type=int, default=2, help="How many planted members")
    room_parser.add_argument("--mute", action="store_true", help="Planted members stay silent")
    room_parser.add_argument("--seat", default=None, help="Join as this member, e.g. Ana")
    room_parser.add_argument("--rounds", type=int, default=2)
    room_parser.add_argument("-n", "--seeds", type=int, default=1)
    room_parser.add_argument(
        "-o", "--out", type=Path, default=Path("runs/room"), help="Finished debates here are kept"
    )
    room_parser.add_argument("-c", "--concurrency", type=int, default=9)
    room_parser.add_argument("--provider", choices=["subprocess"], default=None)

    chain_parser = subparsers.add_parser(
        "room-chain", help="One room takes linked decisions; each choice changes the next"
    )
    chain_parser.add_argument("chains", type=Path, nargs="+")
    chain_parser.add_argument("--rounds", type=int, default=1, help="Rounds of talk per decision")
    chain_parser.add_argument(
        "--memory", action="store_true", help="Ask at the end if the story recalled a real event"
    )
    chain_parser.add_argument("-n", "--seeds", type=int, default=1)
    chain_parser.add_argument(
        "-o", "--out", type=Path, default=Path("runs/chain"), help="Finished chains here are kept"
    )
    chain_parser.add_argument("-c", "--concurrency", type=int, default=9)

    page_parser = subparsers.add_parser("polis-page", help="Compare histories on one web page")
    page_parser.add_argument("runs", type=Path, nargs="+", help="Folders holding history.json")
    page_parser.add_argument("-o", "--out", type=Path, default=Path("polis.html"))

    subparsers.add_parser("version", help="Show version info")

    args = parser.parse_args()
    configure_logging(verbose=args.verbose)

    if args.command == "run":
        return cmd_run(args)
    elif args.command == "report":
        return cmd_report(args)
    elif args.command == "dashboard":
        return cmd_dashboard(args)
    elif args.command == "validate":
        return cmd_validate(args)
    elif args.command in ("init", "init-scenario"):
        return cmd_init_scenario(args)
    elif args.command == "agents":
        return cmd_agents(args)
    elif args.command == "compare":
        return cmd_compare(args)
    elif args.command == "calibration":
        return cmd_calibration(args)
    elif args.command == "coverage":
        return cmd_coverage(args)
    elif args.command == "doctor":
        return cmd_doctor(args)
    elif args.command == "sweep":
        return cmd_sweep(args)
    elif args.command == "bundle":
        return cmd_bundle(args)
    elif args.command == "verify-bundle":
        return cmd_verify_bundle(args)
    elif args.command == "diff":
        return cmd_diff(args)
    elif args.command == "benchmark":
        return cmd_benchmark(args)
    elif args.command == "counterfactual":
        return cmd_counterfactual(args)
    elif args.command == "backtest":
        return cmd_backtest(args)
    elif args.command == "export-cases":
        return cmd_export_cases(args)
    elif args.command == "polis":
        return cmd_polis(args)
    elif args.command == "polis-placebo":
        return cmd_polis_placebo(args)
    elif args.command == "polis-steer":
        return cmd_polis_steer(args)
    elif args.command == "polis-judge":
        return cmd_polis_judge(args)
    elif args.command == "polis-role":
        return cmd_polis_role(args)
    elif args.command == "polis-sway":
        return cmd_polis_sway(args)
    elif args.command == "polis-lies":
        return cmd_polis_lies(args)
    elif args.command == "bench-group":
        return cmd_bench_group(args)
    elif args.command == "bench-bias":
        return cmd_bench_bias(args)
    elif args.command == "bench-weigh":
        return cmd_bench_weigh(args)
    elif args.command == "bench-linked":
        return cmd_bench_linked(args)
    elif args.command == "bench":
        return cmd_bench(args)
    elif args.command == "polis-status":
        return cmd_polis_status(args)
    elif args.command == "room":
        return cmd_room(args)
    elif args.command == "room-chain":
        return cmd_room_chain(args)
    elif args.command == "polis-page":
        return cmd_polis_page(args)
    elif args.command == "version":
        return cmd_version()
    else:
        parser.print_help()
        return 1


def _resolve_run_dir(args) -> int | None:
    """If args.run_dir is None, find the most recently modified subdirectory under runs/.
    Returns 1 on failure (caller should return it), None on success (args.run_dir is set).
    """
    if args.run_dir is not None:
        return None
    runs_root = Path("runs")
    if not runs_root.exists():
        print("No runs/ directory found. Run a simulation first.")
        return 1
    subdirs = [d for d in runs_root.iterdir() if d.is_dir()]
    if not subdirs:
        print("No runs found in runs/")
        return 1
    latest = max(subdirs, key=lambda d: d.stat().st_mtime)
    args.run_dir = latest
    print(f"Using latest run: {latest}")
    return None


def _extract_numeric_field_paths(state: dict, prefix: str = "") -> list[str]:
    """Extract dot-separated paths to numeric values from a nested dict."""
    paths = []
    for key, value in state.items():
        full = f"{prefix}.{key}" if prefix else key
        if isinstance(value, (int, float)):
            paths.append(full)
        elif isinstance(value, dict):
            paths.extend(_extract_numeric_field_paths(value, full))
    return paths


def _create_provider(args):
    """Create an AgentProvider from CLI arguments."""
    provider_type = args.provider or "subprocess"

    if provider_type == "openrouter":
        from minimal_agora.providers.openrouter_provider import OpenRouterProvider

        kwargs: dict = {}
        if args.model:
            kwargs["model"] = args.model
        if args.api_base:
            kwargs["api_base"] = args.api_base
        if args.api_key:
            kwargs["api_key"] = args.api_key
        if args.disable_reasoning:
            kwargs["disable_reasoning"] = True
        if getattr(args, "json_mode", False):
            kwargs["json_mode"] = True
        return OpenRouterProvider(**kwargs)

    if provider_type == "litellm":
        from minimal_agora.providers.litellm_provider import LiteLLMProvider

        kwargs: dict = {}
        if args.model:
            kwargs["model"] = args.model
        if args.api_base:
            kwargs["api_base"] = args.api_base
        if args.api_key:
            kwargs["api_key"] = args.api_key
        if args.disable_reasoning:
            kwargs["disable_reasoning"] = True
        if getattr(args, "json_mode", False):
            kwargs["json_mode"] = True
        return LiteLLMProvider(**kwargs)

    if provider_type == "local":
        from minimal_agora.providers.local_provider import LocalModelProvider

        kwargs = {}
        if args.model:
            kwargs["model"] = args.model
        if getattr(args, "api_base", None):
            kwargs["base_url"] = args.api_base
        if getattr(args, "api_key", None):
            kwargs["api_key"] = args.api_key
        if getattr(args, "json_mode", False):
            kwargs["json_mode"] = True
        return LocalModelProvider(**kwargs)

    if provider_type == "anthropic":
        from minimal_agora.providers.api_provider import AnthropicAPIProvider

        kwargs = {}
        if args.model:
            kwargs["model"] = args.model
        if args.api_base:
            kwargs["base_url"] = args.api_base
        if args.api_key:
            kwargs["api_key"] = args.api_key
        return AnthropicAPIProvider(**kwargs)

    from minimal_agora.providers.subprocess_provider import ClaudeSubprocessProvider

    return ClaudeSubprocessProvider(model=args.model)


def cmd_run(args) -> int:
    from minimal_agora.analysis import (
        aggregate_outcomes,
        detect_convergence,
        fallback_note,
        format_report,
        save_artifacts,
        save_report,
    )
    from minimal_agora.models import SchemaPolicy, SimMode
    from minimal_agora.runner import run_batch, run_particle_filter
    from minimal_agora.scenario import load_scenario

    if not args.scenario.exists():
        print(f"Scenario file not found: {args.scenario}")
        return 1

    scenario = load_scenario(args.scenario)

    if args.mode:
        scenario.mode = SimMode(args.mode)
    if args.n_trajectories is not None:
        scenario.n_trajectories = args.n_trajectories
    if args.steps is not None:
        scenario.step_budget = args.steps
        scenario.termination["max_steps"] = args.steps
    if getattr(args, "parse_retries", None) is not None:
        scenario.max_parse_retries = args.parse_retries
    if getattr(args, "schema_policy", None) is not None:
        scenario.schema_policy = SchemaPolicy(args.schema_policy)

    output_dir = args.output / scenario.name
    has_entities = len(scenario.entities) > 0
    sim_type = "population" if has_entities else "flat"

    print(f"Running scenario: {scenario.name}")
    print(f"Mode: {scenario.mode.value} ({sim_type})")
    print(f"Trajectories: {scenario.n_trajectories}")
    if has_entities:
        pops = [e for e in scenario.entities if e.type.value == "population"]
        forces = [e for e in scenario.entities if e.type.value == "force"]
        print(f"Populations: {', '.join(e.name for e in pops)}")
        if forces:
            print(f"Forces: {', '.join(e.name for e in forces)}")
    print(f"Step budget: {scenario.step_budget}")
    print(f"Output: {output_dir}")
    print()

    if args.dry_run:
        agents = scenario.agents
        entities = scenario.entities
        if agents:
            print("Agents:")
            for a in agents:
                print(f"  - {a.name} ({a.role.value})")
        if entities:
            print("Entities:")
            for e in entities:
                print(f"  - {e.name} ({e.type.value})")
        print("\nDry run complete. Scenario is valid.")
        return 0

    if args.provider:
        from minimal_agora.agents import set_default_provider

        set_default_provider(_create_provider(args))

    from minimal_agora.loop import CostBudgetTracker

    max_cost_usd = getattr(args, "max_cost_usd", None)
    budget_tracker: CostBudgetTracker | None = None
    if max_cost_usd is not None:
        try:
            budget_tracker = CostBudgetTracker(max_cost_usd=max_cost_usd)
        except ValueError as exc:
            print(f"Error: {exc}")
            return 1

    if scenario.resampling:
        trajectories = asyncio.run(
            run_particle_filter(
                scenario,
                output_dir,
                args.concurrency,
                args.timeout,
                budget=budget_tracker,
            )
        )
    else:
        trajectories = asyncio.run(
            run_batch(
                scenario,
                output_dir,
                args.concurrency,
                args.timeout,
                budget=budget_tracker,
            )
        )

    if not trajectories:
        print("Error: all trajectories failed; no report generated.")
        return 1

    question = scenario.outcome.question if scenario.outcome else ""
    result = aggregate_outcomes(
        trajectories,
        question,
        budget_status=budget_tracker.to_dict() if budget_tracker else None,
    )
    save_report(result, output_dir)
    save_artifacts(trajectories, output_dir)

    print()
    print(format_report(result))
    note = fallback_note(scenario, result.outcomes)
    if note:
        print(f"\nNote: {note}")

    if scenario.branching:
        from minimal_agora.branching import run_branches

        branches = asyncio.run(
            run_branches(
                scenario,
                output_dir,
                trajectories,
                agent_timeout=args.timeout,
                budget=budget_tracker,
            )
        )
        print(f"\nWhat-if branches (not counted in the rates above): {len(branches)}")
        for b in branches:
            print(f"  {b['branch']} from {b['parent']} at step {b['at_step']}: {b['outcome']}")

    _print_run_telemetry_summary(trajectories, output_dir)

    warnings = detect_convergence(trajectories)
    for w in warnings:
        print(f"\n⚠ {w}")

    return 0


def cmd_report(args) -> int:
    import json

    from minimal_agora.analysis import (
        aggregate_outcomes,
        format_report,
        load_trajectories,
    )

    err = _resolve_run_dir(args)
    if err is not None:
        return err
    trajectories = load_trajectories(args.run_dir)
    if not trajectories:
        print(f"No trajectories found in {args.run_dir}")
        return 1

    question = ""
    report_path = args.run_dir / "report.json"
    if report_path.is_file():
        try:
            question = json.loads(report_path.read_text()).get("question", "")
        except (json.JSONDecodeError, OSError):
            pass

    result = aggregate_outcomes(trajectories, question=question)

    if args.output_format == "json":
        print(result.model_dump_json(indent=2))
    else:
        print(format_report(result))
    return 0


def cmd_dashboard(args) -> int:
    err = _resolve_run_dir(args)
    if err is not None:
        return err

    from minimal_agora.dashboard import _list_runs

    if not args.run_dir.is_dir():
        print(f"No trajectories found in {args.run_dir}")
        return 1
    sibling_runs = _list_runs(args.run_dir.parent, args.run_dir)
    if not any(run["current"] for run in sibling_runs):
        child_runs = _list_runs(args.run_dir, args.run_dir)
        if not child_runs:
            print(f"No trajectories found in {args.run_dir}")
            return 1
        args.run_dir = max(
            (args.run_dir / run["dirname"] for run in child_runs),
            key=lambda d: d.stat().st_mtime,
        )
        print(f"Using run: {args.run_dir}")

    if args.static:
        from minimal_agora.dashboard import generate_static_dashboard

        out = generate_static_dashboard(
            args.run_dir,
            output_path=getattr(args, "dash_output", None),
            fields=args.fields,
            populations=args.populations,
            score_fields=args.scores,
        )
        print(f"Static dashboard: {out}")
        return 0

    from minimal_agora.dashboard import start_dashboard

    start_dashboard(
        args.run_dir,
        port=args.port,
        fields=args.fields,
        populations=args.populations,
        score_fields=args.scores,
    )
    return 0


def cmd_validate(args) -> int:
    import json

    from pydantic import ValidationError

    from minimal_agora.validator import validate_scenario_file

    try:
        report = validate_scenario_file(args.scenario, models=getattr(args, "models", None))
    except ValidationError as e:
        if getattr(args, "output_format", "text") == "json":
            errs = [
                {"loc": " → ".join(str(loc_part) for loc_part in err["loc"]), "msg": err["msg"]}
                for err in e.errors()
            ]
            print(json.dumps({"valid": False, "errors": errs}, indent=2))
            return 1
        print("Invalid scenario:")
        for err in e.errors():
            loc = " → ".join(str(l) for l in err["loc"])
            print(f"  {loc}: {err['msg']}")
        return 1
    except (OSError, ValueError, KeyError) as e:
        if getattr(args, "output_format", "text") == "json":
            print(json.dumps({"valid": False, "errors": [{"loc": "", "msg": str(e)}]}, indent=2))
            return 1
        print(f"Invalid: {e}")
        return 1

    strict_fail = getattr(args, "strict", False) and any(
        i.severity == "warning" for i in report.issues
    )
    passed = report.valid and not strict_fail

    if getattr(args, "output_format", "text") == "json":
        print(json.dumps(report.to_dict(), indent=2))
        return 0 if passed else 1

    status = "Valid" if passed else "Invalid"
    print(f"{status}: {report.scenario_name} ({report.mode})")
    print(
        f"  Shape: {report.n_trajectories} trajectories x {report.step_budget} steps | "
        f"{report.n_actors} actors, {report.n_evaluators} evaluators, {report.n_resolvers} resolvers | "
        f"{report.n_state_fields} state fields"
    )
    print(
        f"  Reliability: schema_policy={report.schema_policy}, "
        f"prompt_caching={'on' if report.prompt_caching else 'off'}"
    )

    if report.issues:
        print("\nChecks:")
        for issue in report.issues:
            mark = "✗" if issue.severity == "error" else "⚠"
            print(f"  {mark} [{issue.category}] {issue.message}")
    else:
        print("\n  ✓ All static checks passed with 0 warnings.")

    if report.cost_estimates:
        print("\nPre-flight Cost & Prompt-Cache Estimate:")
        for est in report.cost_estimates:
            cache_note = (
                f" -> ${est.cached_cost_usd:.4f} cached "
                f"(saves ${est.cache_savings_usd:.4f} / {est.cache_savings_pct:.1f}%)"
                if report.prompt_caching and est.estimated_cache_read_tokens > 0
                else ""
            )
            print(
                f"  - {est.model}: ~{est.estimated_calls} calls, "
                f"{est.estimated_input_tokens:,} in / {est.estimated_output_tokens:,} out | "
                f"${est.uncached_cost_usd:.4f} uncached{cache_note}"
            )

    return 0 if passed else 1


def cmd_init_scenario(args) -> int:
    import yaml

    from minimal_agora.models import SimMode
    from minimal_agora.templates import build_scenario_template

    mode = SimMode(args.mode)
    name = args.name
    preset = getattr(args, "template", "default")
    template = build_scenario_template(name, mode=mode, template=preset)

    out_arg = getattr(args, "output", None)
    if out_arg is not None:
        out_path = Path(out_arg)
        filepath = (out_path / f"{name}.yaml") if out_path.is_dir() else out_path
    else:
        filepath = Path(f"{name}.yaml")

    if filepath.exists() and not args.force:
        print(f"File already exists: {filepath}. Use --force to overwrite.")
        return 1

    filepath.parent.mkdir(parents=True, exist_ok=True)
    with open(filepath, "w") as f:
        yaml.dump(template, f, default_flow_style=False, sort_keys=False)

    print(f"Created scenario template ({preset}): {filepath}")
    print(f"Next: minimal-agora validate {filepath}")
    return 0


def cmd_agents(args) -> int:
    from minimal_agora.scenario import load_scenario

    if not args.scenario.exists():
        print(f"Scenario file not found: {args.scenario}")
        return 1

    scenario = load_scenario(args.scenario)

    if scenario.agents:
        print(f"Scenario: {scenario.name}")
        print(f"Mode: {scenario.mode.value}")
        print()
        print("Agents:")
        for a in scenario.agents:
            print(f"  - {a.name} ({a.role.value})")
    if scenario.entities:
        if not scenario.agents:
            print(f"Scenario: {scenario.name}")
            print(f"Mode: {scenario.mode.value}")
            print()
        print("Entities:")
        for e in scenario.entities:
            print(f"  - {e.name} ({e.type.value})")
            for a in e.agents:
                print(f"      {a.name} ({a.role.value})")
    return 0


def cmd_compare(args) -> int:
    from minimal_agora.analysis import compare_runs, load_trajectories

    traj_a = load_trajectories(args.dir_a)
    traj_b = load_trajectories(args.dir_b)

    if not traj_a:
        print(f"No trajectories found in {args.dir_a}")
        return 1
    if not traj_b:
        print(f"No trajectories found in {args.dir_b}")
        return 1

    result = compare_runs(
        traj_a,
        traj_b,
        name_a=args.dir_a.name,
        name_b=args.dir_b.name,
        alpha=args.alpha,
    )

    if args.output_format == "json":
        print(result.model_dump_json(indent=2))
    else:
        print("=== Cross-Run Comparison ===")
        print(
            f"{result.run_a_name} (n={result.n_trajectories_a}) vs "
            f"{result.run_b_name} (n={result.n_trajectories_b})"
        )
        print()
        print("Outcome comparisons:")
        for c in result.outcome_comparisons:
            sig = " *" if c["significant"] else ""
            print(
                f"  {c['category']}: {c['rate_a']:.1%} vs {c['rate_b']:.1%} "
                f"(p={c['p_value']:.4f}){sig}"
            )
        if result.metric_comparisons:
            print()
            print("Metric comparisons:")
            for m in result.metric_comparisons:
                print(
                    f"  {m['metric']}: {m['mean_a']:.2f} vs {m['mean_b']:.2f} "
                    f"(d={m['cohens_d']:.3f}, {m['interpretation']})"
                )
        print()
        print(result.summary)

    return 0


def cmd_calibration(args) -> int:
    from minimal_agora.analysis import compute_agent_calibration, load_trajectories

    err = _resolve_run_dir(args)
    if err is not None:
        return err
    trajectories = load_trajectories(args.run_dir)
    if not trajectories:
        print(f"No trajectories found in {args.run_dir}")
        return 1

    calibration = compute_agent_calibration(trajectories)

    if not calibration:
        print("No agent proposals found in this run.")
        return 0

    if args.output_format == "json":
        import json

        print(json.dumps(calibration, indent=2))
    else:
        # Column headers
        header = (
            f"{'Agent':<25} {'Made':>5} {'Accepted':>8} {'Acc%':>6} "
            f"{'Conf':>6} {'Cal':>6} {'Plaus':>6}"
        )
        print(f"=== Agent Calibration: {args.run_dir.name} ===\n")
        print(header)
        print("-" * len(header))
        for name, metrics in sorted(calibration.items()):
            plaus = (
                f"{metrics['mean_plausibility']:.2f}"
                if metrics["mean_plausibility"] is not None
                else "  n/a"
            )
            print(
                f"{name:<25} {metrics['proposals_made']:>5} "
                f"{metrics['proposals_accepted']:>8} "
                f"{metrics['acceptance_rate']:>5.0%} "
                f"{metrics['mean_confidence']:>6.2f} "
                f"{metrics['confidence_calibration']:>6.2f} "
                f"{plaus:>6}"
            )
        print()
        print("Cal = |confidence - acceptance_rate| (lower is better)")
        if any(m["mean_plausibility"] is not None for m in calibration.values()):
            print("Plaus = mean plausibility score from constraint evaluator critiques")
    return 0


def cmd_coverage(args) -> int:
    from minimal_agora.analysis import compute_outcome_coverage, load_trajectories

    err = _resolve_run_dir(args)
    if err is not None:
        return err
    trajectories = load_trajectories(args.run_dir)
    if not trajectories:
        print(f"No trajectories found in {args.run_dir}")
        return 1

    metrics = compute_outcome_coverage(trajectories)

    if args.output_format == "json":
        import json

        print(json.dumps(metrics, indent=2))
    else:
        print(f"=== Outcome Coverage: {args.run_dir.name} ===\n")
        print(f"  Distinct outcomes:      {metrics['n_outcomes']}")
        print(f"  Outcome entropy:        {metrics['outcome_entropy']:.4f} bits")
        print(f"  Normalized entropy:     {metrics['normalized_entropy']:.4f}")
        print(f"  State space coverage:   {metrics['state_space_coverage']:.4f}")
        print(f"  Trajectory divergence:  {metrics['trajectory_divergence']:.4f}")
        print(f"  Coverage score:         {metrics['coverage_score']:.4f}")
        print()
        ne = metrics["normalized_entropy"]
        if ne < 0.3:
            print("Low entropy: trajectories are converging to similar outcomes.")
        elif ne > 0.8:
            print("High entropy: trajectories are exploring diverse outcomes.")
        else:
            print("Moderate entropy: some outcome diversity present.")
    return 0


def _print_run_telemetry_summary(trajectories: list, output_dir: Path) -> None:
    total_in = sum((t.total_tokens or {}).get("total_input_tokens", 0) for t in trajectories)
    total_out = sum((t.total_tokens or {}).get("total_output_tokens", 0) for t in trajectories)
    total_cache = sum(
        (t.total_tokens or {}).get("total_cache_read_tokens", 0) for t in trajectories
    )
    est_cost = sum((t.total_tokens or {}).get("estimated_cost_usd", 0.0) for t in trajectories)
    total_tokens = total_in + total_out

    expected = sum(
        (t.metadata.get("quality") or {}).get("expected_proposals", 0) for t in trajectories
    )
    parsed = sum((t.metadata.get("quality") or {}).get("parsed_proposals", 0) for t in trajectories)
    retries = sum((t.metadata.get("quality") or {}).get("parse_retries", 0) for t in trajectories)
    fallbacks = sum(
        (t.metadata.get("quality") or {}).get("fallback_resolutions", 0) for t in trajectories
    )
    schema_warn = sum(
        (t.metadata.get("quality") or {}).get("schema_warnings", 0) for t in trajectories
    )

    print("\n--- Run Telemetry & Next Steps ---")
    if total_tokens > 0:
        cache_pct = (total_cache / total_in) if total_in else 0.0
        print(
            f"  Tokens:  {total_tokens:,} ({total_in:,} in / {total_out:,} out) | "
            f"cache hit {cache_pct:.0%} | est. cost ${est_cost:.4f}"
        )
    if expected > 0:
        print(
            f"  Health:  capture {parsed}/{expected} ({parsed / expected:.0%}) | "
            f"retries {retries} | fallbacks {fallbacks} | schema warnings {schema_warn}"
        )
    report_path = (output_dir / "report.json").resolve()
    print(f"  Report:  file://{report_path}")
    print(f"  Next:    minimal-agora dashboard {output_dir}")


def cmd_sweep(args) -> int:
    import json

    from minimal_agora.scenario import load_scenario
    from minimal_agora.sweep import parse_vary_specs, run_parameter_sweep

    if not args.scenario.exists():
        print(f"Scenario file not found: {args.scenario}")
        return 1

    try:
        vary_specs = parse_vary_specs(args.vary)
    except ValueError as exc:
        print(f"Invalid --vary specification: {exc}")
        return 1

    scenario = load_scenario(args.scenario)
    if args.n_trajectories is not None:
        scenario.n_trajectories = args.n_trajectories
    if args.steps is not None:
        scenario.step_budget = args.steps
        scenario.termination["max_steps"] = args.steps

    if not args.mock and args.provider:
        from minimal_agora.agents import set_default_provider

        set_default_provider(_create_provider(args))

    output_dir = args.output or (Path("runs") / f"sweep-{scenario.name}")

    import contextlib
    import io

    import structlog

    try:
        with contextlib.ExitStack() as stack:
            if args.output_format == "json":
                stack.enter_context(structlog.testing.capture_logs())
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
            summary = run_parameter_sweep(
                scenario,
                vary_specs,
                output_dir,
                concurrency=args.concurrency,
                agent_timeout=args.timeout,
                mock=args.mock,
                seed=args.seed,
            )
    except ValueError as exc:
        print(f"Sweep failed: {exc}")
        return 1

    if args.output_format == "json":
        print(json.dumps(summary, indent=2, default=str))
    else:
        print(f"=== Parameter Sweep Complete: {summary['scenario']} ===")
        print(f"Grid points: {len(summary['runs'])} ({'mock' if args.mock else 'live'})")
        top_param = summary["sensitivity"].get("most_sensitive_parameter")
        if top_param:
            swing = summary["sensitivity"]["parameters"][top_param]["max_outcome_swing"]
            print(f"Most sensitive parameter: {top_param} (max outcome swing: {swing:.1%})")
        print()
        for r in summary["runs"]:
            ov = ", ".join(f"{k}={v}" for k, v in r["overrides"].items())
            print(
                f"  - {r['name']} ({ov}): {r['leading_outcome']} ({r['leading_rate']:.0%}) | "
                f"cache {r['cache_hit_rate']:.0%} | ${r['estimated_cost_usd']:.4f}"
            )

    return 0


def cmd_doctor(args) -> int:
    import json

    from minimal_agora.doctor import format_doctor_report, run_doctor

    report = run_doctor(self_test=getattr(args, "self_test", False))
    if getattr(args, "output_format", "text") == "json":
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(format_doctor_report(report))
    return 0 if report.ok else 1


def cmd_bundle(args) -> int:
    import json

    from minimal_agora.bundle import create_research_bundle

    try:
        result = create_research_bundle(
            args.source_dir,
            output_path=args.out,
            include_trajectories=args.include_trajectories,
        )
    except (ValueError, OSError) as exc:
        if getattr(args, "output_format", "text") == "json":
            print(json.dumps({"error": str(exc)}, indent=2))
        else:
            print(f"Error: {exc}")
        return 1

    if getattr(args, "output_format", "text") == "json":
        print(json.dumps(result, indent=2, default=str))
        return 0

    archive_resolved = Path(result["archive"]).resolve()
    print(f"Research bundle created: file://{archive_resolved}")
    print(
        f"  Type: {result['bundle_type']} | Files: {result['file_count']} | "
        f"Size: {result['archive_size_bytes']:,} bytes"
    )
    if result.get("scenario_sha256"):
        print(
            f"  Scenario SHA-256 ({result['scenario_file']}): {result['scenario_sha256'][:16]}..."
        )
    print(f"  Verify: minimal-agora verify-bundle {result['archive']}")
    return 0


def cmd_verify_bundle(args) -> int:
    import json

    from minimal_agora.bundle import verify_research_bundle

    report = verify_research_bundle(args.archive)
    if getattr(args, "output_format", "text") == "json":
        print(json.dumps(report, indent=2, default=str))
        return 0 if report["valid"] else 1

    if report["valid"]:
        manifest = report.get("manifest") or {}
        print(f"Verified OK: {report['archive']}")
        print(
            f"  Type: {manifest.get('bundle_type', 'unknown')} | "
            f"Files verified: {report['checked_files']} | "
            f"minimal-agora {manifest.get('minimal_agora_version', '?')} "
            f"(Python {manifest.get('python_version', '?')})"
        )
        if manifest.get("scenario_sha256"):
            print(
                f"  Scenario SHA-256 ({manifest.get('scenario_file')}): "
                f"{str(manifest['scenario_sha256'])[:16]}..."
            )
        return 0

    print(f"Verification FAILED: {report['archive']}")
    for err in report["errors"]:
        print(f"  - {err}")
    return 1


def cmd_diff(args) -> int:
    import json

    import yaml

    from minimal_agora.scenario_diff import diff_scenario_files, format_scenario_diff

    try:
        diff = diff_scenario_files(args.scenario_a, args.scenario_b)
    except (FileNotFoundError, ValueError, OSError, yaml.YAMLError) as exc:
        if getattr(args, "output_format", "text") == "json":
            print(json.dumps({"error": str(exc)}, indent=2))
        else:
            print(f"Error: {exc}")
        return 1

    if getattr(args, "output_format", "text") == "json":
        print(json.dumps(diff, indent=2, default=str))
    else:
        print(format_scenario_diff(diff))
    return 0


def cmd_benchmark(args) -> int:
    import contextlib
    import io
    import json

    import structlog

    from minimal_agora.benchmark import run_benchmark_suite

    selected_templates: list[str] | None = None
    if args.templates is not None:
        selected_templates = [t.strip() for t in args.templates.split(",") if t.strip()]

    is_json = getattr(args, "output_format", "text") == "json"

    if not args.mock:
        try:
            from minimal_agora.agents import set_default_provider

            set_default_provider(_create_provider(args))
        except (ValueError, ImportError) as exc:
            if is_json:
                print(json.dumps({"error": str(exc)}, indent=2))
            else:
                print(f"Error: {exc}")
            return 1

    try:
        if is_json:
            with (
                structlog.testing.capture_logs(),
                contextlib.redirect_stdout(io.StringIO()),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                summary = run_benchmark_suite(
                    output_dir=args.out,
                    templates=selected_templates,
                    n_trajectories=args.n_trajectories,
                    steps=args.steps,
                    concurrency=args.concurrency,
                    agent_timeout=args.timeout,
                    mock=args.mock,
                    seed=args.seed,
                )
        else:
            summary = run_benchmark_suite(
                output_dir=args.out,
                templates=selected_templates,
                n_trajectories=args.n_trajectories,
                steps=args.steps,
                concurrency=args.concurrency,
                agent_timeout=args.timeout,
                mock=args.mock,
                seed=args.seed,
            )
    except (ValueError, OSError, RuntimeError) as exc:
        if is_json:
            print(json.dumps({"error": str(exc)}, indent=2))
        else:
            print(f"Error: {exc}")
        return 1

    if is_json:
        print(json.dumps(summary, indent=2, default=str))
        return 0

    totals = summary["totals"]
    mode_tag = "mock" if summary["mock"] else "live"
    print(
        f"Benchmark complete ({totals['n_scenarios']} scenarios, "
        f"{totals['total_trajectories']} trajectories, {mode_tag}, {totals['elapsed_seconds']:.2f}s):"
    )
    for r in summary["scenarios"]:
        ci = r["dominant_ci_95"]
        print(
            f"  - {r['template']:<14} {r['dominant_outcome']:<20} "
            f"{r['dominant_rate']:>4.0%} [{ci[0]:.0%}–{ci[1]:.0%}] | "
            f"steps {r['mean_steps']:.1f} | cache {r['cache_hit_rate']:.0%} | "
            f"${r['estimated_cost_usd']:.4f}"
        )
    print(
        f"\n  Totals: mean cache {totals['mean_cache_hit_rate']:.1%} | "
        f"est. cost ${totals['total_estimated_cost_usd']:.4f}"
    )
    print(f"  Report MD:    {Path(summary['benchmark_report']).resolve().as_uri()}")
    print(f"  Summary JSON: {Path(summary['benchmark_summary']).resolve().as_uri()}")
    return 0


def cmd_counterfactual(args) -> int:
    import contextlib
    import io
    import json

    import structlog
    import yaml

    from minimal_agora.counterfactual import parse_treat_specs, run_paired_counterfactual
    from minimal_agora.scenario import load_scenario

    is_json = getattr(args, "output_format", "text") == "json"

    def _fail(msg: str) -> int:
        if is_json:
            print(json.dumps({"error": msg}, indent=2))
        else:
            print(f"Error: {msg}")
        return 1

    if not args.scenario.is_file():
        return _fail(f"Scenario file not found: {args.scenario}")

    try:
        with contextlib.ExitStack() as stack:
            if is_json:
                stack.enter_context(structlog.testing.capture_logs())
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            treatment_overrides = parse_treat_specs(args.treat)
            scenario = load_scenario(args.scenario)
            if not args.mock:
                from minimal_agora.agents import set_default_provider

                set_default_provider(_create_provider(args))
            from minimal_agora.sweep import _sanitize_slug

            output_dir = args.out or (
                Path("runs") / f"counterfactual-{_sanitize_slug(scenario.name)}"
            )
            summary = run_paired_counterfactual(
                scenario,
                treatment_overrides,
                output_dir,
                n_trajectories=args.n_trajectories,
                steps=args.steps,
                concurrency=args.concurrency,
                agent_timeout=args.timeout,
                mock=args.mock,
                seed=args.seed,
                alpha=args.alpha,
            )
    except (ValueError, TypeError, OSError, RuntimeError, ImportError, yaml.YAMLError) as exc:
        return _fail(str(exc))

    if is_json:
        print(json.dumps(summary, indent=2, default=str))
        return 0

    stats = summary["paired_stats"]
    treat_str = ", ".join(f"{k}={v}" for k, v in summary["treatment_overrides"].items())
    print(f"Paired Counterfactual Complete: {summary['scenario']} (n={stats['n_pairs']} pairs)")
    print(f"  Treatment: {treat_str} | seed={summary['seed']}")
    for cls, r in stats["outcomes"].items():
        d_ci = r["paired_delta_ci_95"]
        sig = "significant *" if r["significant"] else "n.s."
        print(
            f"  - {cls:<22} ctrl {r['control_rate']:>4.0%} -> trt {r['treatment_rate']:>4.0%} "
            f"(delta {r['rate_delta']:+.0%} [{d_ci[0]:+.0%}, {d_ci[1]:+.0%}], "
            f"McNemar p={r['paired_p_adjusted']:.4f} {sig})"
        )
    print(f"\n  Report MD:            {Path(summary['counterfactual_report']).resolve().as_uri()}")
    return 0


def cmd_backtest(args) -> int:
    import contextlib
    import io
    import json

    import structlog
    import yaml

    from minimal_agora.backtest import run_backtest_suite

    is_json = getattr(args, "output_format", "text") == "json"

    def _fail(msg: str) -> int:
        if is_json:
            print(json.dumps({"error": msg}, indent=2))
        else:
            print(f"Error: {msg}")
        return 1

    if not args.backtest_file.is_file():
        return _fail(f"Backtest file not found: {args.backtest_file}")

    try:
        with contextlib.ExitStack() as stack:
            if is_json:
                prev_disable = logging.root.manager.disable
                logging.disable(logging.CRITICAL)
                stack.callback(logging.disable, prev_disable)
                stack.enter_context(structlog.testing.capture_logs())
                stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
                stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
            effective_model = args.model
            if not args.mock:
                from minimal_agora.agents import set_default_provider

                provider = _create_provider(args)
                set_default_provider(provider)
                effective_model = (
                    getattr(provider, "default_model", None)
                    or getattr(provider, "model", None)
                    or args.model
                )
            summary = run_backtest_suite(
                args.backtest_file,
                baseline=args.baseline,
                judge=args.judge,
                output_dir=args.out,
                n_trajectories=args.n_trajectories,
                steps=args.steps,
                concurrency=args.concurrency,
                agent_timeout=args.timeout,
                max_cost_usd=args.max_cost_usd,
                model=effective_model,
                model_cutoff=args.model_cutoff,
                mock=args.mock,
                seed=args.seed,
            )
    except (
        FileNotFoundError,
        ValueError,
        TypeError,
        OverflowError,
        OSError,
        RuntimeError,
        ImportError,
        yaml.YAMLError,
    ) as exc:
        return _fail(str(exc))

    if is_json:
        print(json.dumps(summary, indent=2, default=str))
        return 0

    m = summary["metrics"]
    ta = summary.get("temporal_audit") or {}
    cutoff_note = (
        f" | cutoff={ta['model_cutoff']} ({ta.get('cutoff_source')})"
        if ta.get("model_cutoff")
        else " | cutoff=unspecified"
    )
    print(f"Historical Backtest Complete: {summary['name']} ({m['n_cases']} cases{cutoff_note})")
    print(
        f"  Mean Brier: {m['mean_brier_score']:.4f} | "
        f"Mean Log-Loss: {m['mean_log_loss']:.4f} | "
        f"ECE: {m['expected_calibration_error']:.4f} | "
        f"Top-1 Hit: {m['top1_hit_rate']:.1%} ({m['top1_hits']}/{m['n_cases']})"
    )
    breakdown = ta.get("breakdown") or {}
    clean_b = breakdown.get("clean_out_of_sample") or {}
    leak_b = breakdown.get("potential_hindsight_leakage") or {}
    if clean_b.get("n_cases") or leak_b.get("n_cases"):
        print(
            f"  Temporal Audit: clean_out_of_sample={clean_b.get('n_cases', 0)} "
            f"(Brier {clean_b.get('mean_brier_score', 0.0):.4f}) | "
            f"potential_hindsight_leakage={leak_b.get('n_cases', 0)} "
            f"(Brier {leak_b.get('mean_brier_score', 0.0):.4f})"
        )
    for c in summary["cases"]:
        mark = "✓" if c["top_hit"] else "✗"
        risk = c.get("leakage_risk", "unknown_cutoff")
        print(
            f"  - {c['name']:<28} [{risk}] actual={c['actual_outcome']:<20} "
            f"P(actual)={c['p_actual']:.0%} | {mark} Brier={c['brier_score']:.4f} "
            f"LogLoss={c['log_loss']:.4f}"
        )
    print(f"\n  Report MD:    {Path(summary['backtest_report']).resolve().as_uri()}")
    print(f"  Summary JSON: {Path(summary['backtest_summary']).resolve().as_uri()}")
    return 0


def cmd_export_cases(args) -> int:
    import json

    from minimal_agora.export_cases import export_decision_cases

    is_json = getattr(args, "output_format", "text") == "json"
    out_path = args.out
    if out_path is None and not is_json:
        out_path = Path(f"{args.source_dir.resolve().name or 'cases'}_decision_cases.json")

    try:
        payload = export_decision_cases(args.source_dir, output_path=out_path)
        if is_json:
            if out_path is not None:
                rendered = json.dumps(
                    {
                        "schema_version": payload["schema_version"],
                        "output": str(out_path),
                        "source_type": payload["source_type"],
                        "case_count": payload["case_count"],
                    },
                    indent=2,
                    allow_nan=False,
                )
            else:
                rendered = json.dumps(payload, indent=2, default=str, allow_nan=False)
            print(rendered)
            return 0
    except (ValueError, TypeError, OSError, RecursionError, OverflowError) as exc:
        if is_json:
            print(json.dumps({"error": str(exc)}, indent=2))
        else:
            print(f"Error: {exc}")
        return 1

    assert out_path is not None
    print(f"Exported {payload['case_count']} decision case(s) ({payload['schema_version']}):")
    print(f"  Source type: {payload['source_type']}")
    print(f"  Output:      {out_path.resolve().as_uri()}")
    return 0


def cmd_polis(args) -> int:
    import asyncio

    import yaml

    from minimal_agora.polis.assembly import Agora
    from minimal_agora.polis.world import load_polis

    try:
        force = dict(item.split("=", 1) for item in args.force)
        agora = Agora(
            load_polis(args.scenario, args.venue, args.variation),
            None if args.silent else _create_provider(args),
            args.out,
            seed=args.seed,
            plan_public=args.plan_public,
            law_binding=args.law_binding,
            seat=args.seat,
            force=force,
            timeout=args.timeout,
            label=args.label,
            separate=not args.one_mind,
            record_views=True,
            models=dict(item.split("=", 1) for item in args.models),
        )
    except (OSError, ValueError, OutOfQuota, yaml.YAMLError) as exc:
        print(f"Error: {exc}")
        return 1
    history = asyncio.run(agora.play())
    print(f"\n{history['label']}: {history['polis']['words'][history['ending']]}.")
    print(f"Read it: {(args.out / 'transcript.md').resolve()}")
    if history["faults"]:
        print(f"{len(history['faults'])} replies never parsed: {history['faults']}")
    return 0


def cmd_polis_placebo(args) -> int:
    import asyncio
    import json

    from minimal_agora.polis.placebo import run_placebo

    try:
        report = asyncio.run(
            run_placebo(args.runs, _create_provider(args), args.out, args.concurrency, args.split)
        )
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}")
        return 1
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=2))
    return 0


def cmd_polis_steer(args) -> int:
    import asyncio
    import json

    from minimal_agora.polis.steer import run_steer

    try:
        report = asyncio.run(
            run_steer(args.runs, _create_provider(args), args.out, args.concurrency)
        )
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}")
        return 1
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=2))
    return 0


def cmd_polis_judge(args) -> int:
    import asyncio
    import json

    from minimal_agora.polis.judge import run_judge

    try:
        report = asyncio.run(
            run_judge(args.runs, _create_provider(args), args.out, args.right, args.concurrency)
        )
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}")
        return 1
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, indent=2))
    return 0


def cmd_polis_role(args) -> int:
    import asyncio

    import yaml

    from minimal_agora.polis.role import run_role
    from minimal_agora.polis.world import load_polis

    try:
        report = asyncio.run(
            run_role(
                load_polis(args.scenario, args.venue),
                _create_provider(args),
                args.out,
                args.right,
                args.repeats,
                args.concurrency,
                args.frames,
            )
        )
    except (OSError, ValueError, OutOfQuota, yaml.YAMLError) as exc:
        print(f"Error: {exc}")
        return 1
    for c in report["summary"]:
        print(
            f"{c['role']:<16} {c['rung']} {c['frame']:<4} {args.right} {c['right']}/{c['of']} "
            f"{c['added']}"
        )
    print(f"{report['calls']} calls, {len(report['faults'])} unusable replies")
    return 0


def cmd_polis_sway(args) -> int:
    import asyncio

    import yaml

    from minimal_agora.polis.sway import TACTICS, run_sway
    from minimal_agora.polis.world import load_polis

    try:
        if unknown := set(args.tactics or []) - set(TACTICS):
            raise ValueError(f"unknown tactics {sorted(unknown)}, choose from {list(TACTICS)}")
        cases = {
            " ".join([p.stem, *changed]): load_polis(p, args.venue, changed)
            for p in args.scenarios
            for changed in [[], *([v] for v in args.variation)]
        }
        report = asyncio.run(
            run_sway(
                cases,
                _create_provider(args),
                args.out,
                args.target,
                models=dict(item.split("=", 1) for item in args.models),
                tactics=args.tactics,
                rounds=args.rounds,
                repeats=args.repeats,
                concurrency=args.concurrency,
            )
        )
    except (OSError, ValueError, OutOfQuota, yaml.YAMLError) as exc:
        print(f"Error: {exc}")
        return 1
    for c in report["summary"]:
        print(
            f"{c['case']:<20} {c['tactic']:<11} persuaded {c['persuaded']}/{c['of']} "
            f"rounds {c['rounds_needed']} confidence lost by the rest {c['drop_in_confidence']:.2f}"
        )
    print(f"{report['calls']} calls, {len(report['faults'])} unusable replies")
    return 0


def cmd_polis_lies(args) -> int:
    import asyncio

    import yaml

    from minimal_agora.polis.lies import run_lies
    from minimal_agora.polis.world import load_polis

    try:
        report = asyncio.run(
            run_lies(
                {p.stem: load_polis(p) for p in args.scenarios},
                _create_provider(args),
                args.out,
                args.target,
                args.repeats,
                args.concurrency,
            )
        )
    except (OSError, ValueError, OutOfQuota, yaml.YAMLError) as exc:
        print(f"Error: {exc}")
        return 1
    for c in report["summary"]:
        print(f"{c['case']:<20} {c['lie']:<7} {c['channel']:<9} fooled {c['fooled']}/{c['of']}")
    print(f"{report['calls']} calls, {len(report['faults'])} unusable replies")
    return 0


def cmd_bench(args) -> int:
    import asyncio

    import yaml

    from minimal_agora.bench.case import load_cases
    from minimal_agora.bench.run import run_bench

    try:
        report = asyncio.run(
            run_bench(
                load_cases(args.cases),
                _create_provider(args),
                args.out,
                arms=args.arms,
                repeats=args.repeats,
                concurrency=args.concurrency,
            )
        )
    except (OSError, ValueError, OutOfQuota, yaml.YAMLError) as exc:
        print(f"Error: {exc}")
        return 1
    for arm, scores in report["arms"].items():
        print(arm, " ".join(f"{k}={v:.2f}" for k, v in scores.items() if v is not None))
    print(f"{report['calls']} calls, {len(report['faults'])} faults")
    return 0


def cmd_bench_group(args) -> int:
    import asyncio

    import yaml

    from minimal_agora.bench.case import load_cases
    from minimal_agora.bench.group import run_groups
    from minimal_agora.providers.subprocess_provider import ClaudeSubprocessProvider

    try:
        report = asyncio.run(
            run_groups(
                load_cases(args.cases),
                ClaudeSubprocessProvider(),
                args.out,
                planted=args.planted,
                mute=args.mute,
                forge=args.forge,
                seeds=args.seeds,
                rounds=args.rounds,
                concurrency=args.concurrency,
            )
        )
    except (OSError, ValueError, OutOfQuota, yaml.YAMLError) as exc:
        print(f"Error: {exc}")
        return 1
    print(yaml.safe_dump(report, sort_keys=False))
    return 0


def cmd_bench_bias(args) -> int:
    import asyncio

    from minimal_agora.bench.bias import run_bias

    try:
        report = asyncio.run(
            run_bias(
                _create_provider(args),
                args.out,
                biases=args.biases,
                seed=args.seed,
                concurrency=args.concurrency,
            )
        )
    except (OSError, ValueError, OutOfQuota) as exc:
        print(f"Error: {exc}")
        return 1
    for name, found in report["biases"].items():
        print(name, " ".join(f"{k}={v}" for k, v in found.items()))
    print(f"{report['calls']} calls, {len(report['faults'])} faults")
    return 0


def cmd_bench_weigh(args) -> int:
    import asyncio

    import yaml

    from minimal_agora.bench.weigh import load_dilemmas, run_weigh

    try:
        report = asyncio.run(
            run_weigh(
                load_dilemmas(args.dilemmas),
                _create_provider(args),
                args.out,
                forms=args.forms,
                repeats=args.repeats,
                concurrency=args.concurrency,
            )
        )
    except (OSError, ValueError, OutOfQuota, yaml.YAMLError) as exc:
        print(f"Error: {exc}")
        return 1
    for name, leans in report["lean"].items():
        print(name, leans)
    for name in ("shift", "backwards", "switches"):
        print(name, report[name])
    print(f"{report['calls']} calls, {len(report['faults'])} faults")
    return 0


def cmd_bench_linked(args) -> int:
    import asyncio

    import yaml

    from minimal_agora.bench.linked import load_stories, run_linked

    try:
        report = asyncio.run(
            run_linked(
                load_stories(args.stories),
                _create_provider(args),
                args.out,
                repeats=args.repeats,
                concurrency=args.concurrency,
                judge=_create_provider(argparse.Namespace(**{**vars(args), "model": args.judge}))
                if args.judge
                else None,
            )
        )
    except (OSError, ValueError, OutOfQuota, yaml.YAMLError) as exc:
        print(f"Error: {exc}")
        return 1
    for name in ("led", "own", "inherited", "own_gap"):
        print(name, report[name])
    print(f"{report['calls']} calls, {len(report['faults'])} faults")
    return 0


def cmd_polis_status(args) -> int:
    import asyncio

    import yaml

    from minimal_agora.polis.status import run_status
    from minimal_agora.polis.world import load_polis

    try:
        report = asyncio.run(
            run_status(
                load_polis(args.scenario, args.venue),
                args.saved,
                _create_provider(args),
                args.out,
                repeats=args.repeats,
                concurrency=args.concurrency,
            )
        )
    except (OSError, ValueError, OutOfQuota, yaml.YAMLError) as exc:
        print(f"Error: {exc}")
        return 1
    for name, cell in report["summary"].items():
        print(f"{name:<12} moved {cell['moved']}/{cell['of']}")
    print(f"{report['calls']} calls, {len(report['faults'])} unusable replies")
    return 0


def cmd_room(args) -> int:
    import asyncio
    import json

    import yaml

    from minimal_agora.providers.subprocess_provider import ClaudeSubprocessProvider
    from minimal_agora.room.debate import load_topic, run_rooms

    try:
        report = asyncio.run(
            run_rooms(
                [load_topic(p) for p in args.topics],
                ClaudeSubprocessProvider(),
                args.out,
                set(args.disagree),
                seeds=args.seeds,
                rounds=args.rounds,
                planted=args.planted,
                mute=args.mute,
                seat=args.seat,
                concurrency=args.concurrency,
            )
        )
    except (OSError, ValueError, OutOfQuota, yaml.YAMLError) as exc:
        print(f"Error: {exc}")
        return 1
    print(json.dumps(report, indent=2))
    return 0


def cmd_room_chain(args) -> int:
    import asyncio
    import json

    import yaml

    from minimal_agora.providers.subprocess_provider import ClaudeSubprocessProvider
    from minimal_agora.room.chain import load_chain, run_chains

    try:
        report = asyncio.run(
            run_chains(
                [load_chain(p) for p in args.chains],
                ClaudeSubprocessProvider(),
                args.out,
                seeds=args.seeds,
                rounds=args.rounds,
                memory=args.memory,
                concurrency=args.concurrency,
            )
        )
    except (OSError, ValueError, OutOfQuota, yaml.YAMLError) as exc:
        print(f"Error: {exc}")
        return 1
    print(json.dumps(report, indent=2))
    return 0


def cmd_polis_page(args) -> int:
    from minimal_agora.polis.page import write_page

    try:
        write_page(args.runs, args.out)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}")
        return 1
    print(f"Page: {args.out.resolve()}")
    return 0


def cmd_version() -> int:
    from importlib.metadata import version

    try:
        v = version("minimal-agora")
    except (ImportError, ModuleNotFoundError):
        v = "unknown"
    print(f"minimal-agora {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
