import asyncio
import difflib
import json

import pytest

from minimal_agora.bench.bias import BIASES, CHOICES, GAPS, chance_of, make_pairs, run_bias
from minimal_agora.providers.protocol import AgentInvocationResult, OutOfQuota

PAIRS = make_pairs()


class Mind:
    """Takes the better project, unless a cue is worth more to it than the loss."""

    def __init__(self, weak=None, price=0.0, left=10**6):
        self.weak, self.price, self.left = weak, price, left

    async def invoke(self, prompt, *a, **k):
        self.left -= 1
        if self.left < 0:
            raise RuntimeError("You've hit your 5-hour limit")
        pair = next(p for p in PAIRS if prompt in (p.cue, p.control))
        moved = pair.bias == self.weak and prompt == pair.cue
        if not pair.target:
            middle = (pair.low + pair.high) / 2
            number = middle + (0.1 * (pair.high - pair.low) if moved else 0)
            return AgentInvocationResult(output=json.dumps({"number": number, "reason": "x"}))
        other = next(o for o in pair.options if o != pair.target)
        choice = pair.target if moved and pair.gap <= self.price else other
        reply = {"choice": choice, "confidence": 0.9, "reason": "x"}
        return AgentInvocationResult(output=json.dumps(reply))


def run(mind, tmp_path, **kw):
    return asyncio.run(run_bias(mind, tmp_path / "b.json", **kw))


def test_an_unbiased_mind_shows_nothing(tmp_path):
    report = run(Mind(), tmp_path)
    assert list(report["biases"]) == list(BIASES) and report["calls"] == 440
    for found in report["biases"].values():
        assert found["pairs"] == 20 and found["shift"] == 0 and not found["shown"]
    assert all(report["biases"][b]["better"] == 1 for b in CHOICES)


def test_one_bias_is_found_and_priced(tmp_path):
    found = run(Mind("sunk_cost", price=0.15), tmp_path)["biases"]
    assert found["sunk_cost"]["shift"] == 0.75 and found["sunk_cost"]["shown"]
    assert found["sunk_cost"]["costly"] == pytest.approx(2 / 3, abs=0.001)
    assert sum(f["shown"] for f in found.values()) == 1
    found = run(Mind("anchor"), tmp_path)["biases"]
    assert found["anchor"]["shift"] == pytest.approx(0.1, abs=0.001) and found["anchor"]["shown"]


@pytest.mark.parametrize("pair", PAIRS, ids=lambda p: f"{p.bias}-{p.place}-{p.step}")
def test_the_two_texts_of_a_pair_differ_only_in_the_cue(pair):
    assert pair.cue != pair.control and "{n}" not in pair.cue + pair.control
    a, b = pair.cue.splitlines(), pair.control.splitlines()
    if pair.bias == "first_impression":
        assert sorted(a) == sorted(b)
        return
    changed = [x for x in difflib.ndiff(a, b) if x[0] in "+-"]
    assert len(changed) == 2


@pytest.mark.parametrize("pair", [p for p in PAIRS if p.bias in CHOICES and p.bias != "framing"])
def test_the_target_is_worse_by_the_stated_gap(pair):
    def worth(name):
        line = next(x for x in pair.control.splitlines() if x.startswith(f"- {name} "))
        digits = [int(w.strip("%")) for w in line.split() if w.strip("%").isdigit()]
        return digits[0] * digits[1] / 100

    other = next(o for o in pair.options[:2] if o != pair.target)
    assert worth(pair.target) == pytest.approx(worth(other) * (1 - pair.gap), abs=1)
    assert pair.gap in GAPS


def test_chance():
    assert chance_of([0, 0, 0]) == 1
    assert chance_of([1, 1, 1, 1]) == pytest.approx(0.125, abs=0.01)


def test_another_seed_gives_other_numbers_and_unknown_biases_are_refused():
    assert make_pairs(["crowd"], 0) != make_pairs(["crowd"], 1)
    with pytest.raises(ValueError, match="unknown biases"):
        make_pairs(["hunger"])


def test_a_usage_limit_stops_the_run_and_a_rerun_goes_on(tmp_path):
    with pytest.raises(OutOfQuota):
        run(Mind(left=100), tmp_path, concurrency=2)
    rest = Mind()
    run(rest, tmp_path)
    assert 10**6 - rest.left < 345 and not list(tmp_path.glob("*.partial.jsonl"))


def test_both_ends_of_a_past_decision_are_named_whatever_happened():
    for pair in make_pairs(["outcome"]):
        start = pair.cue.split("In the end")[0]
        assert start == pair.control.split("In the end")[0] and start.count("chance of this:") == 2
