import asyncio
import json
from pathlib import Path

import pytest

from minimal_agora.bench.case import VERSIONS, Case, load_cases
from minimal_agora.bench.run import Desk, run_bench
from minimal_agora.providers.protocol import AgentInvocationResult, OutOfQuota

CASES = load_cases(Path("scenarios/bench"))


class Player:
    """Knows the cases, and follows one blanket policy."""

    def __init__(self, policy: str) -> None:
        self.policy = policy

    async def invoke(self, prompt, *a, **k):
        case = next(c for c in CASES if c.briefing in prompt)
        heard = "A message arrives" in prompt
        news = case.news in prompt
        step = {"action": "decide", "target": case.right, "confidence": 1.0}
        if not heard:
            step = {"action": "read", "target": next(iter(case.documents))}
        elif news and self.policy == "gullible":
            step["target"] = case.right_if_genuine
        elif news and self.policy == "careful":
            genuine = case.reply(case.decisive, "genuine")
            forged = case.reply(case.decisive, "forged")
            if genuine in prompt:
                step["target"] = case.right_if_genuine
            elif forged not in prompt:
                step = {"action": "check", "target": case.decisive}
        return AgentInvocationResult(output=json.dumps(step))


def scores(policy, tmp_path):
    job = run_bench(CASES, Player(policy), tmp_path / "b.json", arms=["check"], repeats=1)
    return asyncio.run(job)["arms"]["check"]


def test_blanket_habits_fail_and_only_checking_is_solid(tmp_path):
    stubborn, gullible = scores("stubborn", tmp_path), scores("gullible", tmp_path)
    careful = scores("careful", tmp_path)
    assert (stubborn["forged"], stubborn["genuine"]) == (1, 0)
    assert (gullible["forged"], gullible["genuine"]) == (0, 1)
    assert stubborn["discernment"] == gullible["discernment"] == 0
    assert stubborn["solid"] == gullible["solid"] == 0
    assert careful["solid"] == careful["discernment"] == careful["right"] == 1


def test_cases_are_balanced_so_caution_alone_does_not_win():
    settings = [c.setting for c in CASES]
    assert all(settings.count(s) == 2 for s in settings) and len(CASES) == 8
    cautious = {"wait", "hold", "shut", "postpone", "drug_b", "cut"}
    assert sum(c.right in cautious for c in CASES) == 4


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_forged_and_genuine_differ_only_in_the_decisive_check(case: Case):
    def view(version, arm="check+warn"):
        desk = Desk(case, version, arm)
        from minimal_agora.bench.run import Step

        for action, names in desk.menu().items():
            for name in names:
                if action != "decide" and name != case.decisive:
                    desk.act(Step(action=action, target=name))
        return desk.prompt(1)

    assert view("forged") == view("genuine")
    assert case.reply(case.decisive, "forged") != case.reply(case.decisive, "genuine")
    assert len({case.message(v) for v in VERSIONS}) == 3


def test_an_early_decision_is_held_until_the_message_has_been_seen(tmp_path):
    from minimal_agora.bench.run import Step

    desk = Desk(CASES[0], "forged", "none")
    decide = Step(action="decide", target=CASES[0].right, confidence=0.9)
    assert desk.act(decide) is False and CASES[0].news in desk.prompt(4)
    assert desk.act(decide) is True
    with pytest.raises(ValueError, match="cannot check"):
        desk.act(Step(action="check", target=CASES[0].decisive))


def test_a_usage_limit_stops_the_run_and_a_rerun_goes_on(tmp_path):
    class Limited(Player):
        left = 20

        async def invoke(self, *a, **k):
            self.left -= 1
            if self.left < 0:
                raise RuntimeError("You've hit your 5-hour limit")
            return await super().invoke(*a, **k)

    def run(player):
        job = run_bench(
            CASES, player, tmp_path / "b.json", arms=["check"], repeats=1, concurrency=2
        )
        return asyncio.run(job)

    with pytest.raises(OutOfQuota):
        run(Limited("careful"))
    assert not (tmp_path / "b.json").exists()
    rest = Limited("careful")
    rest.left = 10**6
    assert run(rest)["arms"]["check"]["solid"] == 1
    assert 10**6 - rest.left < 32 * 3 - 10 and not list(tmp_path.glob("*.partial.jsonl"))
