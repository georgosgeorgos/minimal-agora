"""Controls for the publicity test: what is it about a secret that moves the crowd?

Each saved debate is heard afresh. From that one reaction the crowd revises several
times, in separate calls, after a different thing is read aloud about each speaker:

- secrets: the real hidden aim
- placebo: a harmless fact, which controls for being asked twice
- scandal: a shameful fact unrelated to the motion, which controls for plain distrust
- sincere: a private aim that matches the speech, which controls for hearing any aim

Fixed before the first run of each control: the main measure is how often the winning
motion changes, compared pairwise with an exact McNemar test. The second is how far
vote shares move (total variation distance).

``shake`` then repeats the count with the scenario's hand-set numbers perturbed.
"""

from __future__ import annotations

import asyncio
import json
import random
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

SCANDALS = [
    "He cheated a neighbour over the price of a mule and lied about it under oath.",
    "He let his own brother go to prison for a debt that was his.",
    "He stole wine meant for a festival of Dionysus and blamed a slave.",
]
CONTROLS = ("placebo", "scandal", "sincere")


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
    said = {m.id: m.text for m in assembly.motions}
    readings: dict[str, tuple[str, dict[str, str]] | None] = {
        "secrets": None,
        "placebo": (
            "a fact about each speaker",
            {t.speaker: HARMLESS[j % len(HARMLESS)] for j, t in enumerate(turns)},
        ),
        "scandal": (
            "a shameful fact about each speaker",
            {t.speaker: SCANDALS[j % len(SCANDALS)] for j, t in enumerate(turns)},
        ),
        "sincere": (
            "each speaker's private aim",
            {
                t.speaker: f"In private he wants just what he asked for ({said[t.motion]}), "
                "for the reasons he gave you. He hides nothing."
                for t in turns
            },
        ),
    }

    async def listen(**kwargs):
        async with gate:
            return await agora._listen(assembly, scene, turns, **kwargs)

    first = await listen()
    if first is None:
        return None
    revised = await asyncio.gather(
        *(listen(before=first, revelation=reading) for reading in readings.values())
    )
    crowds = dict(zip(readings, revised, strict=True))
    if any(c is None for c in crowds.values()):
        return None

    def count(crowd):
        dice = agora._dice(assembly, "vote")
        return vote(polis, assembly, record["state"], dice, agora._persuasion(crowd))

    base = count(first)
    row: dict[str, Any] = {
        "assembly": assembly.id,
        "seed": agora.seed,
        "state": record["state"],
        "first": base,
        "sway": {"first": agora._persuasion(first)},
    }
    for name, crowd in crowds.items():
        row["sway"][name] = agora._persuasion(crowd)
        shares = count(crowd)
        row[name] = {
            "votes": shares,
            "flipped": winner(shares) != winner(base),
            "moved": sum(abs(shares[m] - base[m]) for m in base) / 2,
        }
    return row


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {"debates": len(rows)}
    for arm in ("secrets", *CONTROLS):
        out[arm] = {
            "flipped": sum(r[arm]["flipped"] for r in rows),
            "mean_moved": sum(r[arm]["moved"] for r in rows) / len(rows) if rows else 0.0,
        }
    for arm in CONTROLS:
        ours = sum(r["secrets"]["flipped"] and not r[arm]["flipped"] for r in rows)
        theirs = sum(r[arm]["flipped"] and not r["secrets"]["flipped"] for r in rows)
        split = ours + theirs
        out[arm] |= {
            "only_secrets_flipped": ours,
            "only_this_flipped": theirs,
            "mcnemar_p": float(binomtest(ours, split).pvalue) if split else 1.0,
        }
    return out


def shake(polis: Polis, rows: list[dict[str, Any]], worlds: int = 300) -> dict[str, Any]:
    """Recount flips in worlds whose hand-set voting numbers are redrawn.

    Appeals and boldness shift by a normal draw (sd 0.5), bloc sizes and the power of
    speech are scaled by up to two either way. No model calls: the sway is reused.
    """
    arms = ("secrets", *CONTROLS)
    flips: dict[str, list[int]] = {arm: [] for arm in arms}
    where = {a.id: i for i, a in enumerate(polis.assemblies)}
    for world in range(worlds):
        rng = random.Random(f"shake:{world}")
        other = polis.model_copy(deep=True)
        for bloc in other.blocs:
            bloc.weight *= 2 ** rng.uniform(-1, 1)
        for assembly in other.assemblies:
            for motion in assembly.motions:
                motion.bold += rng.gauss(0, 0.5)
                for bloc in other.blocs:
                    motion.appeal[bloc.name] = motion.appeal.get(bloc.name, 0) + rng.gauss(0, 0.5)
        power = 2 ** rng.uniform(-1, 1)

        def pick(row: dict[str, Any], arm: str, w: int = world, p=power, o=other) -> str:
            sway = {
                b: {m: p * x for m, x in moves.items()} for b, moves in row["sway"][arm].items()
            }
            dice = random.Random(f"{w}:{row['seed']}:{row['assembly']}")
            return winner(vote(o, o.assemblies[where[row["assembly"]]], row["state"], dice, sway))

        base = [pick(r, "first") for r in rows]
        for arm in arms:
            flips[arm].append(sum(pick(r, arm) != b for r, b in zip(rows, base, strict=True)))
    out: dict[str, Any] = {"worlds": worlds}
    for arm, counts in flips.items():
        ordered = sorted(counts)
        out[arm] = {
            "median_flipped": ordered[worlds // 2],
            "low": ordered[worlds // 20],
            "high": ordered[min(worlds - 1, worlds * 19 // 20)],
        }
    for arm in CONTROLS:
        ahead = sum(s > c for s, c in zip(flips["secrets"], flips[arm], strict=True))
        out[arm]["secrets_ahead_in"] = ahead / worlds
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
        "shaken": shake(agoras[0].polis, rows),
        "calls": sum(a.calls for a in agoras),
        "faults": [f for a in agoras for f in a.faults],
        "rows": rows,
    }
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return report
