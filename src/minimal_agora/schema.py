from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import structlog

from minimal_agora.models import SchemaPolicy

logger = structlog.stdlib.get_logger(__name__)

_PYTHON_TYPE_NAMES = {
    int: "int",
    float: "float",
    str: "str",
    bool: "bool",
    list: "list",
    dict: "dict",
}


@dataclass
class SchemaValidationResult:
    """Result of validating and enforcing a state delta against an inferred schema."""

    sanitized_delta: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    rejected_fields: list[str] = field(default_factory=list)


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


def _set_nested(target: dict[str, Any], dotted_path: str, value: Any) -> None:
    parts = dotted_path.split(".")
    current = target
    for part in parts[:-1]:
        if part not in current or not isinstance(current[part], dict):
            current[part] = {}
        current = current[part]
    current[parts[-1]] = value


def enforce_state_delta(
    delta: dict[str, Any],
    schema: dict[str, dict[str, Any]],
    policy: SchemaPolicy = SchemaPolicy.WARN,
) -> SchemaValidationResult:
    """Validate a state delta and optionally strip violating fields per policy."""
    warnings: list[str] = []
    rejected: list[str] = []
    sanitized: dict[str, Any] = {}
    flat = _flatten_delta(delta)

    for path, value in flat:
        if path not in schema:
            warnings.append(f"New field {path}: not in original state (value={value!r})")
            if policy == SchemaPolicy.STRICT:
                rejected.append(path)
                continue
            _set_nested(sanitized, path, value)
            continue

        entry = schema[path]
        expected_type = entry.get("type")
        nullable = entry.get("nullable", False)

        if value is None and not nullable:
            warnings.append(f"Field {path}: got None but field was non-None in initial state")
            if policy in (SchemaPolicy.REJECT_TYPE_MISMATCH, SchemaPolicy.STRICT):
                rejected.append(path)
                continue
            _set_nested(sanitized, path, value)
            continue

        if value is not None and expected_type and not _type_compatible(value, expected_type):
            actual = type(value).__name__
            warnings.append(f"Field {path}: expected {expected_type}, got {actual}")
            if policy in (SchemaPolicy.REJECT_TYPE_MISMATCH, SchemaPolicy.STRICT):
                rejected.append(path)
                continue

        _set_nested(sanitized, path, value)

    if policy == SchemaPolicy.WARN:
        return SchemaValidationResult(
            sanitized_delta=delta,
            warnings=warnings,
            rejected_fields=[],
        )

    return SchemaValidationResult(
        sanitized_delta=sanitized,
        warnings=warnings,
        rejected_fields=rejected,
    )


def validate_state_delta(delta: dict[str, Any], schema: dict[str, dict[str, Any]]) -> list[str]:
    return enforce_state_delta(delta, schema, SchemaPolicy.WARN).warnings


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
