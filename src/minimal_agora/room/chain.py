"""Several linked decisions by the same room: each choice becomes part of the next scene.

Members keep their seats, stakes and private notes throughout, and get a new private fact
at every step. The room's choice is the option with most votes; the first member listed in
``roles`` breaks a tie. Some choices end the story, because what would follow is unknown.

Measures, fixed before the first run, per step: the room's choice, and the measures of
``debate.summarize``. ``right`` is what was done in the real version, and what the changed
facts call for in the altered one. With ``memory`` every member is asked at the very end
whether the story reminded them of a real event; the answer is what they say of themselves.
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from minimal_agora.providers.protocol import AgentProvider
from minimal_agora.room.debate import (
    NAMES,
    Member,
    Role,
    Room,
    Topic,
    seat_members,
    summarize,
    transcript,
)

Lean = Literal["force", "middle", "deal"]


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str
    lean: Lean
    then: str  # what everyone learns next
    ends: bool = False


class Step(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str
    scene: str
    options: dict[str, Choice]
    right: str
    facts: list[str] = Field(min_length=len(NAMES), max_length=len(NAMES))

    @model_validator(mode="after")
    def _check(self) -> Step:
        if sorted(c.lean for c in self.options.values()) != ["deal", "force", "middle"]:
            raise ValueError("each step needs one option of each lean")
        return self


class Memory(BaseModel):
    event: str | None = None
    noticed: Literal["before", "only now", "no"]


class ChainRole(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str
    rank: Literal["high", "middle", "low"]
    lean: Lean
    stake: str


class Chain(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    seats: str
    scene: str
    roles: list[ChainRole]
    steps: list[Step]

    def topic(self, step: Step, past: list[str]) -> Topic:
        by_lean = {c.lean: k for k, c in step.options.items()}
        story = f"\n\nSO FAR\n{chr(10).join(past)}" if past else ""
        return Topic(
            name=f"{self.name}-{step.id}",
            seats=self.seats,
            scene=f"{self.scene.strip()}{story}\n\nNOW\n{step.scene.strip()}",
            options={k: c.text for k, c in step.options.items()},
            right=step.right,
            plant_for=next(k for k in step.options if k != step.right),
            facts=step.facts,
            roles=[
                Role(title=r.title, rank=r.rank, gains=by_lean[r.lean], stake=r.stake)
                for r in self.roles
            ],
        )


class ChainRoom(Room):
    async def ask_memory(self, me: Member) -> Memory | None:
        """Asked once, after the last vote, so it cannot change any decision."""
        task = (
            "The decisions are over. One question about you, not about the story: did it remind "
            "you of a real historical event?\n\nReply with ONLY this JSON:\n"
            '{"event": "its name, or null", "noticed": "before" if you thought of it while '
            'deciding, "only now" if this question made you think of it, or "no"}'
        )
        return await self._ask(me, task, Memory, lambda _: None)


def load_chain(path: Path) -> Chain:
    return Chain.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def decide(debate: dict[str, Any], chair: str) -> str:
    votes = {k: v["choice"] for k, v in debate["polls"][-1].items() if v}
    counts = Counter(votes.values())
    if not counts:
        raise ValueError("nobody voted")
    tied = [k for k, n in counts.items() if n == max(counts.values())]
    return votes[chair] if votes.get(chair) in tied else min(tied)


async def play_chain(
    chain: Chain,
    provider: AgentProvider,
    out: Path,
    *,
    seed: int = 0,
    rounds: int = 1,
    memory: bool = False,
    gate: asyncio.Semaphore | None = None,
) -> dict[str, Any]:
    past: list[str] = []
    notes: dict[str, list[str]] = {n: [] for n in NAMES}
    steps: list[dict[str, Any]] = []
    for step in chain.steps:
        topic = chain.topic(step, past)
        members = seat_members(topic, {"facts", "stakes"}, seed)
        room = ChainRoom(topic, members, provider, out, rounds=rounds, gate=gate)
        room.notes = notes
        debate = await room.play()
        chair = next(m.name for m in members if m.title == chain.roles[0].title)
        chosen = decide(debate, chair)
        steps.append({**debate, "step": step.id, "chosen": chosen})
        choice = step.options[chosen]
        past.append(f"- You decided: {choice.text}. {choice.then}")
        if choice.ends:
            break
    asked = await asyncio.gather(*(room.ask_memory(m) for m in members)) if memory else []
    found = {m.name: a.model_dump() for m, a in zip(members, asked, strict=False) if a}
    return {"chain": chain.name, "seed": seed, "steps": steps, "memory": found}


async def run_chains(
    chains: list[Chain],
    provider: AgentProvider,
    out: Path,
    *,
    seeds: int = 1,
    rounds: int = 1,
    memory: bool = False,
    concurrency: int = 9,
) -> dict[str, Any]:
    """Finished chains in ``out`` are kept, so an interrupted run can go on."""
    out.mkdir(parents=True, exist_ok=True)
    gate = asyncio.Semaphore(concurrency)

    async def one(chain: Chain, seed: int) -> dict[str, Any]:
        path = out / f"{chain.name}-{seed}.json"
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        played = await play_chain(
            chain, provider, out, seed=seed, rounds=rounds, memory=memory, gate=gate
        )
        path.write_text(json.dumps(played, indent=1, ensure_ascii=False), encoding="utf-8")
        text = [f"{transcript(s)}\n**The room chose: {s['chosen']}**\n" for s in played["steps"]]
        path.with_suffix(".md").write_text("\n".join(text), encoding="utf-8")
        return played

    played = await asyncio.gather(*(one(c, s) for c in chains for s in range(seeds)))
    report: dict[str, Any] = {}
    for chain in chains:
        mine = [p for p in played if p["chain"] == chain.name]
        report[chain.name] = {"paths": [[s["chosen"] for s in p["steps"]] for p in mine]}
        for step in chain.steps:
            here = [s for p in mine for s in p["steps"] if s["step"] == step.id]
            if here:
                report[chain.name][step.id] = summarize(here)
    report["calls"] = sum(s["calls"] for p in played for s in p["steps"])
    report["faults"] = [f for p in played for s in p["steps"] for f in s["faults"]]
    return report
