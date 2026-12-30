from __future__ import annotations

import json
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from minimal_agora.analysis import (
    _get_nested,
    compute_statistics,
    extract_field_timelines,
    load_trajectories,
)
from minimal_agora.dashboard_template import DASHBOARD_HTML
from minimal_agora.loop import _aggregate_trajectory_quality, estimate_token_cost
from minimal_agora.models import Step, Trajectory, TrajectoryOutcome


class DashboardHandler(SimpleHTTPRequestHandler):
    run_dir: Path
    runs_root: Path
    fields: list[str]
    populations: list[str]
    score_fields: list[str]

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/":
            self._serve_html()
        elif path == "/api/data":
            self._serve_data()
        elif path == "/api/runs":
            self._serve_runs()
        elif path == "/api/stream":
            self._serve_sse()
        elif path == "/api/export":
            self._serve_export()
        else:
            self.send_error(404)

    def _serve_html(self):
        body = _build_html().encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _resolve_run_dir(self) -> Path:
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)
        run_name = params.get("run", [None])[0]
        if run_name and any(
            run["dirname"] == run_name for run in _list_runs(self.runs_root, self.run_dir)
        ):
            return self.runs_root / run_name
        return self.run_dir

    def _serve_data(self):
        run_dir = self._resolve_run_dir()
        data = _collect_data(run_dir, self.fields or None, self.populations, self.score_fields)
        data["run_dir"] = run_dir.name
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_runs(self):
        runs = _list_runs(self.runs_root, self.run_dir)
        body = json.dumps(runs).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_export(self):
        run_dir = self._resolve_run_dir()
        html = _build_static_html(
            run_dir,
            fields=self.fields or None,
            populations=self.populations,
            score_fields=self.score_fields,
        )
        body = html.encode("utf-8")
        filename = f"{run_dir.name}-report.html"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _serve_sse(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        last_signature = None
        try:
            while True:
                run_dir = self._resolve_run_dir()
                data = _collect_data(
                    run_dir, self.fields or None, self.populations, self.score_fields
                )
                data["run_dir"] = run_dir.name
                signature = (data.get("n_trajectories", 0), data.get("total_steps", 0))
                if signature != last_signature:
                    msg = f"data: {json.dumps(data)}\n\n"
                    self.wfile.write(msg.encode())
                    self.wfile.flush()
                    last_signature = signature
                time.sleep(2)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, format, *args):
        pass


def _flatten_state(state: dict, prefix: str = "") -> dict[str, float]:
    flat: dict[str, float] = {}
    for k, v in state.items():
        key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            flat.update(_flatten_state(v, key))
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            flat[key] = float(v)
    return flat


def _list_runs(runs_root: Path, current_run_dir: Path) -> list[dict]:
    runs = []
    if not runs_root or not runs_root.is_dir():
        return [
            {
                "dirname": current_run_dir.name,
                "scenario": current_run_dir.name,
                "n_trajectories": 0,
                "current": True,
            }
        ]
    for d in sorted(runs_root.iterdir()):
        if not d.is_dir():
            continue
        traj_dirs = sorted(
            td
            for td in d.glob("trajectory_*")
            if (td / "trajectory.json").is_file() or any((td / "history").glob("step_*_full.json"))
        )
        if not traj_dirs:
            continue
        scenario = d.name
        traj_file = traj_dirs[0] / "trajectory.json"
        if traj_file.is_file():
            try:
                meta = json.loads(traj_file.read_text())
                scenario = meta.get("scenario_name", d.name)
            except (json.JSONDecodeError, OSError):
                pass
        outcomes = {}
        report = d / "report.json"
        if report.is_file():
            try:
                report_data = json.loads(report.read_text())
                outcomes = report_data.get("outcomes", {})
                scenario = report_data.get("scenario_name", scenario)
            except (json.JSONDecodeError, OSError):
                pass
        runs.append(
            {
                "dirname": d.name,
                "scenario": scenario,
                "n_trajectories": len(traj_dirs),
                "outcomes": outcomes,
                "current": d.resolve() == current_run_dir.resolve(),
            }
        )
    return runs


def _load_dashboard_trajectories(run_dir: Path) -> list[Trajectory]:
    """Read completed trajectories, including particle runs saved as step checkpoints."""
    trajectories = load_trajectories(run_dir)
    loaded_ids = {t.trajectory_id for t in trajectories}
    summary_path = run_dir / "artifacts" / "summary.json"
    try:
        summary = json.loads(summary_path.read_text()) if summary_path.is_file() else {}
    except (json.JSONDecodeError, OSError):
        summary = {}
    summary_by_id = {entry["id"]: entry for entry in summary.get("trajectories", [])}

    for traj_dir in sorted(run_dir.glob("trajectory_*")):
        try:
            trajectory_id = int(traj_dir.name.removeprefix("trajectory_"))
        except ValueError:
            continue
        if trajectory_id in loaded_ids:
            continue
        step_files = sorted((traj_dir / "history").glob("step_*_full.json"))
        if not step_files:
            continue
        try:
            steps = [Step.model_validate_json(path.read_text()) for path in step_files]
        except (OSError, ValueError):
            continue
        if [step.step_number for step in steps] != list(range(len(steps))):
            continue
        info = summary_by_id.get(trajectory_id, {})
        if info.get("n_steps") is not None and info["n_steps"] != len(steps):
            continue
        outcome = None
        if info.get("outcome"):
            outcome = TrajectoryOutcome(
                classification=info["outcome"],
                final_step=info.get("final_step", steps[-1].step_number),
                final_state=steps[-1].state_after,
            )
        trajectories.append(
            Trajectory(
                scenario_name=summary.get("scenario", run_dir.name),
                trajectory_id=trajectory_id,
                steps=steps,
                outcome=outcome,
                total_tokens={
                    "total_input_tokens": sum(
                        step.token_usage.total_input_tokens for step in steps if step.token_usage
                    ),
                    "total_output_tokens": sum(
                        step.token_usage.total_output_tokens for step in steps if step.token_usage
                    ),
                },
            )
        )
    return sorted(trajectories, key=lambda t: t.trajectory_id)


def _collect_data(
    run_dir: Path,
    fields: list[str] | None,
    populations: list[str],
    score_fields: list[str],
) -> dict:
    trajectories = _load_dashboard_trajectories(run_dir)
    if not trajectories:
        return {
            "n_trajectories": 0,
            "outcomes": {},
            "steps": {},
            "timelines": {},
            "populations": {},
        }
    if fields is None and trajectories[0].steps:
        fields = sorted(_flatten_state(trajectories[0].steps[0].state_after).keys())[:10]
    fields = fields or []

    outcomes: dict[str, int] = {}
    steps_by_outcome: dict[str, list[int]] = {}
    all_fitness: list[list[float | None]] = []

    for t in trajectories:
        cls = t.outcome.classification if t.outcome else "unclassified"
        outcomes[cls] = outcomes.get(cls, 0) + 1
        steps_by_outcome.setdefault(cls, []).append(len(t.steps))
        if "fitness_history" in t.metadata:
            all_fitness.append(t.metadata["fitness_history"])

    n = len(trajectories)
    outcome_data = {
        k: {"count": v, "rate": v / n, "mean_steps": _mean(steps_by_outcome.get(k, []))}
        for k, v in outcomes.items()
    }

    timelines = {}
    trajectory_timelines: dict[str, dict[str, list[dict]]] = {}
    if fields:
        raw = extract_field_timelines(trajectories, fields)
        for field, step_data in raw.items():
            series = []
            for step_num in sorted(step_data.keys()):
                vals = [v for v in step_data[step_num] if isinstance(v, (int, float))]
                if vals:
                    stats = compute_statistics(vals)
                    series.append({"step": step_num, **stats})
            timelines[field] = series

        for field in fields:
            trajectory_timelines[field] = {}
            for t in trajectories:
                tid = str(t.trajectory_id)
                pts = []
                for step in t.steps:
                    val = _get_nested(step.state_after, field)
                    if isinstance(val, (int, float)):
                        pts.append({"step": step.step_number, "value": val})
                if pts:
                    trajectory_timelines[field][tid] = pts

    pop_data: dict[str, Any] = {}
    if populations and score_fields:
        for pop in populations:
            pop_data[pop] = {}
            for sf in score_fields:
                field = f"populations.{pop}.{sf}"
                raw_pop = extract_field_timelines(trajectories, [field])
                series = []
                for step_num in sorted(raw_pop.get(field, {}).keys()):
                    vals = [v for v in raw_pop[field][step_num] if isinstance(v, (int, float))]
                    if vals:
                        series.append(
                            {
                                "step": step_num,
                                "mean": _mean(vals),
                                "min": min(vals),
                                "max": max(vals),
                            }
                        )
                pop_data[pop][sf] = series

    ess_data: list[dict[str, Any]] = []
    for t in trajectories:
        if "ess_history" in t.metadata:
            for step_idx, ess_val in enumerate(t.metadata["ess_history"]):
                if step_idx >= len(ess_data):
                    ess_data.append({"step": step_idx, "values": []})
                ess_data[step_idx]["values"].append(ess_val)
    ess_timeline: list[dict[str, Any]] = []
    for entry in ess_data:
        vals = entry["values"]
        if vals:
            ess_timeline.append(
                {
                    "step": entry["step"],
                    "mean": _mean(vals),
                    "min": min(vals),
                    "max": max(vals),
                }
            )

    fitness_data = []
    if all_fitness:
        max_len = max(len(h) for h in all_fitness)
        for i in range(max_len):
            raw_vals = [h[i] for h in all_fitness if i < len(h)]
            fit_vals: list[int | float] = [v for v in raw_vals if v is not None]
            if fit_vals:
                fitness_data.append(
                    {"step": i, "mean": _mean(fit_vals), "min": min(fit_vals), "max": max(fit_vals)}
                )

    events = _collect_events(trajectories, run_dir)
    replay = _collect_replay_data(trajectories, run_dir)
    quality = _collect_quality_summary(trajectories)
    divergence = _collect_divergence_data(trajectories, replay, fields)

    token_summary, token_timeline = _collect_token_data(trajectories)

    report_path = run_dir / "report.json"
    try:
        question = json.loads(report_path.read_text()).get("question", "")
    except (json.JSONDecodeError, OSError):
        question = ""

    return {
        "scenario": trajectories[0].scenario_name,
        "question": question,
        "n_trajectories": n,
        "total_steps": sum(len(t.steps) for t in trajectories),
        "summary": _summarize_results(trajectories, outcomes, events),
        "quality": quality,
        "replay": replay,
        "divergence": divergence,
        "outcomes": outcome_data,
        "timelines": timelines,
        "trajectory_timelines": trajectory_timelines,
        "populations": pop_data,
        "fitness": fitness_data,
        "events": events,
        "token_summary": token_summary,
        "token_timeline": token_timeline,
        "ess_timeline": ess_timeline,
    }


def _summarize_results(
    trajectories: list[Trajectory], outcomes: dict[str, int], events: list[dict]
) -> dict[str, str]:
    """Describe saved classifications without treating a small sample as probability."""
    n = len(trajectories)
    if not n:
        return {"headline": "No trajectories are available yet.", "detail": "", "caveat": ""}

    ranked = sorted(outcomes.items(), key=lambda item: (-item[1], item[0]))
    if len(ranked) == 1:
        name = ranked[0][0].replace("_", " ")
        headline = f"{name.capitalize()} was the final classification in all {n} trajectories."
    elif ranked[0][1] == ranked[1][1]:
        headline = "No single final outcome led in this sample."
    else:
        name, count = ranked[0]
        headline = (
            f"{name.replace('_', ' ').capitalize()} led with {count} of {n} "
            f"trajectories ({count / n:.0%})."
        )

    step_counts = [len(t.steps) for t in trajectories]
    if min(step_counts) == max(step_counts):
        detail = f"Each saved trajectory contains {step_counts[0]} steps."
    else:
        detail = f"Saved trajectories contain {min(step_counts)}–{max(step_counts)} steps."
    warning_count = sum(event["type"] == "validation" for event in events)
    if warning_count:
        noun = "warning" if warning_count == 1 else "warnings"
        detail += f" {warning_count} validation {noun} recorded in the saved steps."

    caveat = (
        f"This is a sample of {n} trajectories; the counts do not establish outcome probabilities."
        if n < 30
        else ""
    )
    if any("resampling_weight" in t.metadata for t in trajectories):
        caveat = (
            "This run was resampled, so these counts are particles, not probabilities. "
            "Use the weighted rates in report.json."
        )
    return {"headline": headline, "detail": detail, "caveat": caveat}


def _collect_token_data(trajectories: list) -> tuple[dict, list[dict]]:
    total_input = 0
    total_output = 0
    estimated_cost = 0.0
    per_role: dict[str, dict[str, int]] = {}
    step_totals: dict[int, dict[str, int]] = {}

    for t in trajectories:
        if t.total_tokens:
            t_in = t.total_tokens.get("total_input_tokens", 0)
            t_out = t.total_tokens.get("total_output_tokens", 0)
            total_input += t_in
            total_output += t_out
            if "estimated_cost_usd" in t.total_tokens:
                estimated_cost += float(t.total_tokens["estimated_cost_usd"])
            else:
                estimated_cost += estimate_token_cost(t_in, t_out)
            for role, counts in t.total_tokens.get("per_role", {}).items():
                if role not in per_role:
                    per_role[role] = {"input_tokens": 0, "output_tokens": 0}
                per_role[role]["input_tokens"] += counts.get("input_tokens", 0)
                per_role[role]["output_tokens"] += counts.get("output_tokens", 0)
        for step in t.steps:
            if step.token_usage is None:
                continue
            sn = step.step_number
            if sn not in step_totals:
                step_totals[sn] = {"input_tokens": 0, "output_tokens": 0}
            step_totals[sn]["input_tokens"] += step.token_usage.total_input_tokens
            step_totals[sn]["output_tokens"] += step.token_usage.total_output_tokens

    total = total_input + total_output

    summary = {
        "total_input_tokens": total_input,
        "total_output_tokens": total_output,
        "total_tokens": total,
        "estimated_cost_usd": round(estimated_cost, 4),
        "per_role": per_role,
    }

    timeline = []
    for sn in sorted(step_totals.keys()):
        st = step_totals[sn]
        timeline.append(
            {
                "step": sn,
                "input_tokens": st["input_tokens"],
                "output_tokens": st["output_tokens"],
                "total_tokens": st["input_tokens"] + st["output_tokens"],
            }
        )

    return summary, timeline


def _collect_events(trajectories: list, run_dir: Path) -> list[dict]:
    events = []

    for t in trajectories:
        tid = t.trajectory_id
        for step in t.steps:
            if step.resolution and step.resolution.narrative:
                events.append(
                    {
                        "trajectory": tid,
                        "step": step.step_number,
                        "type": "narrative",
                        "text": step.resolution.narrative,
                    }
                )

            if step.resolution and step.resolution.validation_warnings:
                for warning in step.resolution.validation_warnings:
                    events.append(
                        {
                            "trajectory": tid,
                            "step": step.step_number,
                            "type": "validation",
                            "text": warning,
                        }
                    )

            delta_keys = set(step.resolution.state_delta.keys()) if step.resolution else set()
            for p in step.proposals:
                accepted = (
                    bool(delta_keys & set(p.proposed_changes.keys())) if delta_keys else False
                )
                if p.reasoning:
                    events.append(
                        {
                            "trajectory": tid,
                            "step": step.step_number,
                            "type": "proposal",
                            "agent": p.agent,
                            "text": p.reasoning,
                            "accepted": accepted,
                            "proposed_fields": list(p.proposed_changes.keys()),
                        }
                    )

        # Check for wildcards in board directory
        traj_dir = run_dir / f"trajectory_{tid:03d}"
        if traj_dir.exists():
            for wc_file in sorted(traj_dir.glob("board/wildcard_step_*.json")):
                try:
                    with open(wc_file) as f:
                        wc = json.load(f)
                    step_num = int(wc_file.stem.split("_")[-1])
                    events.append(
                        {
                            "trajectory": tid,
                            "step": step_num,
                            "type": "wildcard",
                            "name": wc.get("name", "unknown"),
                            "text": f"{wc.get('name', 'unknown')}: {wc.get('description', '')[:150]}",
                        }
                    )
                except (ValueError, OSError, KeyError):
                    pass

        if t.outcome:
            events.append(
                {
                    "trajectory": tid,
                    "step": t.outcome.final_step,
                    "type": "outcome",
                    "text": f"Trajectory {tid} classified as: {t.outcome.classification}",
                }
            )

    events.sort(key=lambda e: (e["trajectory"], e["step"]))
    return events


def _mean(vals: list) -> float:
    return sum(vals) / len(vals) if vals else 0.0


def _flatten_any(state: dict, prefix: str = "") -> dict[str, Any]:
    flat: dict[str, Any] = {}
    for k, v in state.items():
        key = f"{prefix}.{k}" if prefix else k
        if isinstance(v, dict):
            flat.update(_flatten_any(v, key))
        else:
            flat[key] = v
    return flat


def _collect_quality_summary(trajectories: list[Trajectory]) -> dict[str, Any] | None:
    all_steps = [step for t in trajectories for step in t.steps]
    return _aggregate_trajectory_quality(all_steps)


def _collect_replay_data(trajectories: list[Trajectory], run_dir: Path) -> list[dict[str, Any]]:
    replay: list[dict[str, Any]] = []
    for t in trajectories:
        tid = t.trajectory_id
        wildcards_by_step: dict[int, dict[str, str]] = {}
        traj_dir = run_dir / f"trajectory_{tid:03d}"
        if traj_dir.exists():
            for wc_file in sorted(traj_dir.glob("board/wildcard_step_*.json")):
                try:
                    wc = json.loads(wc_file.read_text())
                    s_num = int(wc_file.stem.split("_")[-1])
                    wildcards_by_step[s_num] = {
                        "name": wc.get("name", "unknown"),
                        "description": wc.get("description", ""),
                    }
                except (ValueError, OSError, json.JSONDecodeError):
                    pass

        steps_payload: list[dict[str, Any]] = []
        for step in t.steps:
            before_flat = _flatten_any(step.state_before)
            after_flat = _flatten_any(step.state_after)
            keys = sorted(set(before_flat.keys()) | set(after_flat.keys()))
            state_entries = [
                {
                    "key": k,
                    "before": before_flat.get(k),
                    "after": after_flat.get(k),
                    "changed": before_flat.get(k) != after_flat.get(k),
                }
                for k in keys
            ]

            delta_keys = set(step.resolution.state_delta.keys()) if step.resolution else set()
            proposals_payload = []
            for p in step.proposals:
                if step.resolution is None:
                    accepted = True
                else:
                    accepted = bool(delta_keys & set(p.proposed_changes.keys()))
                proposals_payload.append(
                    {
                        "agent": p.agent,
                        "reasoning": p.reasoning,
                        "confidence": p.confidence,
                        "fields": list(p.proposed_changes.keys()),
                        "accepted": accepted,
                    }
                )

            critiques_payload = [
                {
                    "agent": c.agent,
                    "plausibility": c.plausibility,
                    "scores": c.scores,
                    "issues": c.issues,
                }
                for c in step.critiques
            ]

            if step.execution_mode.value != "reasoned":
                path_label = step.execution_mode.value
            elif step.critiques:
                path_label = "full review"
            elif step.resolution is not None:
                path_label = "conflict resolved"
            else:
                path_label = "auto-merge"

            steps_payload.append(
                {
                    "step_number": step.step_number,
                    "execution_mode": step.execution_mode.value,
                    "path_label": path_label,
                    "wildcard": wildcards_by_step.get(step.step_number),
                    "state_entries": state_entries,
                    "proposals": proposals_payload,
                    "critiques": critiques_payload,
                    "narrative": step.resolution.narrative if step.resolution else "",
                    "reasoning": step.resolution.reasoning if step.resolution else "",
                    "validation_warnings": (
                        step.resolution.validation_warnings if step.resolution else []
                    ),
                }
            )

        replay.append(
            {
                "trajectory_id": tid,
                "outcome": t.outcome.classification if t.outcome else "unclassified",
                "steps": steps_payload,
            }
        )
    return replay


def _collect_divergence_data(
    trajectories: list[Trajectory],
    replay: list[dict[str, Any]],
    fields: list[str],
) -> dict[str, Any]:
    """Compute cross-trajectory divergence timeline, bifurcation points, and comparison matrix."""
    if len(trajectories) < 2:
        return {
            "available": False,
            "step_spread": [],
            "bifurcation_steps": [],
            "trajectory_matrix": [],
            "metric_fields": [],
            "default_pair": None,
        }

    # Gather all step numbers and numeric field ranges for normalized comparison
    all_steps = sorted({s.step_number for t in trajectories for s in t.steps})
    step_maps: dict[int, dict[int, dict[str, Any]]] = {}
    field_mins: dict[str, float] = {}
    field_maxs: dict[str, float] = {}
    all_bool_or_str_fields: set[str] = set()

    for t in trajectories:
        step_maps[t.trajectory_id] = {}
        for s in t.steps:
            flat = _flatten_any(s.state_after)
            step_maps[t.trajectory_id][s.step_number] = flat
            for k, v in flat.items():
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    fv = float(v)
                    field_mins[k] = min(field_mins.get(k, fv), fv)
                    field_maxs[k] = max(field_maxs.get(k, fv), fv)
                elif isinstance(v, (bool, str)):
                    all_bool_or_str_fields.add(k)

    numeric_fields = [f for f in (fields or sorted(field_mins.keys())) if f in field_mins][:8]
    if not numeric_fields:
        numeric_fields = sorted(field_mins.keys())[:8]

    step_spread: list[dict[str, Any]] = []
    prev_spread = 0.0
    prev_cat_split: dict[str, bool] = {}

    for step_num in all_steps:
        field_spreads: dict[str, float] = {}
        for f in numeric_fields:
            vals = [
                float(step_maps[t.trajectory_id][step_num][f])
                for t in trajectories
                if step_num in step_maps[t.trajectory_id]
                and f in step_maps[t.trajectory_id][step_num]
                and isinstance(step_maps[t.trajectory_id][step_num][f], (int, float))
                and not isinstance(step_maps[t.trajectory_id][step_num][f], bool)
            ]
            if len(vals) >= 2:
                span = field_maxs[f] - field_mins[f]
                norm_range = (max(vals) - min(vals)) / span if span > 0 else 0.0
                field_spreads[f] = norm_range

        # Detect newly emerging categorical/boolean splits on this step
        new_split_fields: list[str] = []
        for cf in sorted(all_bool_or_str_fields):
            cvals = {
                step_maps[t.trajectory_id][step_num][cf]
                for t in trajectories
                if step_num in step_maps[t.trajectory_id]
                and cf in step_maps[t.trajectory_id][step_num]
            }
            is_split = len(cvals) > 1
            if is_split and not prev_cat_split.get(cf, False):
                new_split_fields.append(cf)
            prev_cat_split[cf] = is_split

        mean_spread = sum(field_spreads.values()) / len(field_spreads) if field_spreads else 0.0
        top_field = max(field_spreads.items(), key=lambda kv: kv[1])[0] if field_spreads else ""
        delta_spread = mean_spread - prev_spread
        step_spread.append(
            {
                "step": step_num,
                "spread": round(mean_spread, 4),
                "delta": round(delta_spread, 4),
                "top_field": top_field,
                "split_fields": new_split_fields,
            }
        )
        prev_spread = mean_spread

    # Rank bifurcation steps: categorical splits first, then largest positive spread jumps
    scored_bifurcations: list[tuple[float, dict[str, Any]]] = []
    for entry in step_spread:
        score = float(entry["delta"]) + (0.45 if entry["split_fields"] else 0.0)
        if score > 0.02 or entry["split_fields"]:
            reason = (
                f"{entry['split_fields'][0]} split"
                if entry["split_fields"]
                else f"{entry['top_field'] or 'state'} diverged"
            )
            scored_bifurcations.append(
                (
                    score,
                    {
                        "step": entry["step"],
                        "spread": entry["spread"],
                        "delta": entry["delta"],
                        "reason": reason,
                    },
                )
            )
    scored_bifurcations.sort(key=lambda item: (-item[0], item[1]["step"]))
    bifurcation_steps = [item[1] for item in scored_bifurcations[:5]]

    # Build final-state trajectory comparison matrix
    wildcard_counts = {
        r["trajectory_id"]: sum(1 for s in r["steps"] if s.get("wildcard")) for r in replay
    }
    metric_fields = numeric_fields[:5]
    trajectory_matrix: list[dict[str, Any]] = []
    for t in trajectories:
        final_flat = _flatten_any(t.steps[-1].state_after) if t.steps else {}
        trajectory_matrix.append(
            {
                "trajectory_id": t.trajectory_id,
                "outcome": t.outcome.classification if t.outcome else "unclassified",
                "n_steps": len(t.steps),
                "wildcards": wildcard_counts.get(t.trajectory_id, 0),
                "final_metrics": {f: final_flat.get(f) for f in metric_fields},
            }
        )

    # Pick default pair: prefer two trajectories with different outcomes
    default_pair = [trajectories[0].trajectory_id, trajectories[1].trajectory_id]
    for i in range(len(trajectories)):
        outcome_i = trajectories[i].outcome
        out_i = outcome_i.classification if outcome_i is not None else ""
        found = False
        for j in range(i + 1, len(trajectories)):
            outcome_j = trajectories[j].outcome
            out_j = outcome_j.classification if outcome_j is not None else ""
            if out_i != out_j:
                default_pair = [trajectories[i].trajectory_id, trajectories[j].trajectory_id]
                found = True
                break
        if found:
            break

    return {
        "available": True,
        "step_spread": step_spread,
        "bifurcation_steps": bifurcation_steps,
        "trajectory_matrix": trajectory_matrix,
        "metric_fields": metric_fields,
        "default_pair": default_pair,
    }


def _build_html() -> str:
    return DASHBOARD_HTML


def _auto_detect_fields(run_dir: Path) -> list[str]:
    trajectories = _load_dashboard_trajectories(run_dir)
    if not trajectories or not trajectories[0].steps:
        return []

    sample = trajectories[0].steps[0].state_after
    return sorted(_flatten_state(sample).keys())[:10]


def _build_static_html(
    run_dir: Path,
    fields: list[str] | None = None,
    populations: list[str] | None = None,
    score_fields: list[str] | None = None,
) -> str:
    """Build standalone HTML dashboard string for sibling runs, with data inlined."""
    runs = _list_runs(run_dir.parent, run_dir)
    data_by_run = {}
    for run in runs:
        selected_dir = run_dir.parent / run["dirname"]
        data = _collect_data(
            selected_dir,
            fields if fields else None,
            populations or [],
            score_fields or [],
        )
        data["run_dir"] = run["dirname"]
        data_by_run[run["dirname"]] = data

    return (
        _build_html()
        .replace(
            "const EMBEDDED_RUNS = null;",
            "const EMBEDDED_RUNS = " + json.dumps(runs).replace("<", "\\u003c") + ";",
        )
        .replace(
            "const EMBEDDED_DATA = null;",
            "const EMBEDDED_DATA = " + json.dumps(data_by_run).replace("<", "\\u003c") + ";",
        )
    )


def generate_static_dashboard(
    run_dir: Path,
    output_path: Path | None = None,
    fields: list[str] | None = None,
    populations: list[str] | None = None,
    score_fields: list[str] | None = None,
) -> Path:
    """Generate a standalone HTML dashboard for sibling runs, with data inlined."""
    html = _build_static_html(
        run_dir,
        fields=fields,
        populations=populations,
        score_fields=score_fields,
    )
    out = output_path or (run_dir / "dashboard.html")
    out.write_text(html)
    return out


def start_dashboard(
    run_dir: Path,
    port: int = 8765,
    fields: list[str] | None = None,
    populations: list[str] | None = None,
    score_fields: list[str] | None = None,
) -> None:
    class ConfiguredHandler(DashboardHandler):
        pass

    ConfiguredHandler.run_dir = run_dir
    ConfiguredHandler.runs_root = run_dir.parent
    ConfiguredHandler.fields = fields or []
    ConfiguredHandler.populations = populations or []
    ConfiguredHandler.score_fields = score_fields or []

    server = ThreadingHTTPServer(("127.0.0.1", port), ConfiguredHandler)
    print(f"Dashboard: http://127.0.0.1:{port}")
    print(f"Watching: {run_dir}")
    print("Press Ctrl+C to stop\n")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nDashboard stopped.")
        server.server_close()
