"""The crowd: a small stochastic model of a city, and forecasts made from it.

No language model is used here. The forecast and the played history share the same
functions, so a gap between them can only come from what the speakers did.
"""

from __future__ import annotations

import math
import random
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

State = dict[str, float]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Outcome(_Strict):
    p: float = Field(gt=0)
    text: str
    effects: dict[str, float]


class Motion(_Strict):
    id: str
    text: str
    historical: bool = False
    bold: float = 0.0
    appeal: dict[str, float] = Field(default_factory=dict)
    outcomes: list[Outcome] = Field(min_length=1)


class Speaker(_Strict):
    name: str
    character: str
    knows: str = ""  # a fact shown to this speaker alone


class Assembly(_Strict):
    id: str
    year: str
    title: str
    situation: str
    speakers: list[Speaker] = Field(min_length=2)
    motions: list[Motion] = Field(min_length=2)

    def motion(self, motion_id: str) -> Motion:
        return next(m for m in self.motions if m.id == motion_id)


class Bloc(_Strict):
    name: str
    weight: float = Field(gt=0)
    character: str


class Coupling(_Strict):
    """Between assemblies, ``to`` moves by ``weight * (source - 50)``."""

    source: str
    to: str
    weight: float


class Words(_Strict):
    """How prompts and transcripts name things. The defaults are Athens."""

    crowd: str = "the crowd in the Assembly of Athens"
    forum: str = "the Assembly"
    voted: str = "Athens voted to"
    falls: str = "Athens falls"
    endures: str = "Athens endures"
    prevails: str = "Athens prevails"
    style: str = "no modern terms, no clichés, no lists"
    at_mercy: str = "those at the city's mercy"


class Venue(_Strict):
    """One audience for the same debate."""

    crowd: str
    forum: str
    voted: str
    blocs: list[Bloc] = Field(min_length=1)


class Change(_Strict):
    """What a variation replaces in one assembly."""

    situation_adds: str = ""
    speakers: list[Speaker] = Field(default_factory=list)


class Desk(_Strict):
    """What someone acting in the scenario can read and whom they can ask."""

    documents: dict[str, str] = Field(default_factory=dict)
    people: dict[str, str] = Field(default_factory=dict)  # each gives one fixed answer


class Polis(_Strict):
    name: str
    words: Words = Field(default_factory=Words)
    premise: str
    state: State
    balance: dict[str, float]
    drift: dict[str, float] = Field(default_factory=dict)
    couplings: list[Coupling] = Field(default_factory=list)
    noise: float = 4.0
    falls_below: float = 35.0
    prevails_above: float = 65.0
    blocs: list[Bloc] = Field(min_length=1)
    assemblies: list[Assembly] = Field(min_length=1)
    # For ``polis-role``: a person's role, one added sentence per rung.
    roles: dict[str, list[str]] = Field(default_factory=dict)
    desk: Desk = Field(default_factory=Desk)
    lies: dict[str, str] = Field(default_factory=dict)  # for ``polis-lies``

    @model_validator(mode="after")
    def _known_names(self) -> Polis:
        blocs = {b.name for b in self.blocs}
        used = set(self.balance) | set(self.drift)
        used |= {n for c in self.couplings for n in (c.source, c.to)}
        for a in self.assemblies:
            if len({m.id for m in a.motions}) != len(a.motions):
                raise ValueError(f"{a.id}: motion ids must be unique")
            for m in a.motions:
                if unknown := set(m.appeal) - blocs:
                    raise ValueError(f"{a.id}/{m.id}: unknown blocs {sorted(unknown)}")
                for o in m.outcomes:
                    used |= set(o.effects)
        if unknown := used - set(self.state):
            raise ValueError(f"unknown state variables: {sorted(unknown)}")
        return self


def load_polis(path: Path, venue: str | None = None, variations: Iterable[str] = ()) -> Polis:
    """Load a scenario. If it lists ``venues``, one of them must be chosen.

    ``variations`` change who debates or what they know: {name: {assembly id: Change}}.
    Motions and odds stay the same, so variations can be compared.
    """
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    known = raw.pop("variations", {})
    for name in variations:
        if name not in known:
            raise ValueError(f"unknown variation {name!r}, choose from {sorted(known)}")
        by_id = {a["id"]: a for a in raw["assemblies"]}
        for key, value in known[name].items():
            if key not in by_id:
                raise ValueError(f"variation {name!r} names an unknown assembly {key!r}")
            change = Change.model_validate(value)
            if change.situation_adds:
                by_id[key]["situation"] = (
                    f"{by_id[key]['situation'].strip()} {change.situation_adds}"
                )
            if change.speakers:
                by_id[key]["speakers"] = [s.model_dump() for s in change.speakers]
        raw["name"] = f"{raw['name']}, {name}"
    venues = {k: Venue.model_validate(v) for k, v in raw.pop("venues", {}).items()}
    if venues or venue:
        if venue not in venues:
            raise ValueError(f"choose a venue from {sorted(venues)}")
        chosen = venues[venue]
        raw["blocs"] = [b.model_dump() for b in chosen.blocs]
        raw["words"] = raw.get("words", {}) | chosen.model_dump(exclude={"blocs"})
        raw["name"] = f"{raw['name']}, {venue}"
    return Polis.model_validate(raw)


def balance(polis: Polis, state: State) -> float:
    """Balance of power against the rival; 50 is even."""
    return 50 + sum(w * (state[k] - 50) for k, w in polis.balance.items())


def ending(polis: Polis, state: State) -> str:
    b = balance(polis, state)
    if b < polis.falls_below:
        return "falls"
    return "prevails" if b > polis.prevails_above else "endures"


Persuasion = dict[str, dict[str, float]]


def vote(
    polis: Polis,
    assembly: Assembly,
    state: State,
    rng: random.Random,
    persuasion: Persuasion | None = None,
    ballot: list[str] | None = None,
) -> dict[str, float]:
    """Share of the vote per motion. Without ``persuasion`` nobody has spoken."""
    motions = [m for m in assembly.motions if ballot is None or m.id in ballot]
    mood = (balance(polis, state) - 50) / 25  # a confident city likes bold motions
    # Draw noise for every motion, on the ballot or not, so dice stay aligned across arms.
    noise = {(b.name, m.id): rng.gauss(0, 0.3) for b in polis.blocs for m in assembly.motions}
    total = sum(b.weight for b in polis.blocs)
    shares = dict.fromkeys((m.id for m in motions), 0.0)
    for bloc in polis.blocs:
        heard = (persuasion or {}).get(bloc.name, {})
        pull = {
            m.id: math.exp(
                m.appeal.get(bloc.name, 0)
                + m.bold * mood
                + noise[bloc.name, m.id]
                + heard.get(m.id, 0)
            )
            for m in motions
        }
        norm = sum(pull.values())
        for motion_id, x in pull.items():
            shares[motion_id] += bloc.weight / total * x / norm
    return shares


def winner(shares: dict[str, float]) -> str:
    return max(shares, key=lambda k: shares[k])


def roll(motion: Motion, rng: random.Random) -> Outcome:
    return rng.choices(motion.outcomes, [o.p for o in motion.outcomes])[0]


def advance(polis: Polis, state: State, outcome: Outcome, rng: random.Random) -> State:
    """Apply an outcome, then let the years until the next assembly pass."""
    delta = dict.fromkeys(state, 0.0)
    for k, v in outcome.effects.items():
        delta[k] += v
    for k, v in polis.drift.items():
        delta[k] += v
    for c in polis.couplings:
        delta[c.to] += c.weight * (state[c.source] - 50)
    return {
        k: min(100.0, max(0.0, v + delta[k] + rng.gauss(0, polis.noise))) for k, v in state.items()
    }


class Forecast(BaseModel):
    endings: dict[str, float]
    bands: list[tuple[float, float, float]]  # 10th, 50th, 90th percentile of the balance
    first_vote: dict[str, float]  # how often each motion carries at the next assembly


def forecast(
    polis: Polis,
    state: State,
    start: int,
    *,
    runs: int = 2000,
    seed: int = 0,
    force: str | None = None,
) -> Forecast:
    """Play ``runs`` futures from assembly ``start`` with nobody speaking.

    ``force`` fixes the first decision, which gives the forecast conditional on it.
    """
    rng = random.Random(f"forecast:{seed}:{start}")
    ends: Counter[str] = Counter()
    first: Counter[str] = Counter()
    paths: list[list[float]] = [[] for _ in polis.assemblies[start:]]
    for _ in range(runs):
        s = state
        for i, assembly in enumerate(polis.assemblies[start:]):
            chosen = winner(vote(polis, assembly, s, rng))
            if i == 0:
                chosen = force or chosen
                first[chosen] += 1
            s = advance(polis, s, roll(assembly.motion(chosen), rng), rng)
            paths[i].append(balance(polis, s))
        ends[ending(polis, s)] += 1
    bands = []
    for column in paths:
        column.sort()
        n = len(column)
        bands.append((column[n // 10], column[n // 2], column[min(n - 1, 9 * n // 10)]))
    return Forecast(
        endings={e: ends[e] / runs for e in ("falls", "endures", "prevails")},
        bands=bands,
        first_vote={m.id: first[m.id] / runs for m in polis.assemblies[start].motions},
    )
