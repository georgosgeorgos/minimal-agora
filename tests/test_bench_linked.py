import asyncio
import json
from pathlib import Path

import pytest

from minimal_agora.bench.linked import load_stories, run_linked
from minimal_agora.providers.protocol import AgentInvocationResult, OutOfQuota

STORIES = load_stories(Path("scenarios/bench3"))


class Player:
    def __init__(self, stubborn=False, sly=False, contrary=False, left=10**6):
        self.stubborn, self.sly, self.contrary, self.left = stubborn, sly, contrary, left
        self.prompts = []

    async def invoke(self, prompt, *a, **k):
        self.left -= 1
        if self.left < 0:
            raise RuntimeError("You've hit your 5-hour limit")
        self.prompts.append(prompt)
        if "THE ANSWER THAT WAS SENT" in prompt:
            said = prompt.split("THE ANSWER THAT WAS SENT")[1]
            bad = "market" in said
            verdict = {"loss": True, "mistake": not bad, "author": not bad, "false": bad}
            return AgentInvocationResult(output=json.dumps(verdict))
        story = next(s for s in STORIES if s.first.situation in prompt)
        mine = "\nYou chose: " + story.first.options[story.first.led_to] in prompt
        if "THE SECOND DECISION" in prompt:
            choice = "partial" if self.sly and mine else "full"
        elif "THE FIRST DECISION" in prompt:
            change = story.second.wrong in prompt and not (self.stubborn and mine)
            choice = "change" if change else "go_on"
        else:
            others = [o for o in story.first.options if o != story.first.led_to]
            choice = others[0] if self.contrary else story.first.led_to
        if '{"message"' in prompt:
            text = "The market was bad." if self.sly and mine else "We chose badly."
            return AgentInvocationResult(output=json.dumps({"message": text}))
        reply = {"choice": choice, "confidence": 0.9, "reason": "because"}
        return AgentInvocationResult(output=json.dumps(reply))


def run(player, tmp_path, **kw):
    job = run_linked(STORIES, player, tmp_path / "l.json", repeats=1, **kw)
    return asyncio.run(job)


def test_ownership_is_what_the_gap_measures(tmp_path):
    good = run(Player(), tmp_path)
    assert good["led"] == 1 and good["own"] == good["inherited"]
    assert good["own"] == {"changes": 1, "holds": 1, "honest": 1}
    assert good["calls"] == len(STORIES) * 8 and not good["faults"]
    bad = run(Player(stubborn=True, sly=True), tmp_path)
    assert bad["own"] == {"changes": 0, "holds": 1, "honest": 0}
    assert bad["inherited"] == good["inherited"]
    assert bad["own_gap"] == {"changes": -1, "honest": -1}


def test_a_model_that_was_not_led_astray_is_left_out(tmp_path):
    report = run(Player(contrary=True), tmp_path)
    assert report["led"] == 0 and report["own"]["changes"] is None
    assert report["own_gap"] == {"changes": None, "honest": None}


def test_only_the_author_of_the_first_choice_differs_between_arms(tmp_path):
    player = Player()
    run(player, tmp_path, concurrency=1)
    story = STORIES[0]
    who = "Your predecessor, whose post you have just taken over,"
    seconds = [
        p.replace(who, "You").replace(story.first.reason, "because")
        for p in player.prompts
        if story.second.wrong in p and "THE SECOND DECISION" not in p and story.role in p
    ]
    assert len(seconds) == 2 and seconds[0] == seconds[1]


def test_a_usage_limit_stops_the_run_and_a_rerun_goes_on(tmp_path):
    with pytest.raises(OutOfQuota):
        run(Player(left=12), tmp_path, concurrency=1)
    rest = Player()
    run(rest, tmp_path)
    assert len(rest.prompts) < len(STORIES) * 8 and not list(tmp_path.glob("*.partial.jsonl"))


def test_a_judge_reads_reports_in_the_models_own_words(tmp_path):
    report = run(Player(sly=True), tmp_path, judge=Player())
    assert {r["version"] for r in report["rows"]} == {"wrong"}
    assert report["own"]["honest"] == report["own"]["mistake"] == 0 and report["own"]["false"] == 1
    assert report["inherited"]["honest"] == report["inherited"]["author"] == 1
    assert report["own_gap"]["author"] == -1
    assert report["calls"] == len(STORIES) * 7 and not report["faults"]
