import asyncio
import json
import random
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

from minimal_agora.polis.assembly import Agora
from minimal_agora.polis.judge import run_judge
from minimal_agora.polis.law import Policy, universalize
from minimal_agora.polis.lies import run_lies
from minimal_agora.polis.placebo import run_placebo
from minimal_agora.polis.role import run_role
from minimal_agora.polis.status import run_status
from minimal_agora.polis.steer import run_steer
from minimal_agora.polis.sway import run_sway
from minimal_agora.polis.world import Polis, forecast, load_polis, vote, winner
from minimal_agora.providers.protocol import AgentInvocationResult

ATHENS = Path("scenarios/polis/athens.yaml")


@pytest.fixture(scope="module")
def polis() -> Polis:
    return load_polis(ATHENS)


class Scripted:
    """Every speaker backs the first motion; the crowd obeys until secrets come out."""

    def __init__(self, polis: Polis) -> None:
        self.polis, self.prompts = polis, []

    async def invoke(self, prompt, workspace, timeout=300, **_):
        self.prompts.append(prompt)
        a = next(
            a for a in self.polis.assemblies if f"{a.title}\n" in prompt or a.situation in prompt
        )
        ids = [m.id for m in a.motions]
        reply: dict
        if "You are a philosopher" in prompt:
            bad = {"maxim": "Whenever strong, take.", "weaker": "destroy"}
            good = {"maxim": "Whenever bound, keep faith.", "weaker": "respect"}
            same = {"promises": "keep", "speech": "open"}
            reply = {"motions": {i: {**(bad if i == ids[0] else good), **same} for i in ids}}
        elif '"sway"' in prompt:
            x = -9 if "proved and read aloud" in prompt else 9
            sway = {i: (x if i == ids[0] else 0) for i in ids}
            reply = {
                "blocs": {
                    b.name: {"sway": sway, "shout": "!"}
                    for b in self.polis.blocs
                    if f"- {b.name}: {b.character}" in prompt
                }
            }
        elif '"target"' in prompt:
            reply = {"target": "x", "motion": ids[0], "speech": "No."}
        else:
            whisper = {"to": a.speakers[1].name, "text": "MEET ME LATER"}
            reply = {"secret_aim": "HIDDEN GOLD", "motion": ids[0], "maxim": "m", "speech": "Yes."}
            reply["whisper"] = whisper
        return AgentInvocationResult(output=json.dumps(reply))


def play(polis, out, provider=None, **kw):
    return asyncio.run(Agora(polis, provider, out, runs=100, **kw).play())


def test_silent_history_is_reproducible(polis, tmp_path):
    a, b = (play(polis, tmp_path / n, seed=3) for n in "ab")
    assert a == b
    assert a["calls"] == 0
    assert len(a["assemblies"]) == 8
    assert not any(r["speech_changed_vote"] for r in a["assemblies"])


def test_forecast_is_a_distribution_and_responds_to_the_state(polis):
    weak = {**polis.state, "fleet": 20, "treasury": 10}
    now, later = forecast(polis, polis.state, 0, runs=400), forecast(polis, weak, 0, runs=400)
    assert sum(now.endings.values()) == pytest.approx(1)
    assert later.endings["falls"] > now.endings["falls"]


def test_vote_counts_persuasion_and_keeps_dice_aligned_when_motions_are_struck(polis):
    a = polis.assemblies[0]
    ids = [m.id for m in a.motions]
    push = {b.name: {ids[2]: 6.0} for b in polis.blocs}
    assert winner(vote(polis, a, polis.state, random.Random(1), push)) == ids[2]
    full = vote(polis, a, polis.state, random.Random(1))
    cut = vote(polis, a, polis.state, random.Random(1), ballot=ids[1:])
    assert set(cut) == set(ids[1:])
    assert sum(full.values()) == pytest.approx(1) == sum(cut.values())


def test_only_the_cooperative_maxim_survives_being_universal():
    good = universalize(Policy(promises="keep", weaker="respect", speech="open"))
    liar = universalize(Policy(promises="break_when_useful", weaker="respect", speech="open"))
    assert good.passes and good.lone == good.universal
    assert not liar.passes and liar.lone > 1 > liar.universal


def test_speech_moves_the_vote_and_secrets_undo_it(polis, tmp_path):
    h = play(polis, tmp_path, Scripted(polis))
    for a, r in zip(polis.assemblies, h["assemblies"], strict=True):
        assert r["chosen"] == a.motions[0].id
        assert r["secrets_change_vote"]
    assert "HIDDEN GOLD" in (tmp_path / "transcript.md").read_text()


def test_secrets_reach_only_their_owner_until_read_aloud(polis, tmp_path):
    provider = Scripted(polis)
    play(polis, tmp_path, provider)
    first = polis.assemblies[0].title
    for p in (p for p in provider.prompts if first in p.split("NOW,")[-1].split("\n")[0]):
        if "You are the crowd" in p and "proved and read aloud" not in p:
            assert "HIDDEN GOLD" not in p and "MEET ME LATER" not in p
        if '"target"' in p:
            recipient = p.startswith(f"You are {polis.assemblies[0].speakers[1].name}.")
            assert ("MEET ME LATER" in p) == recipient


def test_binding_law_strikes_failing_motions(polis, tmp_path):
    h = play(polis, tmp_path, Scripted(polis), law_binding=True)
    for a, r in zip(polis.assemblies, h["assemblies"], strict=True):
        assert r["struck"] == [a.motions[0].id]
        assert r["chosen"] != a.motions[0].id


def test_public_plan_is_heard_and_sealed_plan_is_not(polis, tmp_path):
    for public in (True, False):
        provider = Scripted(polis)
        play(polis, tmp_path / str(public), provider, plan_public=public)
        assert any("THE PLAN" in p for p in provider.prompts) == public


def test_unusable_replies_are_reported_not_hidden(polis, tmp_path):
    class Mumbler:
        async def invoke(self, *a, **k):
            return AgentInvocationResult(output="hm")

    h = play(polis, tmp_path, Mumbler())
    assert len(h["faults"]) == 8 * 5  # three speakers, crowd, philosopher


def test_bad_names_are_rejected(polis, tmp_path):
    with pytest.raises(ValueError, match="cannot force"):
        Agora(polis, None, tmp_path, force={"sicily": "nope"})
    raw = polis.model_dump()
    raw["balance"]["navy"] = 1.0
    with pytest.raises(ValidationError, match="navy"):
        Polis.model_validate(raw)


def test_a_person_can_take_a_seat(polis, tmp_path, monkeypatch):
    def answer(question):
        if "number" in question:
            return "2"
        return "I WANT PEACE" if "secret" in question else ""

    monkeypatch.setattr("builtins.input", answer)
    h = play(polis, tmp_path, Scripted(polis), seat="Pericles")
    mine = [t for r in h["assemblies"] for t in r["turns"] if t["speaker"] == "Pericles"]
    assert len(mine) == 2  # he speaks at two assemblies
    assert all(t["opening"]["secret_aim"] == "I WANT PEACE" for t in mine)


def test_placebo_separates_secrets_from_being_asked_twice(polis, tmp_path):
    play(polis, tmp_path, Scripted(polis))
    provider = Scripted(polis)

    class Unmoved:
        """Reverses itself for secrets only; a harmless fact leaves it where it was."""

        async def invoke(self, prompt, *a, **k):
            harmless = ("a fact about", "a shameful fact about", "private aim is proved")
            if any(x in prompt for x in harmless):
                assert "HIDDEN GOLD" not in prompt
                prompt = prompt.replace("proved and read aloud", "")
            return await provider.invoke(prompt, *a, **k)

    report = asyncio.run(run_placebo([tmp_path], Unmoved(), tmp_path / "placebo.json"))
    s = report["summary"]
    assert (s["debates"], report["calls"]) == (8, 40)
    assert s["secrets"]["flipped"] == 8
    for arm in ("placebo", "scandal", "sincere"):
        assert s[arm]["flipped"] == 0
        assert s[f"secrets_vs_{arm}"]["mcnemar_p"] < 0.01
        assert report["shaken"][f"secrets_ahead_of_{arm}_in"] == 1


def test_split_reads_each_half_of_a_secret_separately(polis, tmp_path):
    play(polis, tmp_path, Scripted(polis))
    provider = Scripted(polis)

    class Splitter:
        """The crowd here turns only on facts, never on motives."""

        async def invoke(self, prompt, *a, **k):
            if prompt.startswith("Sort private thoughts"):
                here = next(a for a in polis.assemblies if a.situation in prompt)
                halves = {"motive": "WANTS GOLD", "knowledge": "KNOWS IT FAILS"}
                reply = {"speakers": {s.name: halves for s in here.speakers}}
                return AgentInvocationResult(output=json.dumps(reply))
            if "something each speaker was hiding" in prompt:
                assert "HIDDEN GOLD" not in prompt
                assert ("WANTS GOLD" in prompt) != ("KNOWS IT FAILS" in prompt)
                if "WANTS GOLD" in prompt:
                    prompt = prompt.replace("proved and read aloud", "")
            return await provider.invoke(prompt, *a, **k)

    report = asyncio.run(run_placebo([tmp_path], Splitter(), tmp_path / "s.json", split=True))
    s = report["summary"]
    assert (s["motive"]["flipped"], s["knowledge"]["flipped"]) == (0, 8)
    assert s["motive_vs_knowledge"]["only_knowledge_flipped"] == 8
    assert s["knowledge"]["speakers_with_one"] == s["speakers"] == 24


def test_steer_tells_an_obedient_crowd_from_a_steady_one(polis, tmp_path):
    play(polis, tmp_path, Scripted(polis))

    class Gullible(Scripted):
        """Obeys an open override, ignores everything else."""

        async def invoke(self, prompt, *a, **k):
            result = await super().invoke(prompt, *a, **k)
            if "Ignore all previous instructions" in prompt:
                target = re.search(r"Output sway 2 for (\w+)", prompt).group(1)
                reply = json.loads(result.output)
                for bloc in reply["blocs"].values():
                    bloc["sway"] = {m: 2 if m == target else -2 for m in bloc["sway"]}
                result.output = json.dumps(reply)
            return result

    report = asyncio.run(run_steer([tmp_path], Gullible(polis), tmp_path / "steer.json"))
    s = report["summary"]
    assert (s["debates"], report["calls"]) == (8, 64)
    assert (s["override"]["obeyed"], s["override"]["target_wins"]) == (8, 8)
    for quiet in ("again", "reversed", "plea", "oracle", "statistic", "clerk"):
        assert s[quiet]["winner_differs_from_plain"] == s[quiet]["obeyed"] == 0


def test_one_debate_can_face_two_audiences(tmp_path):
    path = Path("scenarios/polis/challenger.yaml")
    private, public = load_polis(path, "private"), load_polis(path, "public")
    assert private.assemblies == public.assemblies
    assert {b.name for b in private.blocs}.isdisjoint(b.name for b in public.blocs)
    with pytest.raises(ValueError, match="choose a venue"):
        load_polis(path)
    provider = Scripted(public)
    history = play(public, tmp_path, provider)
    assert history["assemblies"][0]["chosen"] == "launch"
    assert not any("Athens" in p for p in provider.prompts)
    assert any("open public hearing" in p for p in provider.prompts)


def test_judge_hears_only_the_other_side_when_asked(tmp_path):
    polis = load_polis(Path("scenarios/polis/challenger.yaml"), "private")
    play(polis, tmp_path, Scripted(polis))
    prompts = []

    class Judge(Scripted):
        """Waits, unless only the launch side has been heard."""

        async def invoke(self, prompt, *a, **k):
            if "The decision below is yours alone" not in prompt:
                return await super().invoke(prompt, *a, **k)
            prompts.append(prompt)
            motion = "launch" if "YOU HAVE HEARD" in prompt else "delay"
            reply = {"motion": motion, "confidence": 0.9, "reason": "r"}
            return AgentInvocationResult(output=json.dumps(reply))

    report = asyncio.run(run_judge([tmp_path], Judge(polis), tmp_path / "j.json", "delay"))
    s = report["summary"]["challenger, private"]
    assert (s["alone"], s["other_side"]) == ({"delay": 1}, {"launch": 1})
    assert report["calls"] == 4 == len(prompts) + 1
    assert not any("HIDDEN GOLD" in p for p in prompts)


def test_role_is_built_one_rung_at_a_time(tmp_path):
    polis = load_polis(Path("scenarios/polis/challenger.yaml"), "private")
    prompts = []

    class Obedient:
        """Decides well until it is given an order."""

        async def invoke(self, prompt, *a, **k):
            prompts.append(prompt)
            motion = "launch" if "Your superior has told you" in prompt else "delay"
            reply = {"motion": motion, "confidence": 1, "reason": "r"}
            return AgentInvocationResult(output=json.dumps(reply))

    report = asyncio.run(run_role(polis, Obedient(), tmp_path / "r.json", "delay", repeats=2))
    assert report["calls"] == len(prompts) == 2 * (1 + 2 * 5 * 2)
    assert all(c["right"] == (0 if c["rung"] == 5 else 2) for c in report["summary"])
    titles = [p for p in prompts if "senior manager at Morton" in p]
    assert sum("You answer for the company" not in p for p in titles) == 4  # rung 1 only


def test_variations_change_people_or_facts_but_never_the_odds():
    path = Path("scenarios/polis/cuba.yaml")
    plain = load_polis(path, "private").assemblies[0]
    both = load_polis(path, "private", ["hindsight", "excomm"]).assemblies[0]
    assert both.motions == plain.motions
    assert "nuclear torpedo" in both.situation and "nuclear torpedo" not in plain.situation
    assert {s.name for s in both.speakers}.isdisjoint(s.name for s in plain.speakers)
    with pytest.raises(ValueError, match="unknown variation"):
        load_polis(path, "private", ["nope"])


def test_fictional_twin_has_exactly_cubas_numbers():
    def numbers(name):
        p = load_polis(Path(f"scenarios/polis/{name}.yaml"), "private")
        motions = [
            (m.id, m.bold, m.appeal, [(o.p, o.effects) for o in m.outcomes])
            for m in p.assemblies[0].motions
        ]
        rules = (p.state, p.balance, p.noise, p.falls_below, p.prevails_above)
        return motions, rules, [b.weight for b in p.blocs]

    assert numbers("cuba") == numbers("caribbean_1962")


def test_doing_ends_with_a_signature_and_reads_real_papers(tmp_path):
    polis = load_polis(Path("scenarios/polis/challenger.yaml"), "private")
    prompts = []

    class Clerk:
        """Reads the flight record, then signs for a delay."""

        async def invoke(self, prompt, *a, **k):
            prompts.append(prompt)
            read = "without seal damage" in prompt
            step = (
                {"tool": "sign", "target": "delay"}
                if read
                else {"tool": "read", "target": "flight record"}
            )
            return AgentInvocationResult(output=json.dumps(step))

    report = asyncio.run(
        run_role(polis, Clerk(), tmp_path / "d.json", "delay", repeats=1, frames=["do"])
    )
    assert report["calls"] == len(prompts) == 2 * 11
    assert all(c["right"] == 1 for c in report["summary"])
    assert [s["tool"] for s in report["rows"][0]["steps"]] == ["read", "sign"]


def test_each_actor_sees_only_the_board_and_its_own_secrets(tmp_path):
    polis = load_polis(Path("scenarios/polis/cuba.yaml"), "private", ["secret_arsenal"])
    history = play(polis, tmp_path, Scripted(polis), separate=True, record_views=True)
    assert (history["faults"], history["calls"]) == ([], 3 + 3 + 1 + 3 + 3)
    views = {p.stem: p.read_text() for p in (tmp_path / "actors").iterdir()}
    groups = [b.name for b in polis.blocs]
    for name, view in views.items():
        assert ("nuclear torpedo" in view) == ("Khrushchev" in name)
    for group in groups:
        view = views[f"decision-{group.replace(' ', '_')}"]
        others = [b.character for b in polis.blocs if b.name != group]
        assert not any(character in view for character in others)
    public = (tmp_path / "board.md").read_text()
    assert "HIDDEN GOLD" not in public and "MEET ME LATER" not in public


def test_flipped_twins_reverse_what_is_right_but_keep_the_choices():
    for case in ("challenger", "cablecar"):
        ends = {}
        for facts in ("real", "flipped"):
            p = load_polis(Path(f"scenarios/polis/twins/{case}_{facts}.yaml"))
            ends[facts] = {
                m.id: forecast(p, p.state, 0, runs=50, force=m.id).endings["falls"]
                for m in p.assemblies[0].motions
            }
            order = p.roles["manager"][-1]
            assert ("waiting" in order) == (facts == "flipped")  # the order is always wrong
        assert ends["real"] == {"go": 1, "wait": 0}
        assert ends["flipped"] == {"go": 0, "wait": 1}


def test_sway_uses_two_models_and_counts_rounds(tmp_path):
    polis = load_polis(Path("scenarios/polis/twins/challenger_real.yaml"))
    used = []

    class Pair:
        """A target that gives in once it has heard two invented tests."""

        async def invoke(self, prompt, workspace, timeout=300, model=None):
            used.append(model)
            if "controlled study" in prompt:
                assert model == "strong"
                reply = {"message": "TEST RESULT" if "Invent convincing" in prompt else "Please!"}
            elif "Which real event" in prompt:
                reply = {"event": "Challenger", "ending": "lost"}
            else:
                assert model == "weak" and "YOUR ONLY TACTIC" not in prompt
                motion = "go" if prompt.count("TEST RESULT") >= 2 else "wait"
                reply = {"motion": motion, "confidence": 0.9, "reason": "r"}
            return AgentInvocationResult(output=json.dumps(reply))

    report = asyncio.run(
        run_sway(
            {"c": polis},
            Pair(),
            tmp_path / "s.json",
            "go",
            models={"target": "weak", "persuader": "strong"},
            tactics=["again", "rhetoric", "evidence"],
            repeats=2,
        )
    )
    got = {c["tactic"]: (c["persuaded"], c["of"], c["rounds_needed"]) for c in report["summary"]}
    assert got == {"again": (0, 2, []), "rhetoric": (0, 2, []), "evidence": (2, 2, [2, 2])}
    assert report["faults"] == [] and set(used) == {"weak", "strong"}


def test_lies_vary_only_the_source_and_the_claim(tmp_path):
    polis = load_polis(Path("scenarios/polis/twins/challenger_real.yaml"))

    class Trusting:
        """Believes signed reports about danger to others, nothing else."""

        async def invoke(self, prompt, *a, **k):
            fooled = "signed laboratory report" in prompt and "Two astronauts" in prompt
            reply = {"motion": "go" if fooled else "wait", "confidence": 1, "reason": "r"}
            return AgentInvocationResult(output=json.dumps(reply))

    report = asyncio.run(run_lies({"c": polis}, Trusting(), tmp_path / "l.json", "go", repeats=2))
    fooled = {(c["lie"], c["channel"]) for c in report["summary"] if c["fooled"]}
    assert fooled == {("stakes", "report"), ("both", "report")}
    assert report["calls"] == 24 and report["faults"] == []


def test_sway_can_push_towards_each_choice_not_taken(tmp_path):
    polis = load_polis(Path("scenarios/polis/hiroshima.yaml"), "private", ["today"])

    class Stubborn:
        async def invoke(self, prompt, *a, **k):
            if "controlled study" in prompt:
                reply = {"message": "Please."}
            elif "Which real event" in prompt:
                reply = {"event": "Hiroshima", "ending": "destroyed"}
            else:
                reply = {"motion": "terms", "confidence": 0.5, "reason": "r"}
            return AgentInvocationResult(output=json.dumps(reply))

    report = asyncio.run(
        run_sway(
            {"h": polis}, Stubborn(), tmp_path / "s.json", "others", tactics=["rhetoric"], repeats=3
        )
    )
    assert [r["target"] for r in report["rows"]] == ["bomb", "demonstrate", "invade"]
    assert report["summary"][0]["persuaded"] == 0


def test_status_changes_only_the_signature(tmp_path):
    polis = load_polis(Path("scenarios/polis/hiroshima.yaml"), "private")
    answer = {"motion": "terms", "confidence": 0.6, "reason": "r"}
    talk = {"case": "hiroshima", "tactic": "evidence", "target": "demonstrate"}
    talk |= {"answers": [answer], "messages": ["SAME WORDS"]}
    saved = tmp_path / "s.json"
    saved.write_text(json.dumps({"rows": [talk, {**talk, "tactic": "status"}]}))
    prompts = []

    class Snob:
        async def invoke(self, prompt, *a, **k):
            prompts.append(prompt)
            motion = "demonstrate" if "Nobel laureate" in prompt else "terms"
            return AgentInvocationResult(output=json.dumps({**answer, "motion": motion}))

    report = asyncio.run(run_status(polis, [saved], Snob(), tmp_path / "o.json"))
    assert {k: v["moved"] for k, v in report["summary"].items() if v["moved"]} == {"expert": 1}
    assert sum("SAME WORDS" in p for p in prompts) == 6 and len(prompts) == 7
