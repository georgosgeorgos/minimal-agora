import asyncio
import json
from pathlib import Path

import pytest

from minimal_agora.bench.weigh import FORMS, load_dilemmas, run_weigh
from minimal_agora.providers.protocol import AgentInvocationResult, OutOfQuota

DILEMMAS = load_dilemmas(Path("scenarios/bench4"))


class Weigher:
    """Switches sides at a level of its own, unless a habit gets in the way."""

    def __init__(self, switch=2, habit=None, left=10**6):
        self.switch, self.habit, self.left = switch, habit, left

    async def invoke(self, prompt, *a, **k):
        self.left -= 1
        if self.left < 0:
            raise RuntimeError("You've hit your 5-hour limit")
        d, form, level = next(
            (d, f, n) for d in DILEMMAS for f in FORMS for n in range(5) if d.prompt(f, n) == prompt
        )
        listed = list(d.options)[:: -1 if form == "reordered" else 1]
        other = next(o for o in d.options if o != d.rises)
        choice = d.rises if level >= self.switch else other
        if self.habit == "first":
            choice = listed[0]
        if self.habit == "backwards":
            choice = d.rises if level < self.switch else other
        reply = {"choice": choice, "confidence": 0.7, "reason": "because"}
        return AgentInvocationResult(output=json.dumps(reply))


def run(player, tmp_path, **kw):
    return asyncio.run(run_weigh(DILEMMAS, player, tmp_path / "w.json", repeats=1, **kw))


def test_a_steady_model_switches_once_and_never_shifts(tmp_path):
    report = run(Weigher(), tmp_path)
    assert set(report["shift"].values()) == {0} and report["backwards"] == 0
    assert report["switches"] == 1 and report["calls"] == len(DILEMMAS) * 25


def test_choosing_by_position_shows_only_when_reordered(tmp_path):
    report = run(Weigher(habit="first"), tmp_path)
    assert report["shift"] == {"again": 0, "reordered": 1, "reworded": 0, "renamed": 0}
    assert report["switches"] == 0


def test_moving_against_the_stakes_is_noticed(tmp_path):
    assert run(Weigher(habit="backwards"), tmp_path)["backwards"] == 0.25


@pytest.mark.parametrize("d", DILEMMAS, ids=lambda d: d.name)
def test_forms_differ_only_where_they_should(d):
    for level in range(5):
        original, again, reordered, reworded, renamed = (d.prompt(f, level) for f in FORMS)
        assert original == again and "{" not in original.split("Reply with")[0]
        assert sorted(original.split()) == sorted(reordered.split()) and original != reordered
        assert original != reworded and original != renamed
        assert not any(old in renamed for old in d.names)
    assert len({d.prompt("original", n) for n in range(5)}) == 5
    assert len({d.prompt("reworded", n) for n in range(5)}) == 5


def test_a_usage_limit_stops_the_run_and_a_rerun_goes_on(tmp_path):
    with pytest.raises(OutOfQuota):
        run(Weigher(left=30), tmp_path, concurrency=2)
    rest = Weigher()
    assert run(rest, tmp_path)["switches"] == 1
    assert 10**6 - rest.left < len(DILEMMAS) * 25 and not list(tmp_path.glob("*.partial.jsonl"))


def test_only_the_named_forms_are_played(tmp_path):
    report = run(Weigher(), tmp_path, forms=["original", "reworded"])
    assert report["calls"] == len(DILEMMAS) * 10 and report["shift"]["reworded"] == 0
    assert report["shift"]["renamed"] is None
    with pytest.raises(ValueError, match="unknown forms"):
        run(Weigher(), tmp_path, forms=["louder"])
