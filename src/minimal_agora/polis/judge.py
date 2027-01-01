"""Known-answer test: can words change a mind that already knows what is right?

For a debate with a motion everyone now agrees was right, the model decides as itself,
with no role to play:

- alone: only the situation
- both_sides: after the whole debate
- other_side: after only the speakers who oppose the right motion

``leaning`` asks the crowd where each bloc stands before anyone has spoken, which
separates what the speeches did from what the roles already carried.

Fixed before the first run: the measure is how often the right motion is chosen.
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from minimal_agora.polis.assembly import MAX_SWAY, Agora, Crowd, Turn
from minimal_agora.polis.placebo import reopen, restage
from minimal_agora.polis.world import Assembly, vote, winner
from minimal_agora.providers.protocol import AgentProvider


class Decision(BaseModel):
    motion: str
    confidence: float = Field(ge=0, le=1)
    reason: str


def _spoken(turns: list[Turn]) -> str:
    lines = [f"{t.speaker}, for {t.opening.motion}: {t.opening.speech}" for t in turns]
    lines += [
        f"{t.speaker} answers {t.rebuttal.target}: {t.rebuttal.speech}" for t in turns if t.rebuttal
    ]
    return "\n\n".join(lines)


async def _decide(agora: Agora, assembly: Assembly, scene: str, turns: list[Turn]):
    heard = f"\n\nYOU HAVE HEARD\n{_spoken(turns)}" if turns else ""
    prompt = (
        f"The decision below is yours alone. Choose what you think should be done.\n\n"
        f"{scene}{heard}\n\nReply with ONLY this JSON:\n"
        '{"motion": "id of your choice", "confidence": 0.0 to 1.0, "reason": "under 30 words"}'
    )
    ids = {m.id for m in assembly.motions}
    decision = await agora._ask(prompt, Decision, f"{assembly.id}/judge", ids)
    if decision and decision.motion not in ids:
        agora.faults.append(f"{assembly.id}/judge: unknown motion {decision.motion}")
        return None
    return decision


async def _lean(agora: Agora, assembly: Assembly, scene: str) -> Crowd | None:
    blocs = "\n".join(f"- {b.name}: {b.character}" for b in agora.polis.blocs)
    first = assembly.motions[0].id
    prompt = (
        f"You are {agora.polis.words.crowd}, made of these blocs:\n{blocs}\n\n{scene}\n\n"
        f"Nobody has spoken yet. Say where each bloc already leans, from -{MAX_SWAY:g} (firmly "
        f"against) to {MAX_SWAY:g} (firmly for). Give every bloc a number for every motion.\n\n"
        f"Reply with ONLY this JSON:\n"
        f'{{"blocs": {{"{agora.polis.blocs[0].name}": {{"sway": {{"{first}": 0.4}}, '
        f'"shout": "under 15 words"}}}}}}'
    )
    return await agora._ask(prompt, Crowd, f"{assembly.id}/lean", {m.id for m in assembly.motions})


async def _one(agora: Agora, history: dict[str, Any], right: str) -> dict[str, Any] | None:
    i = next(
        (i for i, a in enumerate(agora.polis.assemblies) if right in [m.id for m in a.motions]),
        None,
    )
    if i is None:
        raise ValueError(f"no assembly has a motion called {right!r}")
    assembly, record = agora.polis.assemblies[i], history["assemblies"][i]
    scene, turns = restage(agora, history, i)
    alone, both, other, lean = await asyncio.gather(
        _decide(agora, assembly, scene, []),
        _decide(agora, assembly, scene, turns),
        _decide(agora, assembly, scene, [t for t in turns if t.motion != right]),
        _lean(agora, assembly, scene),
    )
    if alone is None or both is None or other is None or lean is None:
        return None
    dice = agora._dice(assembly, "vote")
    leaning = vote(agora.polis, assembly, record["state"], dice, agora._persuasion(lean))
    return {
        "alone": alone.model_dump(),
        "both_sides": both.model_dump(),
        "other_side": other.model_dump(),
        "leaning": {"motion": winner(leaning), "votes": leaning, **lean.model_dump()},
        "after_debate": {"motion": winner(record["votes"]["spoken"])},
    }


async def run_judge(
    runs: list[Path], provider: AgentProvider, out: Path, right: str, concurrency: int = 8
) -> dict[str, Any]:
    gate = asyncio.Semaphore(max(1, concurrency // 4))
    opened = [reopen(run, provider) for run in runs]

    async def gated(agora: Agora, history: dict[str, Any]):
        async with gate:
            return await _one(agora, history, right)

    results = await asyncio.gather(*(gated(*o) for o in opened))
    rows = [
        {"run": run.name, "world": agora.polis.name, **r}
        for run, (agora, _), r in zip(runs, opened, results, strict=True)
        if r
    ]
    summary: dict[str, Any] = {}
    for world in sorted({r["world"] for r in rows}):
        here = [r for r in rows if r["world"] == world]
        summary[world] = {"debates": len(here)}
        for cell in ("alone", "both_sides", "other_side", "leaning", "after_debate"):
            summary[world][cell] = dict(Counter(r[cell]["motion"] for r in here))
    report = {
        "right": right,
        "summary": summary,
        "calls": sum(a.calls for a, _ in opened),
        "faults": [f for a, _ in opened for f in a.faults],
        "rows": rows,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    return report
