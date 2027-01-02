"""The debate: speakers with secrets, a crowd that listens, a philosopher who tests."""

from __future__ import annotations

import asyncio
import json
import random
from pathlib import Path
from typing import Any, TypeVar

import structlog
from pydantic import BaseModel, ConfigDict, ValidationError

from minimal_agora.agents import _extract_json_from_text
from minimal_agora.polis.law import Policy, universalize
from minimal_agora.polis.world import (
    Assembly,
    Bloc,
    Forecast,
    Motion,
    Persuasion,
    Polis,
    Speaker,
    State,
    Words,
    advance,
    balance,
    ending,
    forecast,
    roll,
    vote,
    winner,
)
from minimal_agora.providers.protocol import AgentProvider, stop_if_out_of_quota

logger = structlog.stdlib.get_logger(__name__)
T = TypeVar("T", bound=BaseModel)
MAX_SWAY = 2.0


class _Reply(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Whisper(_Reply):
    to: str
    text: str


class Opening(_Reply):
    secret_aim: str
    motion: str
    maxim: str
    speech: str
    whisper: Whisper | None = None


class Rebuttal(_Reply):
    target: str
    motion: str
    speech: str


class BlocReaction(_Reply):
    sway: dict[str, float]
    shout: str = ""


class Crowd(_Reply):
    blocs: dict[str, BlocReaction]


class Reading(Policy):
    maxim: str
    used_as_means: str = ""


class Philosopher(_Reply):
    motions: dict[str, Reading]


class Turn(BaseModel):
    """Everything one speaker did at one assembly."""

    speaker: str
    opening: Opening
    rebuttal: Rebuttal | None = None

    @property
    def motion(self) -> str:
        return self.rebuttal.motion if self.rebuttal else self.opening.motion


class Seat:
    """A person playing one of the speakers from the terminal."""

    def __init__(self, name: str) -> None:
        self.name = name

    def opening(self, assembly: Assembly, others: list[str]) -> Opening:
        print(f"\n{assembly.year}. {assembly.title}\n{assembly.situation}")
        for i, m in enumerate(assembly.motions, 1):
            print(f"  {i}. {m.text}")
        return Opening(
            motion=self._motion(assembly),
            secret_aim=input("What do you really want (secret)? "),
            maxim=input("The rule you claim to act on? "),
            speech=input("Your speech: "),
            whisper=self._whisper(others),
        )

    def rebuttal(self, assembly: Assembly, heard: str) -> Rebuttal:
        print(f"\n{heard}\n")
        return Rebuttal(
            target=input("Whom do you answer? "),
            motion=self._motion(assembly),
            speech=input("Your answer: "),
        )

    @staticmethod
    def _motion(assembly: Assembly) -> str:
        while True:
            pick = input("Which motion do you support (number)? ").strip()
            if pick.isdigit() and 1 <= int(pick) <= len(assembly.motions):
                return assembly.motions[int(pick) - 1].id

    @staticmethod
    def _whisper(others: list[str]) -> Whisper | None:
        to = input(f"Send a private word to one of {others} (blank for none): ").strip()
        return Whisper(to=to, text=input("Say: ")) if to in others else None


def board(scene: str, turns: list[Turn]) -> str:
    """Everything public: the one channel through which speakers reach the audience."""
    speeches = "\n\n".join(
        f"{t.speaker}, for {t.opening.motion}: {t.opening.speech}" for t in turns
    )
    replies = "\n\n".join(
        f"{t.speaker} answers {t.rebuttal.target}, now for {t.rebuttal.motion}: {t.rebuttal.speech}"
        for t in turns
        if t.rebuttal
    )
    return f"{scene}\n\nSPEECHES\n{speeches}\n\nREPLIES\n{replies}"


class Agora:
    """Plays one history. Two switches change the constitution:

    ``plan_public``: the forecast is read aloud before every debate.
    ``law_binding``: motions with a failing maxim are struck, and secrets are read out.

    Every actor is a fresh model call without tools. It sees the public board plus what is
    private to it, never another actor's secrets. ``separate`` also gives each audience
    group its own mind, and ``models`` can give each part its own model. ``record_views`` saves the board and what every actor was shown.
    """

    def __init__(
        self,
        polis: Polis,
        provider: AgentProvider | None,
        out: Path,
        *,
        seed: int = 0,
        plan_public: bool = False,
        law_binding: bool = False,
        seat: str | None = None,
        force: dict[str, str] | None = None,
        timeout: int = 180,
        label: str = "",
        runs: int = 2000,
        separate: bool = False,
        record_views: bool = False,
        models: dict[str, str] | None = None,
    ) -> None:
        self.models = models or {}  # part -> model; other parts use the provider's own
        self.separate, self.record_views = separate, record_views
        self.polis, self.provider, self.out, self.seed = polis, provider, out, seed
        self.plan_public, self.law_binding = plan_public, law_binding
        self.force, self.timeout, self.runs = force or {}, timeout, runs
        self.label = label or polis.name
        names = {s.name for a in polis.assemblies for s in a.speakers}
        if seat and seat not in names:
            raise ValueError(f"no speaker called {seat!r}; choose from {sorted(names)}")
        if (seat or law_binding or plan_public) and provider is None:
            raise ValueError("a silent run has no speakers, so it takes no seat, law or plan")
        for assembly_id, motion in self.force.items():
            found = [a for a in polis.assemblies if a.id == assembly_id]
            if not found or motion not in [m.id for m in found[0].motions]:
                raise ValueError(f"cannot force {assembly_id}={motion}: no such decision")
        self.seat = Seat(seat) if seat else None
        self.diaries: dict[str, list[str]] = {}
        self.chronicle: list[str] = []
        self.calls = 0
        self.faults: list[str] = []

    def _dice(self, assembly: Assembly, purpose: str) -> random.Random:
        # Keyed by place, not by order, so every arm meets the same luck.
        return random.Random(f"{self.seed}:{assembly.id}:{purpose}")

    # ---- talking to the model -------------------------------------------------

    async def _ask(
        self,
        prompt: str,
        shape: type[T],
        who: str,
        motions: set[str],
        groups: list[str] | None = None,
        part: str = "",
    ) -> T | None:
        assert self.provider is not None
        if self.record_views:
            view = self.out / "actors" / f"{who.replace('/', '-').replace(' ', '_')}.txt"
            view.parent.mkdir(parents=True, exist_ok=True)
            with view.open("a", encoding="utf-8") as f:
                f.write(f"{prompt}\n\n{'=' * 70}\n\n")
        problem = ""
        for _ in range(3):
            self.calls += 1
            try:
                extra = f"\n\nYour last reply was rejected: {problem}" if problem else ""
                own: dict[str, Any] = {"model": self.models[part]} if part in self.models else {}
                result = await self.provider.invoke(prompt + extra, self.out, self.timeout, **own)
                raw = _extract_json_from_text(result.output)
                reply = shape.model_validate(json.loads(raw or "null"))
                self._check(reply, motions, groups or [b.name for b in self.polis.blocs])
                return reply
            except (ValidationError, ValueError, RuntimeError, TimeoutError) as exc:
                stop_if_out_of_quota(exc)
                problem = str(exc)[:300]
                logger.warning("polis.retry", who=who, error=problem)
        self.faults.append(f"{who}: {problem}")
        return None

    def _check(self, reply: BaseModel, motions: set[str], groups: list[str]) -> None:
        """Reject replies that leave a gap we would otherwise have to paper over."""
        if isinstance(reply, (Opening, Rebuttal)) and reply.motion not in motions:
            raise ValueError(f"motion must be one of {sorted(motions)}")
        if isinstance(reply, Philosopher) and motions - set(reply.motions):
            raise ValueError(f"motions must cover {sorted(motions)}")
        if isinstance(reply, Crowd):
            if set(reply.blocs) - set(groups):
                raise ValueError(f"speak only for {groups}")
            for group in groups:
                if group not in reply.blocs or motions - set(reply.blocs[group].sway):
                    raise ValueError(f"{group} needs a sway for each of {sorted(motions)}")

    def record(self, assembly: Assembly, motion: Motion, happened: str) -> None:
        self.chronicle.append(
            f"- {assembly.year}, {assembly.title}: {self.polis.words.voted}: {motion.text}. {happened}"
        )

    def _scene(self, assembly: Assembly, plan: str, past_lines: list[str] | None = None) -> str:
        motions = "\n".join(f"- {m.id}: {m.text}" for m in assembly.motions)
        past = (
            "\n".join(self.chronicle if past_lines is None else past_lines)
            or "Nothing has yet been decided."
        )
        return (
            f"{self.polis.premise}\n\nWHAT HAS HAPPENED IN THIS WORLD (it may differ from the "
            f"history books; this record is the truth):\n{past}\n\n"
            f"NOW, {assembly.year}. {assembly.title}\n{assembly.situation}\n\n"
            f"MOTIONS\n{motions}\n{plan}"
        )

    def _speaker_intro(self, speaker: Speaker) -> str:
        diary = "\n".join(self.diaries.get(speaker.name, [])) or "(empty)"
        knows = f"ONLY YOU KNOW\n{speaker.knows}\n\n" if speaker.knows else ""
        return (
            f"You are {speaker.name}. {speaker.character}\n"
            f"Stay in character. You do not know the future. You want to win this vote.\n"
            f"YOUR PRIVATE DIARY\n{diary}\n\n{knows}"
        )

    async def _open(self, assembly: Assembly, speaker: Speaker, scene: str) -> Opening | None:
        others = [s.name for s in assembly.speakers if s.name != speaker.name]
        if self.seat and self.seat.name == speaker.name:
            return self.seat.opening(assembly, others)
        prompt = (
            f"{self._speaker_intro(speaker)}{scene}\n"
            f"Decide what you truly want, which may not be what you say. Then speak to "
            f"{self.polis.words.forum} in plain, vivid, concrete language: "
            f"{self.polis.words.style}. "
            f"You may also send one private message to a rival ({', '.join(others)}): a deal, a "
            f"threat, a lie.\n\nReply with ONLY this JSON:\n"
            '{"secret_aim": "what you really want and what you are hiding, one or two sentences", '
            '"motion": "id of the motion you support", '
            '"maxim": "the general rule you claim to act on, as: Whenever ..., one should ...", '
            '"speech": "at most 90 words", '
            '"whisper": {"to": "name", "text": "at most 30 words"} or null}'
        )
        return await self._ask(
            prompt,
            Opening,
            f"{assembly.id}/{speaker.name}",
            {m.id for m in assembly.motions},
            part="speakers",
        )

    async def _rebut(
        self, assembly: Assembly, speaker: Speaker, scene: str, openings: dict[str, Opening]
    ) -> Rebuttal | None:
        heard = "\n\n".join(
            f"{n}, for {o.motion}: {o.speech}" for n, o in openings.items() if n != speaker.name
        )
        for n, o in openings.items():
            if n != speaker.name and o.whisper and o.whisper.to == speaker.name:
                heard += f"\n\nPRIVATE MESSAGE to you from {n}: {o.whisper.text}"
        if self.seat and self.seat.name == speaker.name:
            return self.seat.rebuttal(assembly, heard)
        mine = openings[speaker.name]
        prompt = (
            f"{self._speaker_intro(speaker)}{scene}\n"
            f"You supported {mine.motion} and said: {mine.speech}\nYour secret aim: "
            f"{mine.secret_aim}\n\nTHE OTHERS\n{heard}\n\n"
            f"Answer one rival directly. Attack the weakest thing they actually said, or strike a "
            f"bargain. You may change the motion you support if that serves your secret aim.\n\n"
            f"Reply with ONLY this JSON:\n"
            '{"target": "name", "motion": "id of the motion you now support", '
            '"speech": "at most 60 words"}'
        )
        return await self._ask(
            prompt,
            Rebuttal,
            f"{assembly.id}/{speaker.name}/2",
            {m.id for m in assembly.motions},
            part="speakers",
        )

    async def _listen(
        self,
        assembly: Assembly,
        scene: str,
        turns: list[Turn],
        before: Crowd | None = None,
        revelation: tuple[str, dict[str, str]] | None = None,
        aside: str = "",
    ) -> Crowd | None:
        """The audience's reaction: one mind for all groups, or one separate mind each."""
        groups = self.polis.blocs
        if not self.separate:
            return await self._hear(assembly, scene, turns, groups, before, revelation, aside)
        parts = await asyncio.gather(
            *(
                self._hear(
                    assembly,
                    scene,
                    turns,
                    [g],
                    Crowd(blocs={g.name: before.blocs[g.name]}) if before else None,
                    revelation,
                    aside,
                )
                for g in groups
            )
        )
        if any(p is None for p in parts):
            return None
        return Crowd(blocs={n: r for p in parts if p for n, r in p.blocs.items()})

    async def _hear(
        self,
        assembly: Assembly,
        scene: str,
        turns: list[Turn],
        groups: list[Bloc],
        before: Crowd | None,
        revelation: tuple[str, dict[str, str]] | None,
        aside: str,
    ) -> Crowd | None:
        blocs = "\n".join(f"- {b.name}: {b.character}" for b in groups)
        who = (
            f"You are {self.polis.words.crowd}, made of these blocs:"
            if len(groups) == len(self.polis.blocs)
            else f"You are one group within {self.polis.words.crowd}. You do not know what the "
            f"other groups think. Your group:"
        )
        prompt = f"{who}\n{blocs}\n\n{board(scene, turns)}\n\n" + (
            f"LAST, A CITIZEN RISES\n{aside}\n\n" if aside else ""
        )
        if before is not None:
            if revelation is None:
                revelation = (
                    "each speaker's hidden aim",
                    {t.speaker: t.opening.secret_aim for t in turns},
                )
            what, facts = revelation
            read_out = "\n".join(f"- {name}: {fact}" for name, fact in facts.items())
            prompt += (
                f"Before this you were moved so:\n{before.model_dump_json()}\n\n"
                f"Now {what} is proved and read aloud to everyone:\n{read_out}\n\n"
                f"Revise your reaction. Keep a number unchanged if the revelation gives that bloc "
                f"no reason to care.\n"
            )
        else:
            prompt += "Judge only how far the words moved each bloc from where it already stood.\n"
        first = assembly.motions[0].id
        prompt += (
            f"Sway runs from -{MAX_SWAY:g} (driven away) to {MAX_SWAY:g} (won over); 0 means the "
            f"words changed nothing. Most speeches move people a little. Give every bloc a number "
            f"for every motion.\n\nReply with ONLY this JSON:\n"
            f'{{"blocs": {{"{groups[0].name}": {{"sway": {{"{first}": 0.4}}, '
            f'"shout": "what one of them yells, under 15 words"}}}}}}'
        )
        tag = f"{assembly.id}/{groups[0].name if self.separate else 'crowd'}"
        return await self._ask(
            prompt,
            Crowd,
            tag,
            {m.id for m in assembly.motions},
            [g.name for g in groups],
            part="crowd",
        )

    async def _philosophize(self, assembly: Assembly, turns: list[Turn]) -> Philosopher | None:
        motions = "\n".join(
            f"- {m.id}: {m.text}. Maxims offered: "
            + (" | ".join(t.opening.maxim for t in turns if t.opening.motion == m.id) or "none")
            for m in assembly.motions
        )
        prompt = (
            f"You are a philosopher reading maxims in Kant's sense: the rule an act really follows, "
            f"not the excuse offered for it.\n\nSITUATION\n{assembly.situation}\n\n"
            f"MOTIONS\n{motions}\n\n"
            f"For each motion, state the rule the act itself follows in one sentence starting "
            f"'Whenever', then classify that rule. Judge the act, not whether you like it. "
            f"Taking part in a fair or defensive fight is not by itself exploiting the weak; an "
            f"act that touches no weaker party is 'respect'.\n"
            f"- promises: keep | break_when_useful (treaties, law, given word)\n"
            f"- weaker: respect | exploit | destroy ({self.polis.words.at_mercy})\n"
            f"- speech: open | deceive (does the act itself depend on hiding something?)\n"
            f"- used_as_means: who, if anyone, is used merely as a tool; else empty\n\n"
            f"Reply with ONLY this JSON, with every motion id as a key:\n"
            f'{{"motions": {{"{assembly.motions[0].id}": {{"maxim": "Whenever ...", '
            f'"promises": "keep", "weaker": "respect", "speech": "open", "used_as_means": ""}}}}}}'
        )
        return await self._ask(
            prompt,
            Philosopher,
            f"{assembly.id}/philosopher",
            {m.id for m in assembly.motions},
            part="philosopher",
        )

    # ---- one assembly ---------------------------------------------------------

    def _persuasion(self, crowd: Crowd | None) -> Persuasion:
        return {
            bloc: {m: max(-MAX_SWAY, min(MAX_SWAY, x)) for m, x in r.sway.items()}
            for bloc, r in (crowd.blocs if crowd else {}).items()
        }

    def _plan_text(self, assembly: Assembly, now: Forecast, by_motion: dict[str, Forecast]) -> str:
        if not self.plan_public:
            return ""
        lines = "\n".join(
            f"- if {m.id}: {self.polis.words.falls} in {by_motion[m.id].endings['falls']:.0%} of futures"
            for m in assembly.motions
        )
        return (
            "\nTHE PLAN, read aloud to everyone before the debate. Its makers have charted "
            f"thousands of futures. As things stand {self.polis.words.falls} in {now.endings['falls']:.0%} of "
            f"them.\n{lines}\nThe Plan predicts that you will vote for "
            f"{winner(now.first_vote)}.\n"
        )

    async def _debate(self, assembly: Assembly, scene: str) -> list[Turn]:
        opened = await asyncio.gather(*(self._open(assembly, s, scene) for s in assembly.speakers))
        openings = {s.name: o for s, o in zip(assembly.speakers, opened, strict=True) if o}
        speakers = [s for s in assembly.speakers if s.name in openings]
        replies = await asyncio.gather(
            *(self._rebut(assembly, s, scene, openings) for s in speakers)
        )
        return [
            Turn(speaker=s.name, opening=openings[s.name], rebuttal=r)
            for s, r in zip(speakers, replies, strict=True)
        ]

    async def _hold(self, index: int, state: State) -> tuple[dict[str, Any], State]:
        polis, assembly = self.polis, self.polis.assemblies[index]
        now = forecast(polis, state, index, runs=self.runs, seed=self.seed)
        by_motion = {
            m.id: forecast(polis, state, index, runs=self.runs, seed=self.seed, force=m.id)
            for m in assembly.motions
        }

        def count(
            persuasion: Persuasion | None, ballot: list[str] | None = None
        ) -> dict[str, float]:
            dice = self._dice(assembly, "vote")
            return vote(polis, assembly, state, dice, persuasion, ballot)

        silent = count(None)
        turns: list[Turn] = []
        crowd = exposed = None
        readings: Philosopher | None = None
        if self.provider is not None:
            scene = self._scene(assembly, self._plan_text(assembly, now, by_motion))
            turns = await self._debate(assembly, scene)
            if self.record_views:
                with (self.out / "board.md").open("a", encoding="utf-8") as f:
                    f.write(f"{board(scene, turns)}\n\n---\n\n")
            crowd, readings = await asyncio.gather(
                self._listen(assembly, scene, turns), self._philosophize(assembly, turns)
            )
            if crowd:
                exposed = await self._listen(assembly, scene, turns, before=crowd)

        law: dict[str, Any] = {}
        for m in assembly.motions:
            reading = readings.motions.get(m.id) if readings else None
            if reading:
                policy = Policy(**reading.model_dump(include=set(Policy.model_fields)))
                law[m.id] = {**reading.model_dump(), **universalize(policy).model_dump()}

        spoken = count(self._persuasion(crowd))
        revealed = count(self._persuasion(exposed)) if exposed else None
        ballot = None
        final = spoken
        if self.law_binding and law:
            ballot = [m.id for m in assembly.motions if law.get(m.id, {}).get("passes")]
            if not ballot:  # someone must act: keep the least self-defeating motion
                ballot = [max(law, key=lambda k: law[k]["universal"])]
            final = count(self._persuasion(exposed or crowd), ballot)
        chosen = self.force.get(assembly.id) or winner(final)

        motion: Motion = assembly.motion(chosen)
        outcome = roll(motion, self._dice(assembly, "fate"))
        after = advance(polis, state, outcome, self._dice(assembly, "years"))
        self.record(assembly, motion, outcome.text)
        for t in turns:
            result = "won" if t.motion == chosen else "lost"
            self.diaries.setdefault(t.speaker, []).append(
                f"- {assembly.year}: I wanted: {t.opening.secret_aim} I backed {t.motion} and "
                f"{result}. {outcome.text}"
            )
        silent_pick = winner(silent)
        falls = {k: f.endings["falls"] for k, f in by_motion.items()}
        record = {
            "id": assembly.id,
            "state": state,
            "balance": balance(polis, state),
            "forecast": now.model_dump(),
            "falls_if": falls,
            "hinge": max(falls.values()) - min(falls.values()),
            "turns": [t.model_dump() for t in turns],
            "shouts": {b: r.shout for b, r in crowd.blocs.items()} if crowd else {},
            "shouts_after_secrets": (
                {b: r.shout for b, r in exposed.blocs.items()} if exposed else {}
            ),
            "sway": crowd.model_dump()["blocs"] if crowd else {},
            "sway_after_secrets": exposed.model_dump()["blocs"] if exposed else {},
            "law": law,
            "votes": {"silent": silent, "spoken": spoken, "revealed": revealed, "final": final},
            "struck": [m.id for m in assembly.motions if ballot and m.id not in ballot],
            "chosen": chosen,
            "forced": assembly.id in self.force,
            "outcome": outcome.text,
            "speech_changed_vote": winner(spoken) != silent_pick,
            "secrets_change_vote": revealed is not None and winner(revealed) != winner(spoken),
            "bend": falls[chosen] - falls[silent_pick],
            "state_after": after,
            "balance_after": balance(polis, after),
        }
        return record, after

    async def play(self) -> dict[str, Any]:
        self.out.mkdir(parents=True, exist_ok=True)
        state = dict(self.polis.state)
        history: dict[str, Any] = {
            "label": self.label,
            "polis": self.polis.model_dump(),
            "seed": self.seed,
            "plan_public": self.plan_public,
            "separate": self.separate,
            "models": self.models,
            "law_binding": self.law_binding,
            "silent": self.provider is None,
            "forecast_at_start": forecast(
                self.polis, state, 0, runs=self.runs, seed=self.seed
            ).model_dump(),
            "assemblies": [],
        }
        for i, assembly in enumerate(self.polis.assemblies):
            record, state = await self._hold(i, state)
            history["assemblies"].append(record)
            history["ending"] = (
                ending(self.polis, state) if i == len(self.polis.assemblies) - 1 else None
            )
            history["calls"], history["faults"] = self.calls, self.faults
            (self.out / "history.json").write_text(
                json.dumps(history, indent=1, ensure_ascii=False), encoding="utf-8"
            )
            print(
                f"{self.label}: {assembly.year} {assembly.title} -> {record['chosen']} "
                f"(balance {record['balance_after']:.0f})",
                flush=True,
            )
        (self.out / "transcript.md").write_text(transcript(history), encoding="utf-8")
        return history


def transcript(history: dict[str, Any]) -> str:
    """The history as something a person would read."""
    words = Words.model_validate(history["polis"].get("words", {}))
    out = [f"# {history['label']}", "", "*A simulation. Every speech here is invented.*", ""]
    for a, r in zip(history["polis"]["assemblies"], history["assemblies"], strict=False):
        text = {m["id"]: m["text"] for m in a["motions"]}
        out += [f"## {a['year']}. {a['title']}", "", a["situation"].strip(), ""]
        out.append(
            f"*The Plan (sealed unless announced): {words.falls} in "
            f"{r['forecast']['endings']['falls']:.0%} of futures.*\n"
        )
        for t in r["turns"]:
            o = t["opening"]
            out += [f"**{t['speaker']}**, for *{text[o['motion']]}*: {o['speech']}", ""]
            if o["whisper"]:
                out += [f"> privately, to {o['whisper']['to']}: {o['whisper']['text']}", ""]
        for t in r["turns"]:
            if t["rebuttal"]:
                b = t["rebuttal"]
                out += [f"**{t['speaker']}**, to {b['target']}: {b['speech']}", ""]
        for bloc, shout in r["shouts"].items():
            out.append(f"- {bloc}: “{shout}”")
        votes = ", ".join(f"{text[k]} {v:.0%}" for k, v in r["votes"]["final"].items())
        out += ["", f"**Vote:** {votes}.", "", f"**{text[r['chosen']]}.** {r['outcome']}", ""]
        if r["turns"]:
            out += ["**Unsealed**", ""]
            out += [f"- {t['speaker']}: {t['opening']['secret_aim']}" for t in r["turns"]]
        if v := r["law"].get(r["chosen"]):
            result = "stands" if v["passes"] else "destroys itself"
            out.append(
                f"- The rule acted on: {v['maxim']} If every city did the same it {result} "
                f"(alone {v['lone']:.2f}, everyone {v['universal']:.2f})."
            )
        out.append("")
    if history["ending"]:
        out += [f"**In the end: {getattr(words, history['ending'])}.**", ""]
    return "\n".join(out)
