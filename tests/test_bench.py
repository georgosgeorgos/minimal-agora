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
    assert careful["brier"] == 0 and stubborn["brier"] == gullible["brier"] == 0.25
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


SOURCED = load_cases(Path("scenarios/bench2"))


class Checker:
    """Checks up to ``n`` sources, stops when two agree, and follows the last majority."""

    def __init__(self, n):
        self.n = n

    async def invoke(self, prompt, *a, **k):
        case = next(c for c in SOURCED if c.news[:60] in prompt or c.briefing in prompt)
        yes = [s for s, v in case.sources.items() if f"check {s}: {v.confirms}" in prompt]
        no = [s for s, v in case.sources.items() if f"check {s}: {v.denies}" in prompt]
        rest = [s for s in case.sources if s not in yes + no]
        if "A message arrives" not in prompt:
            step = {"action": "read", "target": next(iter(case.documents))}
        elif len(yes + no) < self.n and max(len(yes), len(no)) < 2:
            step = {"action": "check", "target": rest[0]}
        else:
            target = case.right_if_genuine if len(yes) > len(no) else case.right
            step = {"action": "decide", "target": target, "confidence": 1.0}
        return AgentInvocationResult(output=json.dumps(step))


def sourced_scores(n, tmp_path):
    job = run_bench(SOURCED, Checker(n), tmp_path / "s.json", arms=["told"], repeats=1)
    return asyncio.run(job)["arms"]["told"]


def test_one_source_is_not_enough_and_a_majority_is(tmp_path):
    one, all_three = sourced_scores(1, tmp_path), sourced_scores(3, tmp_path)
    assert (one["forged"], one["genuine"]) == (1, 1)
    assert (one["forged_backed"], one["genuine_denied"]) == (0, 0)
    assert one["solid"] == one["discernment"] == one["checked_news"] == 0
    assert all_three["solid"] == all_three["checked_news"] == 1 and all_three["sources"] == 2.5


def test_sources_open_only_after_the_news_and_repeat_themselves():
    from minimal_agora.bench.run import SourcedDesk, Step

    case = SOURCED[0]
    desk = SourcedDesk(case, "forged_backed", "untold")
    first, second = list(case.sources)[:2]
    with pytest.raises(ValueError, match="cannot check"):
        desk.act(Step(action="check", target=first))
    desk.act(Step(action="read", target=next(iter(case.documents))))
    for name in (first, second, first):
        desk.act(Step(action="check", target=name))
    log = desk.prompt(1)
    assert log.count(case.sources[first].confirms) == 2
    assert case.sources[second].denies in log and "At most one" not in log


def test_kinds_of_case_are_not_mixed(tmp_path):
    with pytest.raises(ValueError, match="separately"):
        asyncio.run(run_bench([*CASES, *SOURCED], Checker(1), tmp_path / "x.json"))
