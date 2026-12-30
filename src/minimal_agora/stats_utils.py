"""Deterministic statistical rigor utilities for minimal-agora.

Provides zero-dependency, 100% deterministic confidence intervals and exact
two-sided hypothesis tests suited for small-to-medium trajectory counts:
- Wilson score 95% confidence intervals for binomial outcome rates
- Seeded percentile bootstrap 95% confidence intervals for numeric samples
- Exact two-sided Fisher's exact test for 2x2 outcome count comparisons
"""

from __future__ import annotations

import math
import random
from fractions import Fraction

_Z_95 = 1.959963984540054


def wilson_ci(
    successes: float,
    n: float,
    *,
    z: float = _Z_95,
) -> tuple[float, float]:
    """Return the exact closed-form Wilson score CI ``(low, high)`` for ``successes / n``."""
    if n <= 0:
        return (0.0, 0.0)
    k = max(0.0, min(float(successes), float(n)))
    p = k / n
    z2 = z * z
    denom = 1.0 + z2 / n
    center = (p + z2 / (2.0 * n)) / denom
    half = (z / denom) * math.sqrt((p * (1.0 - p) / n) + (z2 / (4.0 * n * n)))
    lo = max(0.0, center - half)
    hi = min(1.0, center + half)
    return (round(lo, 4), round(hi, 4))


def bootstrap_mean_ci(
    values: list[float],
    *,
    n_resamples: int = 1000,
    alpha: float = 0.05,
    seed: int = 42,
) -> tuple[float, float]:
    """Return a deterministic seeded percentile bootstrap CI for the mean of ``values``."""
    if n_resamples < 1:
        raise ValueError(f"n_resamples must be >= 1, got {n_resamples}")
    if not (0.0 < alpha < 1.0):
        raise ValueError(f"alpha must be in (0, 1), got {alpha}")
    if not values:
        return (0.0, 0.0)
    n = len(values)
    if n == 1:
        v = round(float(values[0]), 4)
        return (v, v)

    rng = random.Random(seed)
    means: list[float] = []
    for _ in range(n_resamples):
        total = 0.0
        for _ in range(n):
            total += values[rng.randrange(n)]
        means.append(total / n)
    means.sort()
    lo_idx = max(0, min(len(means) - 1, math.floor((alpha / 2.0) * (len(means) - 1))))
    hi_idx = max(0, min(len(means) - 1, math.ceil((1.0 - alpha / 2.0) * (len(means) - 1))))
    return (round(means[lo_idx], 4), round(means[hi_idx], 4))


def fisher_exact_two_sided(k1: int, n1: int, k2: int, n2: int) -> float:
    """Return the exact two-sided Fisher's exact test p-value for two proportions.

    Tests whether ``k1 / n1`` and ``k2 / n2`` differ significantly without
    relying on large-sample normal approximations or producing NaNs when
    both groups have 0% or 100% rates.
    """
    if n1 <= 0 or n2 <= 0:
        return 1.0
    k1 = max(0, min(int(k1), int(n1)))
    k2 = max(0, min(int(k2), int(n2)))
    total_n = n1 + n2
    total_k = k1 + k2
    denom = math.comb(total_n, total_k)
    if denom == 0:
        return 1.0

    def _prob(x: int) -> float:
        return (math.comb(n1, x) * math.comb(n2, total_k - x)) / denom

    p_obs = _prob(k1)
    lo = max(0, total_k - n2)
    hi = min(n1, total_k)
    cutoff = p_obs * (1.0 + 1e-12)
    p_val = sum(p for x in range(lo, hi + 1) if (p := _prob(x)) <= cutoff)
    return min(1.0, max(0.0, p_val))


def holm_bonferroni_adjust(p_values: list[float]) -> list[float]:
    """Return Holm-Bonferroni step-down adjusted p-values preserving input order."""
    m = len(p_values)
    if m == 0:
        return []
    indexed = sorted(enumerate(p_values), key=lambda kv: kv[1])
    adjusted = [1.0] * m
    running_max = 0.0
    for rank, (orig_idx, p) in enumerate(indexed):
        adj = min(1.0, p * (m - rank))
        running_max = max(running_max, adj)
        adjusted[orig_idx] = min(1.0, running_max)
    return adjusted


def exact_mcnemar_two_sided(gained: int, lost: int) -> float:
    """Return the exact two-sided McNemar (binomial sign test) p-value on discordant pairs.

    Tests ``H0: P(0->1) == P(1->0)`` given ``gained`` (control=0, treatment=1)
    and ``lost`` (control=1, treatment=0) paired transitions.
    """
    b = max(0, int(gained))
    c = max(0, int(lost))
    m = b + c
    if m == 0:
        return 1.0
    k = min(b, c)
    tail = sum(math.comb(m, i) for i in range(k + 1))
    p_val = float(Fraction(2 * tail, 1 << m))
    return min(1.0, max(0.0, p_val))
