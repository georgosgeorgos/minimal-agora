"""Portable Decision-Making Academy case exporter for minimal-agora.

Exports multi-agent debate runs, hubs, or historical backtests into the
``minimal-agora.decision-cases/v1`` JSON schema with strict symlink/path
containment, actor positions, scenario evidence, predicted outcome
distributions with Wilson 95% CIs, and ground-truth/Brier metadata when
available.
"""

from __future__ import annotations

import json
import math
import os
import stat
import tempfile
from collections import defaultdict
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

from minimal_agora.analysis import weighted_rates
from minimal_agora.backtest import (
    LEAKAGE_CATEGORIES,
    _summarize_case_bucket,
    classify_leakage_risk,
    parse_iso_date,
)
from minimal_agora.models import Trajectory
from minimal_agora.stats_utils import wilson_ci

SCHEMA_VERSION = "minimal-agora.decision-cases/v1"
_MAX_TRAJECTORY_BYTES = 32 * 1024 * 1024  # 32 MiB per trajectory file safety cap


def _pkg_version() -> str:
    try:
        return version("minimal-agora")
    except (PackageNotFoundError, ImportError):
        return "0.0.0-dev"


def _is_contained_non_symlink(path: Path, root_resolved: Path) -> bool:
    """Return True iff ``path`` and its parent chain under root contain no symlinks."""
    if path.is_symlink():
        return False
    cur = path
    while True:
        if cur.is_symlink():
            return False
        try:
            cur_resolved = cur.resolve()
        except OSError:
            return False
        if cur_resolved == root_resolved:
            return True
        if not cur_resolved.is_relative_to(root_resolved):
            return False
        parent = cur.parent
        if parent == cur:
            return False
        cur = parent


def _read_json_contained(
    path: Path, root_resolved: Path, *, max_bytes: int = _MAX_TRAJECTORY_BYTES
) -> Any:
    if not _is_contained_non_symlink(path, root_resolved):
        return None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
            return None
        with os.fdopen(fd, "rb") as fh:
            fd = -1
            raw_bytes = fh.read(max_bytes + 1)
        if len(raw_bytes) > max_bytes:
            return None
        return json.loads(raw_bytes.decode("utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        return None
    finally:
        if fd >= 0:
            os.close(fd)


def _extract_run_case(
    run_dir: Path,
    root_resolved: Path,
    *,
    case_id: str,
    ground_truth: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Extract a single ``decision-cases/v1`` record from a contained run directory."""
    if not _is_contained_non_symlink(run_dir, root_resolved) or not run_dir.is_dir():
        return None

    trajs: list[tuple[Path, dict[str, Any]]] = []
    for tf in sorted(run_dir.glob("trajectory_*/trajectory.json")):
        raw = _read_json_contained(tf, root_resolved)
        if isinstance(raw, dict) and ("steps" in raw or "outcome" in raw or "scenario_name" in raw):
            trajs.append((tf.parent, raw))

    report_raw = _read_json_contained(run_dir / "report.json", root_resolved)
    report_dict = report_raw if isinstance(report_raw, dict) else {}

    if not trajs and not report_dict:
        return None

    scenario_name = str(
        report_dict.get("scenario_name")
        or (trajs[0][1].get("scenario_name") if trajs else None)
        or run_dir.name
    )
    question = str(report_dict.get("question") or "")

    # Outcome distribution + Wilson 95% CIs
    outcome_counts: dict[str, int] = defaultdict(int)
    total_steps = 0
    for _, t in trajs:
        raw_out = t.get("outcome")
        cls = (
            str(raw_out.get("classification") or "unclassified")
            if isinstance(raw_out, dict)
            else "unclassified"
        )
        outcome_counts[cls] += 1
        raw_steps = t.get("steps")
        if isinstance(raw_steps, list):
            total_steps += len(raw_steps)

    if not outcome_counts and isinstance(report_dict.get("outcomes"), dict):
        for k, v in report_dict["outcomes"].items():
            if isinstance(k, str) and isinstance(v, int) and not isinstance(v, bool) and v >= 0:
                outcome_counts[k] = v

    n_traj = len(trajs) if trajs else sum(outcome_counts.values())
    if n_traj <= 0:
        return None

    mean_steps = round(total_steps / len(trajs), 2) if trajs else 0.0
    rates = {cls: cnt / n_traj for cls, cnt in outcome_counts.items()}
    sample: float = n_traj
    weighted, n_eff = weighted_rates([Trajectory.model_validate(t) for _, t in trajs])
    if n_eff is not None:
        rates, sample = weighted, n_eff
    predicted_distribution: dict[str, dict[str, Any]] = {}
    for cls, cnt in sorted(outcome_counts.items(), key=lambda kv: (-kv[1], kv[0])):
        predicted_distribution[cls] = {
            "count": cnt,
            "probability": round(rates[cls], 4),
            "ci_95": list(wilson_ci(rates[cls] * sample, sample)),
        }
    # Match backtest.score_prediction tie-breaking: highest count, then lexicographically greatest
    leading_outcome = max(outcome_counts.items(), key=lambda kv: (rates[kv[0]], kv[0]))[0]
    leading_info = predicted_distribution[leading_outcome]

    # Scenario evidence: initial_state, observed wildcards, key chronicle excerpts
    initial_state: dict[str, Any] = {}
    wildcards_observed: set[str] = set()
    chronicle_excerpts: list[str] = []

    # Actor positions aggregated across trajectories
    actor_stats: dict[str, dict[str, Any]] = {}
    for traj_dir, t in trajs:
        raw_steps = t.get("steps")
        if isinstance(raw_steps, list):
            if (
                not initial_state
                and raw_steps
                and isinstance(raw_steps[0], dict)
                and isinstance(raw_steps[0].get("state_before"), dict)
            ):
                initial_state = raw_steps[0]["state_before"]
            for st in raw_steps:
                if not isinstance(st, dict):
                    continue
                res = st.get("resolution")
                if (
                    len(chronicle_excerpts) < 4
                    and isinstance(res, dict)
                    and isinstance(res.get("narrative"), str)
                    and res["narrative"].strip()
                ):
                    chronicle_excerpts.append(res["narrative"].strip()[:280])
                raw_props = st.get("proposals")
                if isinstance(raw_props, list):
                    for p in raw_props:
                        if not isinstance(p, dict):
                            continue
                        agent_name = p.get("agent")
                        if not isinstance(agent_name, str) or not agent_name:
                            continue
                        rec = actor_stats.setdefault(
                            agent_name,
                            {
                                "agent": agent_name,
                                "role": str(p.get("role") or "actor"),
                                "n_proposals": 0,
                                "_conf_sum": 0.0,
                                "_conf_n": 0,
                                "sample_reasoning": "",
                            },
                        )
                        rec["n_proposals"] += 1
                        conf = p.get("confidence")
                        if (
                            isinstance(conf, (int, float))
                            and not isinstance(conf, bool)
                            and math.isfinite(float(conf))
                        ):
                            rec["_conf_sum"] += float(conf)
                            rec["_conf_n"] += 1
                        reasoning = p.get("reasoning")
                        if (
                            not rec["sample_reasoning"]
                            and isinstance(reasoning, str)
                            and reasoning.strip()
                        ):
                            rec["sample_reasoning"] = reasoning.strip()[:280]

        board_dir = traj_dir / "board"
        if _is_contained_non_symlink(board_dir, root_resolved) and board_dir.is_dir():
            for wc_file in sorted(board_dir.glob("wildcard_step_*.json")):
                wc_raw = _read_json_contained(wc_file, root_resolved)
                if isinstance(wc_raw, dict) and isinstance(wc_raw.get("name"), str):
                    wildcards_observed.add(wc_raw["name"])

    actor_positions: list[dict[str, Any]] = []
    for name in sorted(actor_stats):
        rec = actor_stats[name]
        mean_conf = round(rec["_conf_sum"] / rec["_conf_n"], 4) if rec["_conf_n"] > 0 else None
        actor_positions.append(
            {
                "agent": rec["agent"],
                "role": rec["role"],
                "n_proposals": rec["n_proposals"],
                "mean_confidence": mean_conf,
                "sample_reasoning": rec["sample_reasoning"],
            }
        )

    return {
        "case_id": case_id,
        "scenario_name": scenario_name,
        "question": question,
        "n_trajectories": n_traj,
        "mean_steps": mean_steps,
        "leakage_risk": (
            str(ground_truth.get("leakage_risk") or "unknown_cutoff")
            if isinstance(ground_truth, dict)
            else "unknown_cutoff"
        ),
        "scenario_evidence": {
            "initial_state": initial_state,
            "wildcards_observed": sorted(wildcards_observed),
            "key_chronicle_excerpts": chronicle_excerpts,
        },
        "actor_positions": actor_positions,
        "predicted_distribution": predicted_distribution,
        "leading_outcome": leading_outcome,
        "leading_probability": leading_info["probability"],
        "ground_truth": ground_truth,
    }


def _validate_optional_iso_date(value: Any, field_name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise TypeError(f"Invalid {field_name} in backtest_summary.json: expected YYYY-MM-DD")
    return parse_iso_date(value).isoformat()


def _validate_optional_finite_float(value: Any, field_name: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"Invalid numeric field {field_name} in backtest_summary.json")
    fv = float(value)
    if not math.isfinite(fv):
        raise ValueError(f"Non-finite numeric field {field_name} in backtest_summary.json")
    return fv


def export_decision_cases(
    source_dir: Path,
    output_path: Path | None = None,
) -> dict[str, Any]:
    """Export a run, backtest, or hub directory to ``minimal-agora.decision-cases/v1``."""
    src = Path(source_dir)
    if not src.exists() or not src.is_dir():
        raise ValueError(f"Source directory not found: {src}")
    if src.is_symlink():
        raise ValueError(f"Refusing to export symlink directory: {src}")
    root_resolved = src.resolve()

    cases: list[dict[str, Any]] = []
    source_type = "run"

    temporal_audit: dict[str, Any] | None = None
    bt_summary_path = src / "backtest_summary.json"
    if bt_summary_path.exists() or bt_summary_path.is_symlink():
        bt_summary_raw = _read_json_contained(bt_summary_path, root_resolved)
        if not isinstance(bt_summary_raw, dict) or not isinstance(
            bt_summary_raw.get("cases"), list
        ):
            raise ValueError(f"Invalid or unreadable backtest_summary.json in {src}")
        source_type = "backtest"
        raw_ta = bt_summary_raw.get("temporal_audit")
        suite_cutoff: str | None = None
        if raw_ta is not None:
            if not isinstance(raw_ta, dict):
                raise ValueError("Invalid temporal_audit in backtest_summary.json")
            suite_cutoff = _validate_optional_iso_date(
                raw_ta.get("model_cutoff"), "temporal_audit.model_cutoff"
            )

        exported_bt_rows: list[dict[str, Any]] = []
        for idx, c in enumerate(bt_summary_raw["cases"]):
            if not isinstance(c, dict):
                continue
            cname = str(c.get("name") or f"case_{idx:02d}")
            event_date = _validate_optional_iso_date(c.get("event_date"), f"{cname}.event_date")
            case_cutoff = _validate_optional_iso_date(
                c.get("model_cutoff"), f"{cname}.model_cutoff"
            )
            if suite_cutoff is not None and case_cutoff is not None and case_cutoff != suite_cutoff:
                raise ValueError(
                    f"Contradictory model_cutoff in backtest_summary.json for {cname!r}: "
                    f"{case_cutoff} != {suite_cutoff}"
                )
            effective_cutoff = case_cutoff if case_cutoff is not None else suite_cutoff
            expected_risk = classify_leakage_risk(event_date, effective_cutoff)
            raw_risk = c.get("leakage_risk")
            if raw_risk is not None:
                if not isinstance(raw_risk, str) or raw_risk not in LEAKAGE_CATEGORIES:
                    raise ValueError(
                        f"Invalid leakage_risk {raw_risk!r} in backtest_summary.json for {cname!r}"
                    )
                if raw_risk != expected_risk:
                    raise ValueError(
                        f"Inconsistent leakage_risk {raw_risk!r} for {cname!r} "
                        f"(expected {expected_risk!r} from event_date={event_date!r}, "
                        f"model_cutoff={effective_cutoff!r})"
                    )

            p_actual = _validate_optional_finite_float(c.get("p_actual"), f"{cname}.p_actual")
            brier = _validate_optional_finite_float(c.get("brier_score"), f"{cname}.brier_score")
            log_loss = _validate_optional_finite_float(c.get("log_loss"), f"{cname}.log_loss")
            cal_err = _validate_optional_finite_float(
                c.get("calibration_error"), f"{cname}.calibration_error"
            )
            top_prob = _validate_optional_finite_float(c.get("top_prob"), f"{cname}.top_prob")

            gt = {
                "actual_outcome": c.get("actual_outcome"),
                "event_date": event_date,
                "model_cutoff": effective_cutoff,
                "leakage_risk": expected_risk,
                "p_actual": p_actual,
                "brier_score": brier,
                "log_loss": log_loss,
                "calibration_error": cal_err,
                "top_hit": c.get("top_hit"),
                "notes": str(c.get("notes") or ""),
            }
            raw_run_dir = c.get("run_dir")
            candidate_name = Path(raw_run_dir).name if isinstance(raw_run_dir, str) else ""
            case_dir = (src / candidate_name) if candidate_name else None
            if (
                case_dir is not None
                and _is_contained_non_symlink(case_dir, root_resolved)
                and case_dir.is_dir()
            ):
                rec = _extract_run_case(case_dir, root_resolved, case_id=cname, ground_truth=gt)
                if rec is not None:
                    cases.append(rec)
                    exported_bt_rows.append(
                        {
                            "leakage_risk": expected_risk,
                            "top_hit": bool(c.get("top_hit")),
                            "top_prob": top_prob if top_prob is not None else 0.0,
                            "brier_score": brier if brier is not None else 0.0,
                            "log_loss": log_loss if log_loss is not None else 0.0,
                            "calibration_error": cal_err if cal_err is not None else 0.0,
                        }
                    )

        if raw_ta is not None:
            temporal_audit = {
                "model": raw_ta.get("model") if isinstance(raw_ta.get("model"), str) else None,
                "model_cutoff": suite_cutoff,
                "cutoff_source": (
                    str(raw_ta.get("cutoff_source"))
                    if isinstance(raw_ta.get("cutoff_source"), str)
                    else "unspecified"
                ),
                "breakdown": {
                    cat: _summarize_case_bucket(
                        [r for r in exported_bt_rows if r["leakage_risk"] == cat]
                    )
                    for cat in LEAKAGE_CATEGORIES
                },
            }
    else:
        single = _extract_run_case(src, root_resolved, case_id=root_resolved.name or "run")
        if single is not None:
            source_type = "run"
            cases.append(single)
        else:
            source_type = "hub"
            for child in sorted(src.iterdir(), key=lambda p: p.name):
                if child.name.startswith(".") or child.is_symlink() or not child.is_dir():
                    continue
                rec = _extract_run_case(child, root_resolved, case_id=child.name)
                if rec is not None:
                    cases.append(rec)

    if not cases:
        raise ValueError(f"No exportable simulation runs or backtest cases found in {src}")

    payload: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "source_name": root_resolved.name or "run",
        "source_type": source_type,
        "minimal_agora_version": _pkg_version(),
        "temporal_audit": temporal_audit,
        "case_count": len(cases),
        "cases": cases,
    }

    if output_path is not None:
        out = Path(output_path)
        if out.is_symlink():
            raise ValueError(f"Refusing to overwrite symlink output file: {out}")
        out.parent.mkdir(parents=True, exist_ok=True)
        out_resolved = out.resolve()
        if out_resolved.is_relative_to(root_resolved):
            raise ValueError(f"Output file must be placed outside source directory: {out}")

        encoded = (json.dumps(payload, indent=2, default=str, allow_nan=False) + "\n").encode(
            "utf-8"
        )
        fd, tmp_name = tempfile.mkstemp(dir=out.parent, suffix=".json.tmp")
        tmp_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "wb") as fh:
                fd = -1
                fh.write(encoded)
            os.replace(tmp_path, out)
        except Exception:
            if fd >= 0:
                os.close(fd)
            tmp_path.unlink(missing_ok=True)
            raise

    return payload
