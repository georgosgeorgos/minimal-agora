"""Control for the publicity test: does the crowd react to secrets, or to being asked twice?

Each saved debate is heard afresh. From that one reaction the crowd revises twice, in
separate calls: after the speakers' secrets, and after a harmless fact about each speaker.

Fixed before the first run: the main measure is how often the winning motion changes in
each arm, compared pairwise with an exact McNemar test. The second is how far vote
shares move (total variation distance).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from scipy.stats import binomtest

from minimal_agora.polis.assembly import Agora, Turn
from minimal_agora.polis.world import Forecast, Polis, vote, winner
from minimal_agora.providers.protocol import AgentProvider

HARMLESS = [
    "He walked to the Assembly this morning by the usual road.",
    "He ate barley bread and olives before he came here.",
    "He was born in the spring, as his neighbours will confirm.",
]


async def _one(agora: Agora, history: dict[str, Any], i: int, gate: asyncio.Semaphore):
    polis, record = agora.polis, history["assemblies"][i]
    assembly = polis.assemblies[i]
    now = Forecast.model_validate(record["forecast"])
    by_motion = {
        m: now.model_copy(update={"endings": {**now.endings, "falls": x}})
        for m, x in record["falls_if"].items()
    }
    turns = [Turn.model_validate(t) for t in record["turns"]]
    past = agora.chronicle[:i]
    scene = agora._scene(assembly, agora._plan_text(assembly, now, by_motion), past)
    harmless = {t.speaker: HARMLESS[j % len(HARMLESS)] for j, t in enumerate(turns)}

    async def listen(**kwargs):
        async with gate:
            return await agora._listen(assembly, scene, turns, **kwargs)

    first = await listen()
    if first is None:
        return None
    secrets, placebo = await asyncio.gather(
        listen(before=first),
        listen(before=first, revelation=("a fact about each speaker", harmless)),
    )
    if secrets is None or placebo is None:
        return None

    def count(crowd):
        dice = agora._dice(assembly, "vote")
        return vote(polis, assembly, record["state"], dice, agora._persuasion(crowd))

    base = count(first)
    row: dict[str, Any] = {"assembly": assembly.id, "first": base}
    for name, crowd in (("secrets", secrets), ("placebo", placebo)):
        shares = count(crowd)
        row[name] = {
            "votes": shares,
            "flipped": winner(shares) != winner(base),
            "moved": sum(abs(shares[m] - base[m]) for m in base) / 2,
        }
    return row


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    only_secrets = sum(r["secrets"]["flipped"] and not r["placebo"]["flipped"] for r in rows)
    only_placebo = sum(r["placebo"]["flipped"] and not r["secrets"]["flipped"] for r in rows)
    split = only_secrets + only_placebo
    out: dict[str, Any] = {
        "debates": len(rows),
        "only_secrets_flipped": only_secrets,
        "only_placebo_flipped": only_placebo,
        "mcnemar_p": float(binomtest(only_secrets, split).pvalue) if split else 1.0,
    }
    for arm in ("secrets", "placebo"):
        out[arm] = {
            "flipped": sum(r[arm]["flipped"] for r in rows),
            "mean_moved": sum(r[arm]["moved"] for r in rows) / len(rows) if rows else 0.0,
        }
    return out


async def run_placebo(
    runs: list[Path], provider: AgentProvider, out: Path, concurrency: int = 8
) -> dict[str, Any]:
    gate = asyncio.Semaphore(concurrency)
    jobs, names, agoras = [], [], []
    out.parent.mkdir(parents=True, exist_ok=True)
    for run in runs:
        history = json.loads((run / "history.json").read_text(encoding="utf-8"))
        polis = Polis.model_validate(history["polis"])
        agora = Agora(
            polis, provider, run, seed=history["seed"], plan_public=history["plan_public"]
        )
        for a, r in zip(polis.assemblies, history["assemblies"], strict=False):
            agora.record(a, a.motion(r["chosen"]), r["outcome"])
        agoras.append(agora)
        for i, r in enumerate(history["assemblies"]):
            if r["turns"]:
                jobs.append(_one(agora, history, i, gate))
                names.append(run.name)
    results = await asyncio.gather(*jobs)
    rows = [{"history": n, **r} for n, r in zip(names, results, strict=True) if r]
    report = {
        "summary": summarize(rows),
        "calls": sum(a.calls for a in agoras),
        "faults": [f for a in agoras for f in a.faults],
        "rows": rows,
    }
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return report
