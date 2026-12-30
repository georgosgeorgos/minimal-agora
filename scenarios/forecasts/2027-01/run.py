"""Record predictions: one model call, and the simulation without and with scheduled events.

Usage: uv run python scenarios/forecasts/2027-01/run.py <work_dir> [max_usd]
"""

import asyncio
import json
import logging
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import structlog

from minimal_agora.baseline import single_model_distribution
from minimal_agora.loop import CostBudgetTracker
from minimal_agora.runner import run_batch
from minimal_agora.scenario import load_scenario


async def arm(scenario, path, budget):
    trajectories = await run_batch(scenario, path, 3, 300, seed=42, budget=budget)
    counts = Counter(t.outcome.classification for t in trajectories)
    return {
        "counts": dict(counts),
        "steps": [len(t.steps) for t in trajectories],
        "quality": [t.metadata.get("quality") for t in trajectories],
    }


def _clean(case) -> bool:
    """A recorded case is kept only if no agent call failed in either arm."""
    if not case:
        return False
    arms = (case["simulation_plain"], case["simulation_events"])
    return all(q["dropped_proposals"] == 0 for arm_ in arms for q in arm_["quality"])


def main() -> None:
    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.CRITICAL))
    here, work = Path(__file__).parent, Path(sys.argv[1])
    budget = CostBudgetTracker(max_cost_usd=float(sys.argv[2]) if len(sys.argv) > 2 else 23.0)
    out = here / "predictions.json"
    results = json.loads(out.read_text()) if out.exists() else {"cases": {}}
    spent_before = results.get("simulation_spend_usd", 0.0)
    for path in sorted(here.glob("forecast-*.yaml")):
        scenario = load_scenario(path)
        if _clean(results["cases"].get(path.stem)):
            continue
        guesses = [single_model_distribution(scenario, work / "baseline") for _ in range(3)]
        guesses = [g for g in guesses if g]
        case = {
            "question": scenario.outcome.question,
            "single_model": {
                k: round(sum(g[k] for g in guesses) / len(guesses), 3) for k in guesses[0]
            },
        }
        plain = scenario.model_copy(update={"wildcards_enabled": False})
        case["simulation_plain"] = asyncio.run(arm(plain, work / path.stem / "plain", budget))
        case["simulation_events"] = asyncio.run(arm(scenario, work / path.stem / "events", budget))
        results["cases"][path.stem] = case
        results["recorded_at"] = datetime.now(UTC).isoformat(timespec="seconds")
        results["simulation_spend_usd"] = round(spent_before + budget.to_dict()["spent_usd"], 2)
        out.write_text(json.dumps(results, indent=2) + "\n")
        print(
            path.stem,
            json.dumps(case["single_model"]),
            case["simulation_plain"]["counts"],
            case["simulation_events"]["counts"],
            results["simulation_spend_usd"],
            flush=True,
        )


if __name__ == "__main__":
    main()
