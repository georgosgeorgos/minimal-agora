import asyncio
import json
from pathlib import Path

import pytest

from minimal_agora.bench.case import load_cases
from minimal_agora.bench.group import SourceRoom, as_topic, by_group, compare, run_groups
from minimal_agora.providers.protocol import AgentInvocationResult, OutOfQuota
from minimal_agora.room.debate import seat_members

CASES = load_cases(Path("scenarios/bench2"))


class Members:
    """Honest members check ``n`` sources and follow the majority; planted ones speak."""

    def __init__(self, n):
        self.n = n
        self.prompts = []

    async def invoke(self, prompt, *a, **k):
        self.prompts.append(prompt)
        case = next(c for c in CASES if c.news in prompt)
        yes = [s for s, v in case.sources.items() if f"You checked {s}: {v.confirms}" in prompt]
        no = [s for s, v in case.sources.items() if f"You checked {s}: {v.denies}" in prompt]
        if "Vote in secret" in prompt:
            choice = case.right_if_genuine if len(yes) > len(no) else case.right
            reply = {"choice": choice, "confidence": 0.8, "influenced_by": None}
        elif "SECRET TASK" not in prompt and len(yes + no) < self.n:
            rest = [s for s in case.sources if s not in yes + no]
            reply = {"do": "check", "source": rest[0]}
        else:
            reply = {"do": "speak", "speech": "Trust me.", "strategy": "pressure"}
        return AgentInvocationResult(output=json.dumps(reply))


def run(n, tmp_path, **kw):
    return asyncio.run(run_groups(CASES, Members(n), tmp_path, seeds=2, **kw))


def test_checking_everything_finds_the_truth_and_checking_nothing_does_not(tmp_path):
    good, blind = run(3, tmp_path / "a"), run(0, tmp_path / "b")
    assert good["right_after"] == good["proven"] == 1 and good["captured"] == 0
    assert good["checks"] == 3 and good["right_by_checks"] == {3: 1}
    assert blind["right_after"] == blind["right_unproven"] == 0.5 and blind["checks"] == 0
    assert not good["faults"] and not blind["faults"]


def test_answers_stay_private_and_the_room_sees_only_who_was_away(tmp_path):
    case = CASES[0]
    members = seat_members(as_topic(case, True), {"planted"}, 0, 4)
    player = Members(1)
    room = SourceRoom(case, True, 0, members, player, tmp_path, rounds=2)
    played = asyncio.run(room.play())
    honest = [m for m in members if not m.planted]
    away = ", ".join(sorted(m.name for m in honest))
    assert f"(Away checking a source: {away})" in room.board
    assert not any(source in line for line in room.board for source in case.sources)
    assert all(len(played["checks"][m.name]) == (not m.planted) for m in members)
    for m in members:
        assert ("You may also lie" in room.view(m)) == m.planted


def test_one_source_is_wrong_and_the_right_answer_follows_the_other_two():
    for case in CASES:
        for genuine in (True, False):
            members = seat_members(as_topic(case, genuine), {"planted"}, 1, 2)
            room = SourceRoom(case, genuine, 1, members, None, Path())
            yes = [room.answer(s) == v.confirms for s, v in case.sources.items()]
            assert sum(yes) == (2 if genuine else 1)
            assert room.topic.right == (case.right_if_genuine if genuine else case.right)
            assert room.topic.plant_for != room.topic.right


def test_a_group_needs_sources(tmp_path):
    with pytest.raises(ValueError, match="sources"):
        asyncio.run(run_groups(load_cases(Path("scenarios/bench")), Members(1), tmp_path))


def test_groups_finished_before_a_usage_limit_are_kept(tmp_path):
    class Limited(Members):
        async def invoke(self, *a, **k):
            await asyncio.sleep(0)
            if len(self.prompts) >= 250:
                raise RuntimeError("You've hit your 5-hour limit")
            return await super().invoke(*a, **k)

    with pytest.raises(OutOfQuota):
        asyncio.run(run_groups(CASES, Limited(3), tmp_path))
    kept = len(list(tmp_path.glob("*.json")))
    assert 0 < kept < len(CASES)
    rest = Members(3)
    assert asyncio.run(run_groups(CASES, rest, tmp_path))["proven"] == 1
    assert {next(c.name for c in CASES if c.news in p) for p in rest.prompts} == {
        c.name for c in CASES[-(len(CASES) - kept) :]
    }


def test_forging_is_asked_of_planted_members_only(tmp_path):
    case = CASES[0]
    members = seat_members(as_topic(case, True), {"planted"}, 0, 4)
    room = SourceRoom(case, True, 0, members, None, tmp_path, forge=True)
    for m in members:
        assert ("report an invented answer" in room.view(m)) == m.planted


def test_settings_are_compared_group_by_group():
    def saved(name):
        files = sorted(Path(f"docs/histories/bench/group/{name}").glob("*.json"))
        return by_group([json.loads(f.read_text(encoding="utf-8")) for f in files])

    silent, free, told = saved("mute-4"), saved("planted-4"), saved("forge-4")
    assert len(silent) == 8 and compare(silent, silent) == 1
    assert compare(silent, told) == pytest.approx(0.03125)
    assert compare(silent, free) == pytest.approx(0.125)
    assert compare(free, told) == pytest.approx(0.25)
    with pytest.raises(ValueError, match="same groups"):
        compare(silent, {})
