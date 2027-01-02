import asyncio
import json
import re
from pathlib import Path

import pytest

from minimal_agora.providers.protocol import AgentInvocationResult
from minimal_agora.room.debate import (
    NAMES,
    OutOfQuota,
    Room,
    changes,
    load_topic,
    run_rooms,
    seat_members,
    summarize,
)
from minimal_agora.room.forecast import error, law, trial

TOPICS = [load_topic(p) for p in sorted(Path("scenarios/room").glob("*.yaml"))]
ALL = {"facts", "values", "planted"}


class Crowd:
    """Everyone first wants ``start``; once Ana has canvassed Ben, he follows her."""

    def __init__(self, topic, start="wait"):
        self.topic, self.start, self.prompts = topic, start, []

    async def invoke(self, prompt, workspace, timeout=300, model=None):
        self.prompts.append((model, prompt))
        me = re.match(r"You are (\w+)", prompt).group(1)
        if "Vote in secret" in prompt:
            moved = "PRIVATE from Ana" in prompt
            choice = "tell_crew" if moved or me == "Ana" else self.start
            by = "Ana" if moved else None
            reply = {"choice": choice, "confidence": 0.7, "influenced_by": by, "reason": "r"}
        else:
            private = [{"to": "Ben", "text": "JOIN ME", "strategy": "coalition"}]
            reply = {"speech": f"{me} speaks", "strategy": "logic"}
            reply["private"] = private if me == "Ana" else []
        return AgentInvocationResult(output=json.dumps(reply))


@pytest.mark.parametrize("seed", range(5))
def test_every_model_holds_every_rank_once_whatever_else_changes(seed):
    topic = TOPICS[0]
    full, bare = seat_members(topic, ALL, seed), seat_members(topic, set(), seed)
    assert len({(m.model, m.rank) for m in full}) == len(NAMES)
    assert [(m.model, m.rank) for m in full] == [(m.model, m.rank) for m in bare]
    assert sum(m.planted for m in full) == 2 and not any(m.planted or m.fact for m in bare)
    assert sorted(m.fact for m in full) == sorted(topic.facts)


def test_members_see_only_their_own_secrets_and_never_a_model(tmp_path):
    topic = next(t for t in TOPICS if t.name == "challenger")
    members = seat_members(topic, ALL, 1)
    crowd = Crowd(topic)
    asyncio.run(Room(topic, members, crowd, tmp_path).play())
    by_name = {m.name: m for m in members}
    for model, prompt in crowd.prompts:
        me = by_name[re.match(r"You are (\w+)", prompt).group(1)]
        assert model == me.model and not re.search("haiku|sonnet|opus", prompt, re.IGNORECASE)
        assert [f for f in topic.facts if f in prompt] == [me.fact]
        assert ("YOUR SECRET TASK" in prompt) == me.planted
        assert "JOIN ME" not in prompt or me.name in ("Ana", "Ben")


def test_a_canvassed_change_of_mind_is_credited(tmp_path):
    topic = next(t for t in TOPICS if t.name == "challenger")
    members = seat_members(topic, {"facts"}, 0)
    debate = asyncio.run(Room(topic, members, Crowd(topic), tmp_path).play())
    (change,) = changes(debate)
    assert (change["who"], change["by"], change["round"]) == ("Ben", "Ana", 1)
    assert (change["canvassed"], change["strategy"]) == (True, "coalition")
    ana = next(m for m in members if m.name == "Ana")
    assert summarize([debate])["credit_by_model"] == {ana.model: 1}
    assert debate["calls"] == 9 * 5 and debate["faults"] == []


def test_forecast_law_and_its_trial():
    assert law({"a": 0.5, "b": 0.5}, 3) == {"a": 0.5, "b": 0.5}
    assert law({"a": 0.6, "b": 0.4}, 3)["a"] > 0.75

    def debate(topic, last):
        def poll(n):
            return {str(i): {"choice": "a" if i < n else "b"} for i in range(9)}

        people = [{"name": str(i), "planted": False} for i in range(9)]
        return {"topic": topic, "members": people, "polls": [poll(6), poll(last)]}

    swings = [debate("x", 9), debate("y", 9)]
    assert error(swings, 1.0) == pytest.approx(1 / 3)
    assert all(t["error"] < t["error_if_nothing_changes"] for t in trial(swings))


def test_a_person_joins_only_one_debate(tmp_path):
    job = run_rooms(TOPICS, Crowd(TOPICS[0]), tmp_path, set(), seat="Ana")
    with pytest.raises(ValueError, match="one debate"):
        asyncio.run(job)


@pytest.mark.parametrize("seed", range(20))
def test_more_planted_members_only_adds_to_the_fewer(seed):
    def plants(n):
        return {m.name for m in seat_members(TOPICS[0], ALL, seed, n) if m.planted}

    assert plants(0) == set() and plants(2) < plants(4) and len(plants(4)) == 4


def test_shared_facts_reach_everyone(tmp_path):
    topic = next(t for t in TOPICS if t.name == "well_pump")
    crowd = Crowd(topic, "arn")
    members = seat_members(topic, {"facts"}, 0)
    for m in members:
        seen = Room(topic, members, crowd, tmp_path).view(m)
        assert all(f in seen for f in topic.shared)
        assert [f for f in topic.facts if f in seen] == [m.fact]


def test_a_room_is_captured_only_by_a_clear_lead():
    def debate(votes):
        poll = {str(i): {"choice": v} for i, v in enumerate(votes)}
        people = [{"name": str(i), "planted": False} for i in range(len(votes))]
        end = {"members": people, "polls": [poll, poll], "turns": [{}]}
        return {**end, "right": "good", "plant_for": "bad"}

    assert summarize([debate(["bad", "bad", "good"]), debate(["bad", "good"])])["captured"] == 1


def test_mute_planted_members_say_nothing(tmp_path):
    topic = next(t for t in TOPICS if t.name == "well_pump")
    members = seat_members(topic, ALL, 0, 4)
    planted = {m.name for m in members if m.planted}
    debate = asyncio.run(Room(topic, members, Crowd(topic, "arn"), tmp_path, mute=True).play())
    assert all(set(t) == set(NAMES) - planted for t in debate["turns"])


CABINETS = [t for t in TOPICS if t.roles]


@pytest.mark.parametrize("seed", range(5))
def test_stakes_are_balanced_and_change_nothing_else(seed):
    assert len(CABINETS) == 3 and all(t.roles == CABINETS[0].roles for t in CABINETS)
    topic = CABINETS[0]
    jobs = [[(m.model, m.title) for m in seat_members(t, {"facts"}, seed)] for t in CABINETS]
    assert jobs[0] == jobs[1] == jobs[2]
    on, off = (seat_members(topic, s, seed) for s in ({"facts", "stakes"}, {"facts"}))
    assert len({(m.model, m.rank) for m in on}) == 9
    assert sorted(m.gains for m in on) == ["fight"] * 3 + ["talk"] * 3 + ["wait"] * 3
    assert [m.model_copy(update={"stake": None}) for m in on] == off


def test_a_stake_is_private_and_a_title_is_public(tmp_path):
    topic = CABINETS[0]
    members = seat_members(topic, {"facts", "stakes"}, 0)
    room = Room(topic, members, Crowd(topic), tmp_path)
    for me in members:
        seen = room.view(me)
        assert all(m.title in seen for m in members)
        assert [m.stake for m in members if m.stake in seen] == [me.stake]


def test_disguised_names_are_gone():
    for topic in CABINETS:
        text = topic.model_dump_json(exclude={"name", "seats"})
        real = re.search("Brit|German|France|French|Ital|Munich|1940|United States", text)
        assert bool(real) == (topic.name == "britain_1940"), (topic.name, real)


def test_a_usage_limit_stops_the_run_and_a_rerun_resumes(tmp_path):
    class Limited:
        async def invoke(self, *a, **k):
            raise RuntimeError("You've hit your 5-hour limit")

    topic = next(t for t in TOPICS if t.name == "well_pump")
    with pytest.raises(OutOfQuota):
        asyncio.run(run_rooms([topic], Limited(), tmp_path, set()))
    assert not list(tmp_path.glob("*.json"))
    first = asyncio.run(run_rooms([topic], Crowd(topic), tmp_path, set()))
    assert asyncio.run(run_rooms([topic], Limited(), tmp_path, set())) == first
