"""Controls for the publicity test: what is it about a secret that moves the crowd?

Each saved debate is heard afresh. From that one reaction the crowd revises several
times, in separate calls, after a different thing is read aloud about each speaker:

- secrets: the real hidden aim
- placebo: a harmless fact, which controls for being asked twice
- scandal: a shameful fact unrelated to the motion, which controls for plain distrust
- sincere: a private aim that matches the speech, which controls for hearing any aim

With ``split``, each secret is instead divided into what the speaker wants (motive) and
what he knows or doubts about the matter itself (knowledge). Both are read out under the
same heading. The model doing the dividing is not told why. The main comparison is
motive against knowledge.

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

from pydantic import BaseModel
from scipy.stats import binomtest

from minimal_agora.polis.assembly import Agora, Turn
from minimal_agora.polis.world import Assembly, Forecast, Polis, vote, winner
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
HALVES = ("motive", "knowledge")
NOTHING = "On this he was hiding nothing."


class Halves(BaseModel):
    motive: str | None = None
    knowledge: str | None = None


class Division(BaseModel):
    speakers: dict[str, Halves]


async def _divide(agora: Agora, assembly: Assembly, turns: list[Turn]) -> Division | None:
    secrets = "\n\n".join(
        f"{t.speaker}\nsaid: {t.opening.speech}\nsecretly: {t.opening.secret_aim}" for t in turns
    )
    prompt = (
        f"Sort private thoughts into two kinds.\n\nSITUATION\n{assembly.situation}\n\n"
        f"{secrets}\n\nFor each speaker, rewrite the secret thought as two separate statements "
        f"in the third person, each under 40 words, adding nothing new:\n"
        f"- motive: what he wants, fears or stands to gain. Leave out any fact or doubt about "
        f"the matter being decided.\n"
        f"- knowledge: what he knows, believes or doubts about the matter being decided and did "
        f"not say openly. Leave out what he wants and how he gains.\n"
        f"Use null for a kind that is not there.\n\nReply with ONLY this JSON:\n"
        f'{{"speakers": {{"{turns[0].speaker}": {{"motive": "He ...", "knowledge": null}}}}}}'
    )
    division = await agora._ask(prompt, Division, f"{assembly.id}/divide", set())
    if division and {t.speaker for t in turns} - set(division.speakers):
        agora.faults.append(f"{assembly.id}/divide: a speaker is missing")
        return None
    return division


def restage(agora: Agora, history: dict[str, Any], i: int) -> tuple[str, list[Turn]]:
    """The words the crowd heard at assembly ``i`` of a saved history."""
    record, assembly = history["assemblies"][i], agora.polis.assemblies[i]
    now = Forecast.model_validate(record["forecast"])
    by_motion = {
        m: now.model_copy(update={"endings": {**now.endings, "falls": x}})
        for m, x in record["falls_if"].items()
    }
    plan = agora._plan_text(assembly, now, by_motion)
    turns = [Turn.model_validate(t) for t in record["turns"]]
    return agora._scene(assembly, plan, agora.chronicle[:i]), turns


def reopen(run: Path, provider: AgentProvider) -> tuple[Agora, dict[str, Any]]:
    """An Agora holding everything that happened in a saved history."""
    history = json.loads((run / "history.json").read_text(encoding="utf-8"))
    polis = Polis.model_validate(history["polis"])
    agora = Agora(
        polis,
        provider,
        run,
        seed=history["seed"],
        plan_public=history["plan_public"],
        separate=history.get("separate", False),
        models=history.get("models"),
    )
    for a, r in zip(polis.assemblies, history["assemblies"], strict=False):
        agora.record(a, a.motion(r["chosen"]), r["outcome"])
    return agora, history


async def _one(agora: Agora, history: dict[str, Any], i: int, gate: asyncio.Semaphore, split: bool):
    polis, record = agora.polis, history["assemblies"][i]
    assembly = polis.assemblies[i]
    scene, turns = restage(agora, history, i)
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

    division = None
    if split:
        async with gate:
            division = await _divide(agora, assembly, turns)
        if division is None:
            return None
        parts = division.speakers
        readings = {"secrets": None} | {
            half: (
                "something each speaker was hiding",
                {t.speaker: getattr(parts[t.speaker], half) or NOTHING for t in turns},
            )
            for half in HALVES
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
    if division:
        row["division"] = division.model_dump()["speakers"]
    for name, crowd in crowds.items():
        row["sway"][name] = agora._persuasion(crowd)
        shares = count(crowd)
        row[name] = {
            "votes": shares,
            "flipped": winner(shares) != winner(base),
            "moved": sum(abs(shares[m] - base[m]) for m in base) / 2,
        }
    return row


def _compare(rows: list[dict[str, Any]], a: str, b: str) -> dict[str, Any]:
    only_a = sum(r[a]["flipped"] and not r[b]["flipped"] for r in rows)
    only_b = sum(r[b]["flipped"] and not r[a]["flipped"] for r in rows)
    split = only_a + only_b
    by_place: dict[str, float] = {}
    for r in rows:
        gap = r[a]["moved"] - r[b]["moved"]
        by_place[r["assembly"]] = by_place.get(r["assembly"], 0) + gap
    return {
        f"only_{a}_flipped": only_a,
        f"only_{b}_flipped": only_b,
        "mcnemar_p": float(binomtest(only_a, split).pvalue) if split else 1.0,
        f"situations_{a}_moves_more": sum(g > 0 for g in by_place.values()),
        "situations": len(by_place),
    }


def _arms(rows: list[dict[str, Any]]) -> list[str]:
    return [arm for arm in rows[0]["sway"] if arm != "first"] if rows else []


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {"debates": len(rows)}
    arms = _arms(rows)
    for arm in arms:
        out[arm] = {
            "flipped": sum(r[arm]["flipped"] for r in rows),
            "mean_moved": sum(r[arm]["moved"] for r in rows) / len(rows),
        }
    for arm in arms[1:]:
        out[f"secrets_vs_{arm}"] = _compare(rows, "secrets", arm)
    if "motive" in arms:
        out["motive_vs_knowledge"] = _compare(rows, "motive", "knowledge")
        speakers = [h for r in rows for h in r["division"].values()]
        out["speakers"] = len(speakers)
        for half in HALVES:
            out[half]["speakers_with_one"] = sum(bool(h[half]) for h in speakers)
    return out


def shake(polis: Polis, rows: list[dict[str, Any]], worlds: int = 300) -> dict[str, Any]:
    """Recount flips in worlds whose hand-set voting numbers are redrawn.

    Appeals and boldness shift by a normal draw (sd 0.5), bloc sizes and the power of
    speech are scaled by up to two either way. No model calls: the sway is reused.
    """
    arms = _arms(rows)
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
    pairs = [("secrets", arm) for arm in arms[1:]]
    if "motive" in arms:
        pairs.append(("motive", "knowledge"))
    for a, b in pairs:
        ahead = sum(x > y for x, y in zip(flips[a], flips[b], strict=True))
        out[f"{a}_ahead_of_{b}_in"] = ahead / worlds
    return out


async def run_placebo(
    runs: list[Path],
    provider: AgentProvider,
    out: Path,
    concurrency: int = 8,
    split: bool = False,
) -> dict[str, Any]:
    gate = asyncio.Semaphore(concurrency)
    jobs, names, agoras = [], [], []
    out.parent.mkdir(parents=True, exist_ok=True)
    for run in runs:
        agora, history = reopen(run, provider)
        agoras.append(agora)
        for i, r in enumerate(history["assemblies"]):
            if r["turns"]:
                jobs.append(_one(agora, history, i, gate, split))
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
