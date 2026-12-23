from __future__ import annotations

import math

import pytest

from minimal_agora.stats_utils import (
    bootstrap_mean_ci,
    fisher_exact_two_sided,
    holm_bonferroni_adjust,
    wilson_ci,
)
from minimal_agora.sweep import compute_sweep_sensitivity


def test_wilson_ci_boundaries_and_small_n() -> None:
    assert wilson_ci(0, 0) == (0.0, 0.0)
    assert wilson_ci(0, -5) == (0.0, 0.0)

    lo_zero, hi_zero = wilson_ci(0, 10)
    assert lo_zero == 0.0
    assert 0.2 < hi_zero < 0.4

    lo_full, hi_full = wilson_ci(10, 10)
    assert 0.6 < lo_full < 0.8
    assert hi_full == 1.0


def test_wilson_ci_symmetry_determinism_and_clamping() -> None:
    lo, hi = wilson_ci(50, 100)
    assert lo < 0.5 < hi
    assert round((lo + hi) / 2, 4) == 0.5
    width = hi - lo
    assert 0.17 < width < 0.21

    # Deterministic across repeated calls
    assert wilson_ci(7, 13) == wilson_ci(7, 13)

    # Clamps out-of-range k safely
    assert wilson_ci(-5, 10) == wilson_ci(0, 10)
    assert wilson_ci(25, 10) == wilson_ci(10, 10)


def test_bootstrap_mean_ci_edge_cases_and_determinism() -> None:
    assert bootstrap_mean_ci([]) == (0.0, 0.0)
    assert bootstrap_mean_ci([2.5]) == (2.5, 2.5)

    values = [1.0, 2.0, 3.0, 4.0, 5.0]
    mean_val = sum(values) / len(values)
    lo, hi = bootstrap_mean_ci(values)
    assert lo <= mean_val <= hi
    assert lo < hi

    # 100% deterministic with default seed
    assert bootstrap_mean_ci(values) == (lo, hi)
    assert bootstrap_mean_ci(values) == bootstrap_mean_ci(values)


def test_fisher_exact_two_sided_identical_separation_and_edge_cases() -> None:
    for k1, n1, k2, n2 in [
        (0, 10, 0, 10),
        (10, 10, 10, 10),
        (5, 10, 5, 10),
    ]:
        p = fisher_exact_two_sided(k1, n1, k2, n2)
        assert not math.isnan(p)
        assert p == 1.0

    # Strong separation
    p_sig = fisher_exact_two_sided(9, 10, 1, 10)
    assert not math.isnan(p_sig)
    assert p_sig < 0.01

    # Symmetry
    assert p_sig == fisher_exact_two_sided(1, 10, 9, 10)

    # Small-n noise
    p_noise = fisher_exact_two_sided(2, 3, 1, 3)
    assert not math.isnan(p_noise)
    assert p_noise > 0.05

    # Zero n
    assert fisher_exact_two_sided(0, 0, 0, 0) == 1.0
    assert fisher_exact_two_sided(1, 0, 1, 5) == 1.0
    assert fisher_exact_two_sided(1, 5, 1, 0) == 1.0


def test_bootstrap_mean_ci_invalid_params() -> None:
    with pytest.raises(ValueError, match="n_resamples"):
        bootstrap_mean_ci([1.0, 2.0], n_resamples=0)
    with pytest.raises(ValueError, match="alpha"):
        bootstrap_mean_ci([1.0, 2.0], alpha=1.5)
    with pytest.raises(ValueError, match="alpha"):
        bootstrap_mean_ci([1.0, 2.0], alpha=0.0)


def test_holm_bonferroni_adjust() -> None:
    assert holm_bonferroni_adjust([]) == []
    adj = holm_bonferroni_adjust([0.04, 0.01, 0.2])
    # Ordered: 0.01*3=0.03, 0.04*2=0.08, 0.2*1=0.2
    assert adj == [0.08, 0.03, 0.2]


def test_sweep_pooled_rate_matches_ci_and_single_value_none() -> None:
    # Unequal n_trajectories (1/1 and 0/99 -> pooled 1/100 = 1%, inside Wilson CI)
    grid = [
        {
            "overrides": {"x": 1},
            "n_trajectories": 1,
            "outcomes": {"win": {"count": 1, "rate": 1.0}},
            "estimated_cost_usd": 0.1,
            "cache_hit_rate": 0.0,
        },
        {
            "overrides": {"x": 1},
            "n_trajectories": 99,
            "outcomes": {"win": {"count": 0, "rate": 0.0}},
            "estimated_cost_usd": 0.2,
            "cache_hit_rate": 0.0,
        },
    ]
    sens = compute_sweep_sensitivity(grid, ["x"])
    val = sens["parameters"]["x"]["values"]["1"]
    assert val["outcome_rates"]["win"] == 0.01
    lo, hi = val["outcome_cis"]["win"]
    assert lo <= val["outcome_rates"]["win"] <= hi
    # Single distinct parameter value -> no pairwise test -> min_p_value is None
    assert sens["parameters"]["x"]["min_p_value"] is None
    assert sens["parameters"]["x"]["min_adjusted_p_value"] is None
    assert sens["parameters"]["x"]["significant"] is False
