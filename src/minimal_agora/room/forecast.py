"""Psychohistory on trial: can a simple law forecast the last vote from the first?

The law has one number. If a share s of the room backs an option now, its expected share
at the end is s**pull, rescaled to sum to one. pull = 1 means talk changes nothing,
above 1 the majority grows, below 1 the room spreads out. The number is fitted on the
other topics and tested on the one left out, against the forecast that nothing changes.
Members know nothing of it. Planted members are left out.
"""

from __future__ import annotations

from collections import Counter
from typing import Any

PULLS = [x / 10 for x in range(51)]


def shares(debate: dict[str, Any], n: int) -> dict[str, float]:
    planted = {m["name"] for m in debate["members"] if m["planted"]}
    votes = [v["choice"] for k, v in debate["polls"][n].items() if v and k not in planted]
    return {k: c / len(votes) for k, c in Counter(votes).items()}


def law(first: dict[str, float], pull: float) -> dict[str, float]:
    raised = {k: s**pull for k, s in first.items()}
    return {k: v / sum(raised.values()) for k, v in raised.items()}


def error(debates: list[dict[str, Any]], pull: float) -> float:
    """Mean share of the room put in the wrong place."""
    total = 0.0
    for d in debates:
        guess, last = law(shares(d, 0), pull), shares(d, -1)
        total += sum(abs(guess.get(k, 0) - last.get(k, 0)) for k in {*guess, *last}) / 2
    return total / len(debates)


def trial(debates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for topic in sorted({d["topic"] for d in debates}):
        test = [d for d in debates if d["topic"] == topic]
        train = [d for d in debates if d["topic"] != topic]
        if not train:
            continue
        pull = min(PULLS, key=lambda p: error(train, p))
        out.append(
            {
                "topic": topic,
                "debates": len(test),
                "pull": pull,
                "error": error(test, pull),
                "error_if_nothing_changes": error(test, 1.0),
            }
        )
    return out
