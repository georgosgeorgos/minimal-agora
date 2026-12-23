from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import yaml

from minimal_agora.models import Scenario, SimMode
from minimal_agora.scenario_diff import diff_scenarios, format_scenario_diff
from minimal_agora.templates import build_scenario_template


def test_diff_identical_scenarios_reports_no_changes() -> None:
    cfg_a = build_scenario_template("geo", template="geopolitics")
    cfg_b = build_scenario_template("geo", template="geopolitics")
    scen_a = Scenario.model_validate(cfg_a)
    scen_b = Scenario.model_validate(cfg_b)

    diff = diff_scenarios(scen_a, scen_b)

    assert diff["has_changes"] is False
    assert diff["change_count"] == 0
    assert diff["summary"] == {
        "config": 0,
        "initial_state": 0,
        "agents": 0,
        "wildcards": 0,
        "termination": 0,
    }
    assert diff["config"] == []
    assert diff["initial_state"] == {"added": {}, "removed": {}, "changed": {}}
    assert diff["agents"] == {"added": [], "removed": [], "changed": {}}
    assert diff["wildcards"] == {
        "added": [],
        "removed": [],
        "changed": {},
        "order_changed": False,
    }
    assert diff["termination"] == []

    formatted = format_scenario_diff(diff)
    assert "No structural differences found." in formatted


def test_diff_scenarios_all_five_sections_and_bool_int_distinction() -> None:
    cfg_a = build_scenario_template("geo", template="geopolitics")
    cfg_b = copy.deepcopy(cfg_a)

    # 1. config changes
    cfg_b["prompt_caching"] = False
    cfg_b["step_budget"] = 30
    cfg_b["temperature_start"] = 0.5

    # 2. initial_state changes (including bool False -> int 0)
    diplomacy_b = cfg_b["initial_state"]["diplomacy"]
    diplomacy_b["new_metric"] = 1
    del diplomacy_b["trade_interdependence"]
    diplomacy_b["treaty_signed"] = 0
    diplomacy_b["escalation_risk"] = 0.6

    # 3. agents changes
    agents_b = [a for a in cfg_b["agents"] if a["name"] != "economic_sanctions"]
    for agent in agents_b:
        if agent["name"] == "diplomatic_corps":
            agent["perspective"] = "Updated perspective focused on rapid bilateral arbitration."
    agents_b.append(
        {
            "role": "actor",
            "name": "mediators",
            "perspective": "You facilitate neutral back-channel talks between all factions.",
        }
    )
    cfg_b["agents"] = agents_b

    # 4. wildcards changes
    wildcards_b = [w for w in cfg_b["wildcards"] if w["name"] != "energy_embargo"]
    for wc in wildcards_b:
        if wc["name"] == "border_incident":
            wc["probability"] = 2.0
    wildcards_b.append(
        {
            "name": "cyber_attack",
            "probability": 0.5,
            "description": "Coordinated cyber intrusion disrupts diplomatic communications.",
            "state_impact": {"diplomacy": {"escalation_risk": 0.85}},
        }
    )
    cfg_b["wildcards"] = wildcards_b

    # 5. termination & outcome changes
    cfg_b["termination"]["max_steps"] = 30
    cfg_b["outcome"]["question"] = "Will multilateral mediation prevent escalation?"

    scen_a = Scenario.model_validate(cfg_a)
    scen_b = Scenario.model_validate(cfg_b)
    diff = diff_scenarios(scen_a, scen_b)

    assert diff["has_changes"] is True

    # Config section
    config_by_field = {item["field"]: item for item in diff["config"]}
    assert set(config_by_field) == {"prompt_caching", "step_budget", "temperature_start"}
    assert config_by_field["prompt_caching"] == {
        "field": "prompt_caching",
        "old": True,
        "new": False,
    }
    assert config_by_field["step_budget"] == {"field": "step_budget", "old": 25, "new": 30}
    assert config_by_field["temperature_start"] == {
        "field": "temperature_start",
        "old": 1.0,
        "new": 0.5,
    }

    # Initial state section (including bool vs int check)
    st = diff["initial_state"]
    assert st["added"] == {"diplomacy.new_metric": 1}
    assert st["removed"] == {"diplomacy.trade_interdependence": 0.55}
    assert set(st["changed"]) == {"diplomacy.treaty_signed", "diplomacy.escalation_risk"}
    treaty_change = st["changed"]["diplomacy.treaty_signed"]
    assert treaty_change["old"] is False
    assert treaty_change["new"] == 0
    assert type(treaty_change["new"]) is int
    assert st["changed"]["diplomacy.escalation_risk"] == {"old": 0.35, "new": 0.6}

    # Agents section
    ag = diff["agents"]
    assert ag["added"] == ["mediators"]
    assert ag["removed"] == ["economic_sanctions"]
    assert list(ag["changed"]) == ["diplomatic_corps"]
    assert "perspective" in ag["changed"]["diplomatic_corps"]

    # Wildcards section
    wc_diff = diff["wildcards"]
    assert wc_diff["added"] == ["cyber_attack"]
    assert wc_diff["removed"] == ["energy_embargo"]
    assert list(wc_diff["changed"]) == ["border_incident"]
    assert wc_diff["changed"]["border_incident"]["probability"] == {"old": 1.2, "new": 2.0}

    # Termination & outcome section
    term_by_field = {item["field"]: item for item in diff["termination"]}
    assert set(term_by_field) == {"termination.max_steps", "outcome.question"}
    assert term_by_field["termination.max_steps"] == {
        "field": "termination.max_steps",
        "old": 25,
        "new": 30,
    }
    assert term_by_field["outcome.question"]["new"] == (
        "Will multilateral mediation prevent escalation?"
    )

    # Summary counts and total
    assert diff["summary"] == {
        "config": 3,
        "initial_state": 4,
        "agents": 3,
        "wildcards": 3,
        "termination": 2,
    }
    assert sum(diff["summary"].values()) == diff["change_count"] == 15

    # Formatted report includes all 5 section headers
    formatted = format_scenario_diff(diff)
    for header in (
        "Config:",
        "Initial State:",
        "Agents:",
        "Wildcards:",
        "Termination & Outcome:",
    ):
        assert header in formatted


def test_diff_population_entity_agents() -> None:
    cfg_a = build_scenario_template("pop", mode=SimMode.POPULATION)
    cfg_b = copy.deepcopy(cfg_a)
    cfg_b["entities"][0]["agents"][0]["perspective"] = (
        "You represent population A prioritizing peaceful integration."
    )

    scen_a = Scenario.model_validate(cfg_a)
    scen_b = Scenario.model_validate(cfg_b)
    diff = diff_scenarios(scen_a, scen_b)

    assert diff["has_changes"] is True
    assert diff["change_count"] == 1
    assert diff["summary"]["agents"] == 1
    assert "population_a/pop_pop_a" in diff["agents"]["changed"]
    assert "perspective" in diff["agents"]["changed"]["population_a/pop_pop_a"]


def test_cli_diff_text_json_and_error_handling(tmp_path: Path) -> None:
    cfg_a = build_scenario_template("geo", template="geopolitics")
    cfg_b = copy.deepcopy(cfg_a)
    cfg_b["step_budget"] = 30
    cfg_b["prompt_caching"] = False

    path_a = tmp_path / "scenario_a.yaml"
    path_b = tmp_path / "scenario_b.yaml"
    path_a.write_text(yaml.safe_dump(cfg_a, sort_keys=False), encoding="utf-8")
    path_b.write_text(yaml.safe_dump(cfg_b, sort_keys=False), encoding="utf-8")

    json_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "diff",
            str(path_a),
            str(path_b),
            "--format",
            "json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert json_proc.returncode == 0, json_proc.stderr
    payload = json.loads(json_proc.stdout)
    assert payload["has_changes"] is True
    assert payload["change_count"] == 2

    text_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "diff",
            str(path_a),
            str(path_b),
            "--format",
            "text",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert text_proc.returncode == 0, text_proc.stderr
    assert "=== Scenario Diff:" in text_proc.stdout
    assert "Config:" in text_proc.stdout
    assert "step_budget" in text_proc.stdout

    missing_path = tmp_path / "does_not_exist.yaml"
    err_proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "minimal_agora.cli",
            "diff",
            str(path_a),
            str(missing_path),
            "--format",
            "json",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert err_proc.returncode == 1
    err_payload = json.loads(err_proc.stdout)
    assert "error" in err_payload


def test_ci_workflow_covers_lint_types_tests_and_self_test() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    ci_path = repo_root / ".github" / "workflows" / "ci.yml"
    assert ci_path.is_file()

    ci_text = ci_path.read_text(encoding="utf-8")
    ci_data = yaml.safe_load(ci_text)

    matrix_versions = ci_data["jobs"]["test"]["strategy"]["matrix"]["python-version"]
    assert "3.12" in matrix_versions
    assert "3.13" in matrix_versions

    for expected_snippet in (
        "ruff check",
        "ruff format --check",
        "mypy",
        "pytest",
        "minimal-agora doctor --self-test --format json",
    ):
        assert expected_snippet in ci_text
