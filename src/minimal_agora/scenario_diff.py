"""Structural scenario diff utility for minimal-agora.

Computes clean, researcher-readable structural diffs between two scenario
YAML/JSON files across top-level config, initial_state, actors/agents,
wildcards, and termination/outcome rules.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from minimal_agora.models import Scenario
from minimal_agora.scenario import load_scenario

_DEDICATED_SECTIONS = frozenset(
    {"initial_state", "agents", "entities", "wildcards", "termination", "outcome"}
)
_MISSING = object()


def _values_equal(a: Any, b: Any) -> bool:
    """Compare values while distinguishing bool/int/float types (e.g. True vs 1 vs 1.0)."""
    if a is _MISSING or b is _MISSING:
        return a is b
    if (
        type(a) is not type(b)
        and isinstance(a, (bool, int, float))
        and isinstance(b, (bool, int, float))
    ):
        return False
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_values_equal(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(_values_equal(x, y) for x, y in zip(a, b, strict=True))
    return bool(a == b)


def _unique_key(existing: dict[str, Any], base: str) -> str:
    if base not in existing:
        return base
    idx = 2
    while f"{base}#{idx}" in existing:
        idx += 1
    return f"{base}#{idx}"


def _flatten_dict(obj: dict[str, Any], prefix: str = "") -> dict[str, Any]:
    """Flatten nested dicts to dot-separated leaf paths (preserving empty dicts)."""
    flat: dict[str, Any] = {}
    for k, v in obj.items():
        key_str = str(k).replace(".", "\\.") if "." in str(k) else str(k)
        path = f"{prefix}.{key_str}" if prefix else key_str
        if isinstance(v, dict) and v:
            flat.update(_flatten_dict(v, path))
        else:
            flat[path] = v
    return flat


def _extract_agents_map(scenario: Scenario) -> dict[str, dict[str, Any]]:
    """Index agents by unique name (or ``entity/name`` for entity scenarios)."""
    agents: dict[str, dict[str, Any]] = {}
    for a in scenario.agents:
        key = _unique_key(agents, a.name)
        agents[key] = a.model_dump(mode="json")
    for ent in scenario.entities:
        for a in ent.agents:
            base = f"{ent.name}/{a.name}"
            key = _unique_key(agents, base)
            agents[key] = {**a.model_dump(mode="json"), "entity": ent.name}
    return agents


def _extract_wildcards_map(scenario: Scenario) -> dict[str, dict[str, Any]]:
    wildcards: dict[str, dict[str, Any]] = {}
    for wc in scenario.wildcards:
        key = _unique_key(wildcards, wc.name)
        wildcards[key] = wc.model_dump(mode="json")
    return wildcards


def _extract_entities_meta_map(scenario: Scenario) -> dict[str, dict[str, Any]]:
    entities: dict[str, dict[str, Any]] = {}
    for ent in scenario.entities:
        dumped = ent.model_dump(mode="json")
        dumped.pop("agents", None)
        key = _unique_key(entities, ent.name)
        entities[key] = dumped
    return entities


def _diff_named_records(
    map_a: dict[str, dict[str, Any]],
    map_b: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    added = sorted(k for k in map_b if k not in map_a)
    removed = sorted(k for k in map_a if k not in map_b)
    changed: dict[str, dict[str, dict[str, Any]]] = {}
    for name in sorted(k for k in map_a if k in map_b):
        rec_a, rec_b = map_a[name], map_b[name]
        field_diffs: dict[str, dict[str, Any]] = {}
        for field in sorted(set(rec_a) | set(rec_b)):
            va, vb = rec_a.get(field), rec_b.get(field)
            if not _values_equal(va, vb):
                field_diffs[field] = {"old": va, "new": vb}
        if field_diffs:
            changed[name] = field_diffs
    return {"added": added, "removed": removed, "changed": changed}


def diff_scenarios(
    scenario_a: Scenario,
    scenario_b: Scenario,
    *,
    label_a: str | None = None,
    label_b: str | None = None,
) -> dict[str, Any]:
    """Compute a structured diff across config, initial_state, agents, wildcards, and termination."""
    dump_a = scenario_a.model_dump(mode="json")
    dump_b = scenario_b.model_dump(mode="json")

    # 1. All top-level config fields (everything outside dedicated sections)
    config_changes: list[dict[str, Any]] = []
    for field in sorted(k for k in (set(dump_a) | set(dump_b)) if k not in _DEDICATED_SECTIONS):
        va, vb = dump_a.get(field, _MISSING), dump_b.get(field, _MISSING)
        if not _values_equal(va, vb):
            config_changes.append(
                {
                    "field": field,
                    "old": None if va is _MISSING else va,
                    "new": None if vb is _MISSING else vb,
                }
            )

    # Also capture entity metadata changes (type, initial_state, interactions, agentless entities)
    ent_diff = _diff_named_records(
        _extract_entities_meta_map(scenario_a),
        _extract_entities_meta_map(scenario_b),
    )
    if ent_diff["added"] or ent_diff["removed"] or ent_diff["changed"]:
        config_changes.append(
            {
                "field": "entities",
                "old": sorted(_extract_entities_meta_map(scenario_a)),
                "new": sorted(_extract_entities_meta_map(scenario_b)),
                "details": ent_diff,
            }
        )

    # 2. Initial state leaf diff
    flat_a = _flatten_dict(dump_a.get("initial_state") or {})
    flat_b = _flatten_dict(dump_b.get("initial_state") or {})
    state_added = {k: flat_b[k] for k in sorted(flat_b) if k not in flat_a}
    state_removed = {k: flat_a[k] for k in sorted(flat_a) if k not in flat_b}
    state_changed = {
        k: {"old": flat_a[k], "new": flat_b[k]}
        for k in sorted(flat_a)
        if k in flat_b and not _values_equal(flat_a[k], flat_b[k])
    }
    initial_state_diff = {
        "added": state_added,
        "removed": state_removed,
        "changed": state_changed,
    }

    # 3. Agents / actors
    agents_diff = _diff_named_records(
        _extract_agents_map(scenario_a),
        _extract_agents_map(scenario_b),
    )

    # 4. Wildcards (including order sensitivity for roll_wildcard())
    wildcards_diff = _diff_named_records(
        _extract_wildcards_map(scenario_a),
        _extract_wildcards_map(scenario_b),
    )
    wc_order_a = [wc.name for wc in scenario_a.wildcards]
    wc_order_b = [wc.name for wc in scenario_b.wildcards]
    wc_reordered = (
        not wildcards_diff["added"] and not wildcards_diff["removed"] and wc_order_a != wc_order_b
    )
    wildcards_diff["order_changed"] = wc_reordered

    # 5. Termination & outcome rules (distinguishing missing keys from explicit null)
    term_a = dump_a.get("termination") or {}
    term_b = dump_b.get("termination") or {}
    term_changes: list[dict[str, Any]] = []
    for key in sorted(set(term_a) | set(term_b)):
        va, vb = term_a.get(key, _MISSING), term_b.get(key, _MISSING)
        if not _values_equal(va, vb):
            term_changes.append(
                {
                    "field": f"termination.{key}",
                    "old": "<unset>" if va is _MISSING else va,
                    "new": "<unset>" if vb is _MISSING else vb,
                }
            )

    out_a = dump_a.get("outcome") or {}
    out_b = dump_b.get("outcome") or {}
    for key in sorted(set(out_a) | set(out_b)):
        va, vb = out_a.get(key, _MISSING), out_b.get(key, _MISSING)
        if not _values_equal(va, vb):
            term_changes.append(
                {
                    "field": f"outcome.{key}",
                    "old": "<unset>" if va is _MISSING else va,
                    "new": "<unset>" if vb is _MISSING else vb,
                }
            )

    section_counts = {
        "config": len(config_changes),
        "initial_state": len(state_added) + len(state_removed) + len(state_changed),
        "agents": (
            len(agents_diff["added"]) + len(agents_diff["removed"]) + len(agents_diff["changed"])
        ),
        "wildcards": (
            len(wildcards_diff["added"])
            + len(wildcards_diff["removed"])
            + len(wildcards_diff["changed"])
            + (1 if wc_reordered else 0)
        ),
        "termination": len(term_changes),
    }
    total_changes = sum(section_counts.values())

    return {
        "scenario_a": label_a or scenario_a.name,
        "scenario_b": label_b or scenario_b.name,
        "has_changes": total_changes > 0,
        "change_count": total_changes,
        "summary": section_counts,
        "config": config_changes,
        "initial_state": initial_state_diff,
        "agents": agents_diff,
        "wildcards": wildcards_diff,
        "termination": term_changes,
    }


def diff_scenario_files(path_a: Path, path_b: Path) -> dict[str, Any]:
    """Load two scenario YAML/JSON files and return their structural diff."""
    p_a = Path(path_a)
    p_b = Path(path_b)
    if not p_a.is_file():
        raise FileNotFoundError(f"Scenario file not found: {p_a}")
    if not p_b.is_file():
        raise FileNotFoundError(f"Scenario file not found: {p_b}")
    scen_a = load_scenario(p_a)
    scen_b = load_scenario(p_b)
    return diff_scenarios(scen_a, scen_b, label_a=str(p_a), label_b=str(p_b))


def format_scenario_diff(diff: dict[str, Any]) -> str:
    """Format a structural scenario diff as a crisp, scannable terminal report."""
    lines = [f"=== Scenario Diff: {diff['scenario_a']} -> {diff['scenario_b']} ==="]
    if not diff["has_changes"]:
        lines.append("No structural differences found.")
        return "\n".join(lines)

    s = diff["summary"]
    lines.append(
        f"Total changes: {diff['change_count']} "
        f"(config: {s['config']}, initial_state: {s['initial_state']}, "
        f"agents: {s['agents']}, wildcards: {s['wildcards']}, termination: {s['termination']})"
    )

    if diff["config"]:
        lines.append("\nConfig:")
        for item in diff["config"]:
            lines.append(f"  ~ {item['field']}: {item['old']!r} -> {item['new']!r}")

    st = diff["initial_state"]
    if st["added"] or st["removed"] or st["changed"]:
        lines.append("\nInitial State:")
        for k, v in st["added"].items():
            lines.append(f"  + {k}: {v!r}")
        for k, v in st["removed"].items():
            lines.append(f"  - {k}: {v!r}")
        for k, ch in st["changed"].items():
            lines.append(f"  ~ {k}: {ch['old']!r} -> {ch['new']!r}")

    ag = diff["agents"]
    if ag["added"] or ag["removed"] or ag["changed"]:
        lines.append("\nAgents:")
        for name in ag["added"]:
            lines.append(f"  + {name}")
        for name in ag["removed"]:
            lines.append(f"  - {name}")
        for name, fields in ag["changed"].items():
            changed_keys = ", ".join(sorted(fields))
            lines.append(f"  ~ {name} ({changed_keys})")

    wc = diff["wildcards"]
    if wc["added"] or wc["removed"] or wc["changed"] or wc.get("order_changed"):
        lines.append("\nWildcards:")
        for name in wc["added"]:
            lines.append(f"  + {name}")
        for name in wc["removed"]:
            lines.append(f"  - {name}")
        for name, fields in wc["changed"].items():
            changed_keys = ", ".join(sorted(fields))
            lines.append(f"  ~ {name} ({changed_keys})")
        if wc.get("order_changed"):
            lines.append("  ~ wildcard order changed")

    if diff["termination"]:
        lines.append("\nTermination & Outcome:")
        for item in diff["termination"]:
            lines.append(f"  ~ {item['field']}: {item['old']!r} -> {item['new']!r}")

    return "\n".join(lines)
