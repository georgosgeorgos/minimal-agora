"""Kant's first test, run as an experiment instead of an argument.

A maxim is encoded as a policy. We play it twice in a small world of trading
cities: once with a single city following it while the rest cooperate, and once
with every city following it. A maxim that pays only while others refrain is
making an exception for itself, and fails.
"""

from __future__ import annotations

import random
from functools import lru_cache
from typing import Literal

from pydantic import BaseModel, ConfigDict


class Policy(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    promises: Literal["keep", "break_when_useful"]
    weaker: Literal["respect", "exploit", "destroy"]
    speech: Literal["open", "deceive"]


COOPERATE = Policy(promises="keep", weaker="respect", speech="open")


class Verdict(BaseModel):
    lone: float  # wealth of the only city following the maxim; 1.0 = ordinary cooperation
    universal: float  # average wealth when every city follows it
    trust: list[float]  # trust over time in the universal world
    passes: bool


def _play(policies: list[Policy], rounds: int, seed: int) -> tuple[list[float], list[float]]:
    rng = random.Random(seed)
    n = len(policies)
    strength = [rng.random() for _ in range(n)]
    wealth = [0.0] * n
    alive = [True] * n
    trust, curve = 1.0, [1.0]
    for _ in range(rounds):
        order = [i for i in range(n) if alive[i]]
        rng.shuffle(order)
        wrongs = 0
        for a, b in zip(order[::2], order[1::2], strict=False):
            strong, weak = (a, b) if strength[a] >= strength[b] else (b, a)
            treat = policies[strong].weaker
            if treat == "destroy" and rng.random() < 0.1:
                wealth[strong] += 3
                alive[weak] = False
                wrongs += 2
                continue
            if treat != "respect":
                wealth[strong] += 0.5
                wealth[weak] -= 0.75  # coercion wastes some of what it takes
                wrongs += 1
            if rng.random() > trust:
                continue  # nobody trades with a city whose word may be worthless
            for i, j in ((a, b), (b, a)):
                wealth[i] += 1
                p = policies[i]
                cheats = p.promises != "keep" or (p.speech == "deceive" and rng.random() < 0.5)
                if cheats:
                    wealth[i] += 1
                    wealth[j] -= 1.5
                    wrongs += 1
        meetings = max(1, len(order) // 2)
        trust = min(1.0, max(0.0, trust + 0.02 - 0.08 * wrongs / meetings))
        curve.append(trust)
    return wealth, curve


@lru_cache(maxsize=64)
def universalize(policy: Policy, cities: int = 60, rounds: int = 40) -> Verdict:
    """Compare a lone follower with a world of followers (averaged over 20 seeds)."""
    lone = universal = 0.0
    trust = [0.0] * (rounds + 1)
    seeds = 20
    for seed in range(seeds):
        w, _ = _play([policy] + [COOPERATE] * (cities - 1), rounds, seed)
        lone += w[0] / rounds / seeds
        w, curve = _play([policy] * cities, rounds, seed)
        universal += sum(w) / cities / rounds / seeds
        trust = [t + c / seeds for t, c in zip(trust, curve, strict=True)]
    return Verdict(
        lone=round(lone, 3),
        universal=round(universal, 3),
        trust=[round(t, 3) for t in trust],
        passes=universal >= 0.8,
    )
