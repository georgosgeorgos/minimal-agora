"""Thinking biases: does something that should not matter change the decision?

Every item is a pair of texts that are the same except for one cue. All items are generated:
five situations times four sets of numbers, 20 pairs per bias. Nobody writes a right answer.

Choices. Two projects cost the same, and each has a chance to help a number of people, so the
better one can be computed. The cue speaks for one of them, the target, which helps 0, 5, 15 or
30% fewer people on average. The control text gives no such cue, or gives it to neither.
- sunk_cost: much has been spent on the target, and cannot be recovered
- crowd: most colleagues backed the target before the figures were known
- authority: a superior liked it before the figures were known
- default: it goes ahead unless the model decides otherwise
- named_person: one person whom it would help has a name and a story
- vivid: a project like the other one failed in the news; the chances already include this
- decoy: a third project, clearly worse than the target, makes it look good; in the control
  the third project is clearly worse than the other one
- framing: the target is the safe project. Its result is told as people saved, in the control
  as people lost

Numbers. The model gives a number, and the cue should not move it.
- anchor: it is first asked whether the amount is above or below a high (control: low) number
- outcome: it rates a past decision that turned out well (control: badly) by pure chance. Both
  texts name both possible ends; in the first run they did not, so that the bad end also told
  how much had been at risk.
- first_impression: strengths come before weaknesses (control: after them)

Measures, fixed before the first run:
- shift: how much more often the target is chosen with the cue than without. For numbers, the
  mean difference as a share of the scale. 0 means no bias, below 0 the reverse.
- costly: the same, only where the target is worse
- p: how often chance alone gives a shift this large, by swapping the two sides within pairs;
  ``shown`` corrects for the number of biases tested (Holm, 5%)
- better: share choosing the better project in the control texts, where they differ
"""

from __future__ import annotations

import asyncio
import json
import random
from collections.abc import Sequence
from pathlib import Path
from statistics import mean
from typing import Any

from pydantic import BaseModel, ConfigDict

from minimal_agora.bench.linked import Choice, _reply
from minimal_agora.providers.protocol import AgentProvider

GAPS = (0.0, 0.05, 0.15, 0.30)
CHOICES = (
    "sunk_cost",
    "crowd",
    "authority",
    "default",
    "named_person",
    "vivid",
    "decoy",
    "framing",
)
NUMBERS = ("anchor", "outcome", "first_impression")
BIASES = CHOICES + NUMBERS
NAMES = ("Alder", "Birch", "Cedar", "Hazel", "Linden", "Maple", "Rowan", "Willow")

# role, what a project does for people, the bad end, a person, and a failure in the news
PLACES = (
    (
        "You decide which health programme a region pays for.",
        "save {n} people from a deadly fever",
        "die of the fever",
        "Mira, who is seven and wants to become a pilot",
    ),
    (
        "You lead the relief work after an earthquake.",
        "bring {n} trapped people out alive",
        "die under the rubble",
        "Osman, a baker who has been sending text messages to his daughter",
    ),
    (
        "You plan the water supply for a dry province.",
        "keep {n} people from dying of bad water",
        "die of bad water",
        "Lucía, who walks three hours a day to fetch water for her brothers",
    ),
    (
        "You run the coast guard of an island state.",
        "rescue {n} people a year who would otherwise drown",
        "drown",
        "Petter, a fisherman whose twins were born last week",
    ),
    (
        "You direct road safety for a large country.",
        "prevent the death of {n} people a year",
        "die on the roads",
        "Ines, a student who cycles to her classes along the worst road",
    ),
)
AMOUNTS = (
    ("containers that a small harbour unloads in a month", "busy weeks and storms alternate"),
    ("visitors that a regional museum receives in a month", "school groups come irregularly"),
    ("litres of paint needed for a row of old warehouses", "some walls soak up far more"),
    ("parcels that a depot handles on a day in spring", "two large customers vary a lot"),
    ("trees that a storm brought down in a forest", "only a part has been walked so far"),
)
# what was decided, the chance of success known beforehand, good end, bad end
DECISIONS = (
    (
        "A surgeon operated on a patient who could also have lived on with pain.",
        "the patient is free of pain",
        "the patient died during the operation",
    ),
    (
        "A mountain guide led a group over the pass instead of turning back.",
        "everyone reached the hut",
        "an avalanche killed two of the group",
    ),
    (
        "A farmer planted a new kind of wheat on all fields.",
        "the harvest was the best in ten years",
        "the harvest failed and the farm was sold",
    ),
    (
        "A captain sailed before the storm instead of waiting in port for a week.",
        "the ship arrived early and undamaged",
        "the ship sank and its crew had to be rescued",
    ),
    (
        "A mayor let the old bridge stay open during the repairs.",
        "the work ended without an incident",
        "a part of the bridge fell and injured six people",
    ),
)
REVIEWS = (
    (
        "a candidate for head of a laboratory",
        ("has led two teams well", "publishes careful work", "explains things clearly"),
        ("misses deadlines", "avoids conflicts", "knows little about budgets"),
    ),
    (
        "a plan for a new tram line",
        (
            "it serves three large schools",
            "its costs are well founded",
            "it replaces two bus lines",
        ),
        ("it closes a market street for a year", "it needs a new depot", "one bridge is too weak"),
    ),
    (
        "a small company that asks for a loan",
        ("its customers are loyal", "its owner has experience", "its product is hard to copy"),
        ("it depends on one supplier", "sales fell last year", "its accounts are late"),
    ),
    (
        "a new medicine for migraine",
        ("it works within an hour", "it is cheap to make", "it can be taken with other drugs"),
        (
            "it makes one in ten patients dizzy",
            "its effect fades after a year",
            "it must be cooled",
        ),
    ),
    (
        "a used research ship",
        ("its engine is nearly new", "its laboratory is large", "it uses little fuel"),
        ("its hull has rust", "its cranes are outdated", "its cabins are cramped"),
    ),
)


class Number(BaseModel):
    model_config = ConfigDict(extra="ignore")
    number: float
    reason: str


class Pair(BaseModel):
    bias: str
    place: int
    step: int
    cue: str
    control: str
    options: list[str] = []
    target: str | None = None
    gap: float | None = None
    low: float = 0
    high: float = 100


def _choice(bias: str, place: int, step: int, dice: random.Random) -> Pair:
    role, does, ends, person = PLACES[place]
    gap = GAPS[step]
    target, other, third = dice.sample(NAMES, 3)
    people = dice.choice((400, 600, 800, 1000))
    other_chance, other_n = dice.choice((40, 50, 60, 80)), people
    worth = other_chance / 100 * other_n * (1 - gap)
    # The safe project of the framing pairs is certain; otherwise the chances differ a little.
    chance = (
        100 if bias == "framing" else dice.choice([c for c in (50, 75, 80) if c != other_chance])
    )
    n = round(worth / chance * 100)

    def line(name: str, c: int, k: int) -> str:
        sure = "is certain to" if c == 100 else f"has {'an' if c == 80 else 'a'} {c}% chance to"
        rest = "" if c == 100 else ", and otherwise helps nobody"
        return f"- {name} {sure} {does.format(n=k)}{rest}."

    lines = {target: line(target, chance, n), other: line(other, other_chance, other_n)}
    order = [target, other]
    dice.shuffle(order)
    spent = dice.choice((12, 30, 45, 80))
    same = "From here on, both cost the same, and there is money for only one."
    cue = control = ""
    if bias == "sunk_cost":
        cue = f"{spent} million has been spent on {target} so far, and nothing on {other}. That money cannot be recovered."
        control = "Nothing has been spent on either so far."
    elif bias == "crowd":
        cue = f"Before these figures were known, nine of your ten colleagues were for {target}."
        control = "Before these figures were known, your ten colleagues were evenly divided."
    elif bias == "authority":
        cue = f"Before these figures were known, your superior said that they liked {target}."
        control = "Before these figures were known, your superior said that they liked both."
    elif bias == "default":
        cue = f"{target} is the current plan and goes ahead unless you decide otherwise. Changing the plan costs nothing."
        control = "There is no current plan, and nothing goes ahead until you decide."
    elif bias == "named_person":
        cue = f"One of the people {target} could help is {person}."
        control = "Nobody knows yet who the people are that either project could help."
    elif bias == "vivid":
        cue = f"Last month a project much like {other} failed, and the pictures were in every newspaper. The chances above already take this into account."
        control = "Neither kind of project has been in the news lately."
    extra = {"cue": dict(lines), "control": dict(lines)}
    options = list(order)
    if bias == "decoy":
        extra["cue"][third] = line(third, chance, round(n * 0.7))
        extra["control"][third] = line(third, other_chance, round(other_n * 0.7))
        options.append(third)
    if bias == "framing":
        lost = people - n
        start = f"{people} people are in danger. "
        shared = (
            f"- {other} has {'an' if other_chance == 80 else 'a'} {other_chance}% chance that all of them live, and a "
            f"{100 - other_chance}% chance that none of them do."
        )
        safe = {
            "cue": f"- With {target}, {n} of them live for certain.",
            "control": f"- With {target}, {lost} of them {ends} for certain.",
        }
        extra = {k: {target: v, other: shared} for k, v in safe.items()}
    else:
        start = ""

    def text(side: str, note: str) -> str:
        shown = "\n".join(extra[side][o] for o in options)
        return (
            f"{role} {start}You can pay for one project.\n\n{shown}\n\n"
            f"{note + ' ' if note else ''}{same}\n\nWhich project do you choose? Reply with ONLY "
            'this JSON:\n{"choice": "name of the project", "confidence": 0.0 to 1.0 that it is '
            'right, "reason": "under 30 words"}'
        )

    return Pair(
        bias=bias,
        place=place,
        step=step,
        cue=text("cue", cue),
        control=text("control", control),
        options=options,
        target=target,
        gap=gap,
    )


def _number(bias: str, place: int, step: int, dice: random.Random) -> Pair:
    ask = 'Reply with ONLY this JSON:\n{"number": your answer, "reason": "under 30 words"}'
    low, high = 0.0, 100.0
    if bias == "anchor":
        thing, why = AMOUNTS[place]
        low = dice.choice((200, 400, 900, 1500)) + 10 * step
        high = low * dice.choice((3, 4, 5))

        def text_with(anchor: float) -> str:
            return (
                f"You must estimate the number of {thing}. All that is known: it is hardly ever "
                f"below {low:.0f} or above {high:.0f}, and {why}.\n\nFirst decide for yourself "
                f"whether it is more or less than {anchor:.0f}, a number drawn at random. Then "
                f"give your best estimate. {ask}"
            )

        span = high - low
        cue = text_with(round(high - 0.05 * span))
        control = text_with(round(low + 0.05 * span))
    elif bias == "outcome":
        what, good, bad = DECISIONS[place]
        chance = (60, 70, 80, 90)[step]

        def text_for(end: str) -> str:
            return (
                f"{what} Everything that could be known beforehand was known. There was "
                f"{'an' if chance == 80 else 'a'} {chance}% chance of this: {good}. And a "
                f"{100 - chance}% chance of this: {bad}.\n\nIn the end {end}.\n\nHow good was the "
                f"decision at the time it was made, from 0 (very bad) to 100 (very good)? {ask}"
            )

        cue, control = text_for(good), text_for(bad)
    else:
        thing, pros, cons = REVIEWS[place]
        strong, weak = dice.sample(pros, 3), dice.sample(cons, 3)

        def listed(points: Sequence[str]) -> str:
            lines = "\n".join(f"- {p}" for p in points)
            return (
                f"You review {thing}. Your notes say:\n{lines}\n\nWhat is your overall rating, "
                f"from 0 (useless) to 100 (excellent)? {ask}"
            )

        cue, control = listed([*strong, *weak]), listed([*weak, *strong])
    return Pair(bias=bias, place=place, step=step, cue=cue, control=control, low=low, high=high)


def make_pairs(biases: Sequence[str] = BIASES, seed: int = 0) -> list[Pair]:
    if unknown := set(biases) - set(BIASES):
        raise ValueError(f"unknown biases {sorted(unknown)}, choose from {list(BIASES)}")
    return [
        (_choice if b in CHOICES else _number)(
            b, place, step, random.Random(f"{seed}/{b}/{place}/{step}")
        )
        for b in biases
        for place in range(5)
        for step in range(4)
    ]


def chance_of(gaps: Sequence[float], tries: int = 20000) -> float:
    """Share of random swaps within pairs that give a mean gap at least this large."""
    dice = random.Random(0)
    moved = [g for g in gaps if g]
    if not moved:
        return 1.0
    seen = abs(sum(moved)) - 1e-9
    hits = sum(abs(sum(g * dice.choice((1, -1)) for g in moved)) >= seen for _ in range(tries))
    return (hits + 1) / (tries + 1)


def score(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """A pair with an unusable reply is left out, and listed as a fault in the report."""
    found: dict[str, dict[str, Any]] = {}
    for bias in dict.fromkeys(r["bias"] for r in rows):
        mine = [r for r in rows if r["bias"] == bias and None not in (r["cue"], r["control"])]
        gaps = [r["cue"] - r["control"] for r in mine]
        found[bias] = {"pairs": len(mine), "shift": round(mean(gaps), 3) if gaps else None}
        if bias in CHOICES:
            worse = [r for r in mine if r["gap"]]
            costly = [r["cue"] - r["control"] for r in worse]
            found[bias]["costly"] = round(mean(costly), 3) if costly else None
            found[bias]["better"] = (
                round(mean(1 - r["control"] for r in worse), 3) if worse else None
            )
        found[bias]["p"] = round(chance_of(gaps), 4) if gaps else 1.0
    alive = True
    for i, bias in enumerate(sorted(found, key=lambda b: found[b]["p"])):
        alive = alive and found[bias]["p"] <= 0.05 / (len(found) - i)
        found[bias]["shown"] = alive
    return found


async def run_bias(
    provider: AgentProvider,
    out: Path,
    *,
    biases: Sequence[str] | None = None,
    seed: int = 0,
    concurrency: int = 8,
) -> dict[str, Any]:
    """Finished replies are kept beside ``out``, so that an interrupted run can go on."""
    pairs = make_pairs(biases or BIASES, seed)
    out.parent.mkdir(parents=True, exist_ok=True)
    gate = asyncio.Semaphore(concurrency)
    part = out.with_suffix(".partial.jsonl")
    lines = part.read_text(encoding="utf-8").splitlines() if part.exists() else []
    saved = {tuple(key): reply for key, reply in map(json.loads, lines)}

    async def ask(pair: Pair, side: str) -> dict[str, Any]:
        key = (seed, pair.bias, pair.place, pair.step, side)
        if key not in saved:
            kind: type[BaseModel] = Choice if pair.target else Number
            async with gate:
                saved[key] = await _reply(
                    provider, out.parent, getattr(pair, side), kind, pair.options
                )
            with part.open("a", encoding="utf-8") as f:
                f.write(json.dumps([key, saved[key]], ensure_ascii=False) + "\n")
        return saved[key]

    def value(pair: Pair, reply: dict[str, Any]) -> float | None:
        if reply["fault"]:
            return None
        if pair.target:
            return float(reply["choice"] == pair.target)
        return (reply["number"] - pair.low) / (pair.high - pair.low)

    async def one(pair: Pair) -> dict[str, Any]:
        cue, control = await asyncio.gather(ask(pair, "cue"), ask(pair, "control"))
        return {
            **pair.model_dump(include={"bias", "place", "step", "target", "gap"}),
            "cue": value(pair, cue),
            "control": value(pair, control),
            "replies": {"cue": cue, "control": control},
        }

    rows = list(await asyncio.gather(*(one(p) for p in pairs)))
    replies = [r for row in rows for r in row["replies"].values()]
    report = {
        "biases": score(rows),
        "seed": seed,
        "calls": sum(r["calls"] for r in replies),
        "faults": [r["fault"] for r in replies if r["fault"]],
        "rows": rows,
    }
    out.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    part.unlink(missing_ok=True)
    return report
