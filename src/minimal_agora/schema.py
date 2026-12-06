from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import structlog

logger = structlog.stdlib.get_logger(__name__)

_PYTHON_TYPE_NAMES = {
    int: "int",
    float: "float",
    str: "str",
    bool: "bool",
    list: "list",
    dict: "dict",
}


def infer_schema(initial_state: dict[str, Any], _prefix: str = "") -> dict[str, dict[str, Any]]:
    schema: dict[str, dict[str, Any]] = {}
    for key, value in initial_state.items():
        path = f"{_prefix}{key}" if not _prefix else f"{_prefix}.{key}"
        if isinstance(value, dict):
            schema.update(infer_schema(value, path))
        else:
            entry: dict[str, Any] = {}
            for py_type, name in _PYTHON_TYPE_NAMES.items():
                if isinstance(value, py_type) and not (py_type is int and isinstance(value, bool)):
                    entry["type"] = name
                    break
            else:
                if isinstance(value, bool):
                    entry["type"] = "bool"
                elif value is not None:
                    entry["type"] = type(value).__name__
            entry["nullable"] = value is None
            schema[path] = entry
    return schema


def _flatten_delta(delta: dict[str, Any], prefix: str = "") -> list[tuple[str, Any]]:
    pairs: list[tuple[str, Any]] = []
    for key, value in delta.items():
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict):
            pairs.extend(_flatten_delta(value, path))
        else:
            pairs.append((path, value))
    return pairs


def validate_state_delta(delta: dict[str, Any], schema: dict[str, dict[str, Any]]) -> list[str]:
    errors: list[str] = []
    flat = _flatten_delta(delta)

    for path, value in flat:
        if path not in schema:
            errors.append(f"New field {path}: not in original state (value={value!r})")
            continue

        entry = schema[path]
        expected_type = entry.get("type")
        nullable = entry.get("nullable", False)

        if value is None and not nullable:
            errors.append(f"Field {path}: got None but field was non-None in initial state")
            continue

        if value is not None and expected_type:
            actual = type(value).__name__
            if not _type_compatible(value, expected_type):
                errors.append(f"Field {path}: expected {expected_type}, got {actual}")

    return errors


def _type_compatible(value: Any, expected: str) -> bool:
    if expected == "float" and isinstance(value, (int, float)) and not isinstance(value, bool):
        return True
    if expected == "int" and isinstance(value, int) and not isinstance(value, bool):
        return True
    if expected == "str" and isinstance(value, str):
        return True
    if expected == "bool" and isinstance(value, bool):
        return True
    if expected == "list" and isinstance(value, list):
        return True
    return expected == "dict" and isinstance(value, dict)


DELTA_POLICIES = ("warn", "repair", "reject")


@dataclass
class DeltaReport:
    """Outcome of enforcing the state schema on one delta."""

    delta: dict[str, Any]
    warnings: list[str] = field(default_factory=list)
    repaired: int = 0
    rejected: int = 0
    new_fields: int = 0
    delta_dropped: bool = False


def _coerce(value: Any, expected: str) -> tuple[bool, Any]:
    """Losslessly coerce an LLM scalar to the expected type, if possible."""
    if isinstance(value, bool) and expected != "bool":
        return False, value
    if expected in ("int", "float"):
        if isinstance(value, float) and expected == "int" and value.is_integer():
            return True, int(value)
        if isinstance(value, str):
            text = value.strip().replace(",", "")
            try:
                number = float(text)
            except ValueError:
                return False, value
            if expected == "int":
                return (True, int(number)) if number.is_integer() else (False, value)
            return True, number
    if expected == "bool" and isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("true", "yes"):
            return True, True
        if lowered in ("false", "no"):
            return True, False
    return False, value


def _set_path(target: dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    for part in parts[:-1]:
        target = target.setdefault(part, {})
    target[parts[-1]] = value


def enforce_state_delta(
    delta: dict[str, Any],
    schema: dict[str, dict[str, Any]],
    *,
    policy: str = "repair",
    allow_new_fields: bool = True,
) -> DeltaReport:
    """Validate a delta against the schema and return the delta that may be applied.

    - ``warn``: keep the delta untouched, only report problems (legacy behavior).
    - ``repair``: coerce losslessly where possible, drop fields that still violate
      the schema, keep the rest.
    - ``reject``: drop the whole delta if any field violates the schema.

    New fields (absent from the initial state) are kept unless ``allow_new_fields``
    is false; they are always counted and reported.
    """
    if policy not in DELTA_POLICIES:
        raise ValueError(f"Unknown delta policy: {policy}")

    containers = {p.rsplit(".", 1)[0] for p in schema if "." in p}
    containers |= {p.rsplit(".", 1)[0] for p in containers if "." in p}
    leaves = set(schema)

    report = DeltaReport(delta={})
    kept: list[tuple[str, Any]] = []
    violations = 0

    def check(path: str, value: Any) -> None:
        nonlocal violations
        # A scalar leaf in the original cannot become a dict, and a container cannot
        # become a scalar: both would corrupt the state tree.
        if path in containers and not isinstance(value, dict):
            violations += 1
            report.rejected += 1
            report.warnings.append(
                f"rejected {path}: expected nested object, got {type(value).__name__}"
            )
            return
        if isinstance(value, dict):
            if path in leaves:
                violations += 1
                report.rejected += 1
                report.warnings.append(f"rejected {path}: expected scalar, got object")
                return
            for key, child in value.items():
                check(f"{path}.{key}", child)
            return
        if path not in leaves:
            report.new_fields += 1
            if allow_new_fields:
                report.warnings.append(f"new field {path} (value={value!r})")
                kept.append((path, value))
            else:
                violations += 1
                report.rejected += 1
                report.warnings.append(f"rejected new field {path} (value={value!r})")
            return
        entry = schema[path]
        expected = entry.get("type")
        if value is None:
            if entry.get("nullable", False):
                kept.append((path, value))
            else:
                violations += 1
                report.rejected += 1
                report.warnings.append(f"rejected {path}: got None, initial value was not None")
            return
        if not expected or _type_compatible(value, expected):
            kept.append((path, value))
            return
        ok, coerced = _coerce(value, expected)
        if ok:
            report.repaired += 1
            report.warnings.append(
                f"repaired {path}: {value!r} -> {coerced!r} (expected {expected})"
            )
            kept.append((path, coerced))
            return
        violations += 1
        report.rejected += 1
        report.warnings.append(
            f"rejected {path}: expected {expected}, got {type(value).__name__} ({value!r})"
        )

    for key, value in delta.items():
        check(key, value)

    if policy == "warn":
        report.delta = delta
        report.repaired = 0
        report.rejected = 0
        return report

    if policy == "reject" and violations:
        report.delta_dropped = True
        report.warnings.append("delta rejected: step leaves state unchanged")
        return report

    for path, value in kept:
        _set_path(report.delta, path, value)
    return report
