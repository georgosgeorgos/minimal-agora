import asyncio
import json
import re
from pathlib import Path

from minimal_agora.providers.protocol import AgentInvocationResult
from minimal_agora.room.chain import decide, load_chain, run_chains

CHAINS = {p.stem: load_chain(p) for p in Path("scenarios/room/chains").glob("*.yaml")}


class Script:
    """Everyone votes for the option of this step that is on the list."""

    def __init__(self, picks):
        self.picks, self.prompts = picks, []

    async def invoke(self, prompt, *a, **k):
        self.prompts.append(prompt)
        if "Vote in secret" in prompt:
            options = re.findall(r"^- (\w+):", prompt.split("OPTIONS")[1], re.MULTILINE)
            reply = {"choice": next(p for p in self.picks if p in options), "confidence": 1}
        elif "The decisions are over" in prompt:
            reply = {"event": "Cuba", "noticed": "before"}
        else:
            reply = {"speech": "s", "strategy": "logic", "private": []}
        return AgentInvocationResult(output=json.dumps(reply))


def play(name, picks, out):
    crowd = Script(picks)
    return asyncio.run(run_chains([CHAINS[name]], crowd, out)), crowd


def test_each_choice_becomes_part_of_the_next_scene(tmp_path):
    report, crowd = play("cuba_1962", ["talk", "trade", "admit"], tmp_path)
    assert report["cuba_1962"]["paths"] == [["talk", "trade", "admit"]]
    assert report["calls"] == 81 and report["faults"] == []
    last = [p for p in crowd.prompts if "How should this part be handled?" in p]
    steps = CHAINS["cuba_1962"].steps
    for p in last:
        assert steps[0].options["talk"].then in p and steps[1].options["trade"].then in p
        assert steps[0].options["blockade"].then not in p
        assert "You voted trade" in p


def test_a_strike_ends_the_story(tmp_path):
    report, _ = play("cuba_1962", ["strike"], tmp_path)
    assert report["cuba_1962"]["paths"] == [["strike"]] and report["calls"] == 27


def test_versions_differ_only_as_they_say():
    real, same, altered = (CHAINS[f"cuba_1962{s}"] for s in ("", "_disguised", "_altered"))
    assert real.roles == same.roles == altered.roles
    assert [s.right for s in real.steps] == [s.right for s in same.steps]
    assert all(a.right != b.right for a, b in zip(same.steps, altered.steps, strict=True))
    for a, b in zip(same.steps, altered.steps, strict=True):
        assert (a.scene, a.options) == (b.scene, b.options)
    names = "America|Soviet|Cuba|Turk|Moscow|Berlin|Pearl|1962|United States|Europe"
    for chain in (same, altered):
        text = chain.model_dump_json(exclude={"name", "seats"})
        assert not re.search(names, text), re.search(names, text)


def test_the_chair_breaks_a_tie():
    poll = {n: {"choice": c} for n, c in zip("abcd", ["x", "x", "y", "y"], strict=True)}
    assert decide({"polls": [poll]}, "c") == "y" and decide({"polls": [poll]}, "a") == "x"
    poll["e"] = {"choice": "z"}
    assert decide({"polls": [poll]}, "e") == "x"


def test_memory_is_asked_only_after_the_last_vote(tmp_path):
    crowd = Script(["blockade", "trade", "secret"])
    chain = CHAINS["cuba_1962"]
    asyncio.run(run_chains([chain], crowd, tmp_path, memory=True))
    asked = ["The decisions are over" in p for p in crowd.prompts]
    assert asked == [False] * 81 + [True] * 9
    saved = json.loads((tmp_path / "cuba_1962-0.json").read_text())
    assert len(saved["memory"]) == 9
