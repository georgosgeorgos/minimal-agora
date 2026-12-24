"""Unit and CLI tests for Pass 25: Temporal Leakage Guards & Vintage-LLM Support."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from minimal_agora.backtest import (
    LEAKAGE_CATEGORIES,
    classify_leakage_risk,
    compute_expected_calibration_error,
    load_backtest_config,
    parse_iso_date,
    resolve_model_cutoff,
    run_backtest_suite,
)
from minimal_agora.export_cases import export_decision_cases

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKTEST_EXAMPLE = REPO_ROOT / "scenarios" / "examples" / "historical_backtest.yaml"


def _cli_executable() -> list[str]:
    venv_bin = Path(sys.executable).with_name("minimal-agora")
    if venv_bin.is_file():
        return [str(venv_bin)]
    return [sys.executable, "-m", "minimal_agora.cli"]


def _run_cli(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [*_cli_executable(), *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


def test_parse_iso_date_valid() -> None:
    assert parse_iso_date("2024-01-01") == date(2024, 1, 1)
    assert parse_iso_date("1995-08-09") == date(1995, 8, 9)
    assert parse_iso_date("2024-02-29") == date(2024, 2, 29)


@pytest.mark.parametrize(
    "bad_value",
    [
        "2024-1-1",
        "2024-02-30",
        "",
        "not-a-date",
        "2024/01/01",
        None,
        12345,
        date(2024, 1, 1),
    ],
)
def test_parse_iso_date_rejects_invalid(bad_value: Any) -> None:
    with pytest.raises((TypeError, ValueError)):
        parse_iso_date(bad_value)


def test_resolve_model_cutoff_override_and_registry() -> None:
    # Explicit cutoff overrides any registry model
    assert resolve_model_cutoff(model="gpt-4o", explicit_cutoff="1990-01-01") == (
        "1990-01-01",
        "explicit_override",
    )
    assert resolve_model_cutoff(model=None, explicit_cutoff=" 2005-06-15 ") == (
        "2005-06-15",
        "explicit_override",
    )

    # Exact registry matches
    assert resolve_model_cutoff(model="vintage-2007") == ("2007-12-31", "registry")
    assert resolve_model_cutoff(model="timecapsule-1950") == ("1950-12-31", "registry")
    assert resolve_model_cutoff(model="gpt-4o") == ("2023-10-31", "registry")
    assert resolve_model_cutoff(model="claude-sonnet-4-6") == ("2025-08-31", "registry")
    assert resolve_model_cutoff(model=" Vintage-2007 ") == ("2007-12-31", "registry")

    # Provider-prefixed / version-suffixed registry matches
    assert resolve_model_cutoff(model="openrouter/deepseek/deepseek-v4.1-flash") == (
        "2025-07-31",
        "registry",
    )
    assert resolve_model_cutoff(model="anthropic/claude-3-5-sonnet-20241022") == (
        "2024-04-30",
        "registry",
    )
    assert resolve_model_cutoff(model="meta-llama/llama-3-8b-instruct") == (
        "2023-03-31",
        "registry",
    )
    assert resolve_model_cutoff(model="meta-llama/llama-3-70b-instruct") == (
        "2023-12-31",
        "registry",
    )

    # Unknown, unspecified, or ambiguous near-miss model names
    assert resolve_model_cutoff(model="unknown-custom-llm-v9") == (None, "unspecified")
    assert resolve_model_cutoff(model="gpt-4oops") == (None, "unspecified")
    assert resolve_model_cutoff(model="claude-sonnet-40") == (None, "unspecified")
    assert resolve_model_cutoff(model="gpt-4o/unlisted") == (None, "unspecified")
    assert resolve_model_cutoff(model=None) == (None, "unspecified")
    assert resolve_model_cutoff(model="   ") == (None, "unspecified")


@pytest.mark.parametrize(
    "bad_cutoff",
    ["not-a-date", "2024-1-1", "2024-02-30", ""],
)
def test_resolve_model_cutoff_invalid_override_raises(bad_cutoff: str) -> None:
    with pytest.raises(ValueError):
        resolve_model_cutoff(model="gpt-4o", explicit_cutoff=bad_cutoff)


def test_classify_leakage_risk() -> None:
    assert classify_leakage_risk("2008-09-15", "1990-01-01") == "clean_out_of_sample"
    assert classify_leakage_risk("1990-01-01", "1990-01-01") == "potential_hindsight_leakage"
    assert classify_leakage_risk("1962-10-28", "1990-01-01") == "potential_hindsight_leakage"
    assert classify_leakage_risk(None, "1990-01-01") == "unknown_cutoff"
    assert classify_leakage_risk("1990-01-01", None) == "unknown_cutoff"
    assert classify_leakage_risk(None, None) == "unknown_cutoff"


def test_run_backtest_suite_explicit_cutoff(tmp_path: Path) -> None:
    bt_dir = tmp_path / "bt_explicit"
    summary = run_backtest_suite(
        BACKTEST_EXAMPLE,
        bt_dir,
        model_cutoff="1990-01-01",
        mock=True,
        seed=42,
    )

    by_name = {c["name"]: c for c in summary["cases"]}
    assert by_name["cuban-missile-deescalation"]["event_date"] == "1962-10-28"
    assert by_name["cuban-missile-deescalation"]["leakage_risk"] == "potential_hindsight_leakage"
    assert by_name["open-web-standard-diffusion"]["event_date"] == "1995-08-09"
    assert by_name["open-web-standard-diffusion"]["leakage_risk"] == "clean_out_of_sample"
    assert by_name["2008-liquidity-contagion"]["event_date"] == "2008-09-15"
    assert by_name["2008-liquidity-contagion"]["leakage_risk"] == "clean_out_of_sample"

    report_md = (bt_dir / "backtest_report.md").read_text(encoding="utf-8")
    assert "Clean Out-of-Sample vs. Post-Cutoff Breakdown" in report_md
    assert "`clean_out_of_sample`" in report_md
    assert "`potential_hindsight_leakage`" in report_md

    persisted = json.loads((bt_dir / "backtest_summary.json").read_text(encoding="utf-8"))
    ta = persisted["temporal_audit"]
    assert ta["model_cutoff"] == "1990-01-01"
    assert ta["cutoff_source"] == "explicit_override"

    breakdown = ta["breakdown"]
    assert set(breakdown.keys()) == set(LEAKAGE_CATEGORIES)
    assert breakdown["clean_out_of_sample"]["n_cases"] == 2
    assert breakdown["potential_hindsight_leakage"]["n_cases"] == 1
    assert breakdown["unknown_cutoff"]["n_cases"] == 0

    clean_cases = [c for c in persisted["cases"] if c["leakage_risk"] == "clean_out_of_sample"]
    clean_bucket = breakdown["clean_out_of_sample"]
    assert clean_bucket["top1_hits"] == sum(1 for c in clean_cases if c["top_hit"])
    assert clean_bucket["mean_brier_score"] == round(
        sum(c["brier_score"] for c in clean_cases) / len(clean_cases), 4
    )
    assert clean_bucket["mean_log_loss"] == round(
        sum(c["log_loss"] for c in clean_cases) / len(clean_cases), 4
    )
    assert clean_bucket["expected_calibration_error"] == compute_expected_calibration_error(
        clean_cases
    )

    leak_cases = [
        c for c in persisted["cases"] if c["leakage_risk"] == "potential_hindsight_leakage"
    ]
    leak_bucket = breakdown["potential_hindsight_leakage"]
    assert leak_bucket["top1_hits"] == sum(1 for c in leak_cases if c["top_hit"])
    assert leak_bucket["mean_brier_score"] == round(leak_cases[0]["brier_score"], 4)
    assert leak_bucket["mean_log_loss"] == round(leak_cases[0]["log_loss"], 4)


def test_run_backtest_suite_registry_model(tmp_path: Path) -> None:
    bt_dir = tmp_path / "bt_vintage"
    summary = run_backtest_suite(
        BACKTEST_EXAMPLE,
        bt_dir,
        model="vintage-2007",
        mock=True,
        seed=42,
    )

    ta = summary["temporal_audit"]
    assert ta["model"] == "vintage-2007"
    assert ta["model_cutoff"] == "2007-12-31"
    assert ta["cutoff_source"] == "registry"
    assert ta["breakdown"]["clean_out_of_sample"]["n_cases"] == 1
    assert ta["breakdown"]["potential_hindsight_leakage"]["n_cases"] == 2
    assert ta["breakdown"]["unknown_cutoff"]["n_cases"] == 0

    by_name = {c["name"]: c for c in summary["cases"]}
    assert by_name["2008-liquidity-contagion"]["leakage_risk"] == "clean_out_of_sample"
    assert by_name["open-web-standard-diffusion"]["leakage_risk"] == "potential_hindsight_leakage"
    assert by_name["cuban-missile-deescalation"]["leakage_risk"] == "potential_hindsight_leakage"


def test_run_backtest_suite_unspecified_cutoff(tmp_path: Path) -> None:
    bt_dir = tmp_path / "bt_unspecified"
    summary = run_backtest_suite(
        BACKTEST_EXAMPLE,
        bt_dir,
        mock=True,
        seed=42,
    )

    ta = summary["temporal_audit"]
    assert ta["model"] is None
    assert ta["model_cutoff"] is None
    assert ta["cutoff_source"] == "unspecified"
    assert ta["breakdown"]["clean_out_of_sample"]["n_cases"] == 0
    assert ta["breakdown"]["potential_hindsight_leakage"]["n_cases"] == 0
    assert ta["breakdown"]["unknown_cutoff"]["n_cases"] == 3
    assert all(c["leakage_risk"] == "unknown_cutoff" for c in summary["cases"])


def test_export_decision_cases_preserves_temporal_audit(tmp_path: Path) -> None:
    bt_dir = tmp_path / "bt_export"
    summary = run_backtest_suite(
        BACKTEST_EXAMPLE,
        bt_dir,
        model_cutoff="1990-01-01",
        mock=True,
        seed=42,
    )
    out_json = tmp_path / "exported_cases.json"
    payload = export_decision_cases(bt_dir, out_json)

    assert payload["source_type"] == "backtest"
    assert payload["temporal_audit"] == summary["temporal_audit"]
    assert payload["case_count"] == 3

    expected_by_name = {c["name"]: c for c in summary["cases"]}
    for exported_case in payload["cases"]:
        expected = expected_by_name[exported_case["case_id"]]
        assert exported_case["leakage_risk"] == expected["leakage_risk"]
        gt = exported_case["ground_truth"]
        assert gt is not None
        assert gt["event_date"] == expected["event_date"]
        assert gt["model_cutoff"] == "1990-01-01"
        assert gt["leakage_risk"] == expected["leakage_risk"]

    disk_payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert disk_payload == payload


def test_load_backtest_config_rejects_malformed_yaml_timestamp(tmp_path: Path) -> None:
    bad_yaml = tmp_path / "bad_timestamp.yaml"
    bad_yaml.write_text(
        """
name: "bad-ts-suite"
cases:
  - name: "bad-case"
    event_date: !!timestamp invalid
    template: "geopolitics"
    actual_outcome: "diplomatic_treaty"
""".lstrip(),
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        load_backtest_config(bad_yaml)


def test_export_decision_cases_rejects_tampered_leakage_risk(tmp_path: Path) -> None:
    bt_dir = tmp_path / "bt_tampered"
    run_backtest_suite(
        BACKTEST_EXAMPLE,
        bt_dir,
        model_cutoff="1990-01-01",
        mock=True,
        seed=42,
    )
    summary_path = bt_dir / "backtest_summary.json"
    summary_data = json.loads(summary_path.read_text(encoding="utf-8"))
    summary_data["cases"][0]["leakage_risk"] = "clean_out_of_sample"
    summary_path.write_text(json.dumps(summary_data, indent=2), encoding="utf-8")

    with pytest.raises(ValueError, match="leakage_risk"):
        export_decision_cases(bt_dir, tmp_path / "tampered_cases.json")


def test_cli_backtest_json_valid_cutoff(tmp_path: Path) -> None:
    out_dir = tmp_path / "cli_bt_valid"
    proc = _run_cli(
        "backtest",
        str(BACKTEST_EXAMPLE),
        "--mock",
        "--model-cutoff",
        "1990-01-01",
        "--out",
        str(out_dir),
        "--format",
        "json",
    )

    assert proc.returncode == 0
    assert proc.stderr == ""
    parsed = json.loads(proc.stdout + proc.stderr)
    ta = parsed["temporal_audit"]
    assert ta["model_cutoff"] == "1990-01-01"
    assert ta["cutoff_source"] == "explicit_override"
    assert ta["breakdown"]["clean_out_of_sample"]["n_cases"] == 2
    assert ta["breakdown"]["potential_hindsight_leakage"]["n_cases"] == 1
    assert ta["breakdown"]["unknown_cutoff"]["n_cases"] == 0


def test_cli_backtest_json_invalid_cutoff(tmp_path: Path) -> None:
    out_dir = tmp_path / "cli_bt_invalid"
    proc = _run_cli(
        "backtest",
        str(BACKTEST_EXAMPLE),
        "--mock",
        "--model-cutoff",
        "not-a-date",
        "--out",
        str(out_dir),
        "--format",
        "json",
    )

    assert proc.returncode == 1
    assert proc.stderr == ""
    parsed = json.loads(proc.stdout + proc.stderr)
    assert "error" in parsed
    assert "not-a-date" in parsed["error"]


def test_cli_backtest_json_missing_cutoff_value(tmp_path: Path) -> None:
    out_dir = tmp_path / "cli_bt_missing_val"
    proc = _run_cli(
        "backtest",
        str(BACKTEST_EXAMPLE),
        "--mock",
        "--out",
        str(out_dir),
        "--format",
        "json",
        "--model-cutoff",
    )

    assert proc.returncode == 1
    assert proc.stderr == ""
    parsed = json.loads(proc.stdout + proc.stderr)
    assert "error" in parsed
    assert "--model-cutoff" in parsed["error"]
