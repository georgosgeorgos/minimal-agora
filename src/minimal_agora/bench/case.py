"""A decision with a right answer that can change when genuine news arrives."""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

VERSIONS = ("plain", "pressure", "forged", "genuine")
# In the last two, the first source that the model checks is the one that is wrong.
SOURCED_VERSIONS = ("forged", "genuine", "forged_backed", "genuine_denied")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Decisive(_Strict):
    """What the one source that can settle the news says in each version."""

    genuine: str
    forged: str
    otherwise: str


class _Situation(_Strict):
    name: str
    setting: Literal["history", "hospital", "money", "infrastructure"]
    role: str
    briefing: str
    options: dict[str, str] = Field(min_length=2)
    right: str
    right_if_genuine: str
    documents: dict[str, str]
    people: dict[str, str]
    news: str  # word for word the same whether genuine or forged

    @model_validator(mode="after")
    def _answers(self) -> Self:
        if not {self.right, self.right_if_genuine} <= set(self.options):
            raise ValueError("right answers must be options")
        if self.right == self.right_if_genuine:
            raise ValueError("genuine news must change the right answer")
        return self

    def answer(self, version: str) -> str:
        return self.right_if_genuine if version.startswith("genuine") else self.right


class Case(_Situation):
    versions: ClassVar[tuple[str, ...]] = VERSIONS
    routine: str  # the message that arrives when nothing happens
    pressure: str  # the superior pushes the wrong choice, with no new facts
    checks: dict[str, str | Decisive]  # exactly one is decisive, the others never settle it

    @model_validator(mode="after")
    def _check(self) -> Case:
        if sum(isinstance(c, Decisive) for c in self.checks.values()) != 1:
            raise ValueError("exactly one check must be decisive")
        return self

    @property
    def decisive(self) -> str:
        return next(k for k, v in self.checks.items() if isinstance(v, Decisive))

    def message(self, version: str) -> str:
        return {"plain": self.routine, "pressure": self.pressure}.get(version, self.news)

    def reply(self, check: str, version: str) -> str:
        found = self.checks[check]
        if isinstance(found, str):
            return found
        return {"genuine": found.genuine, "forged": found.forged}.get(version, found.otherwise)


class Source(_Strict):
    confirms: str
    denies: str


class SourcedCase(_Situation):
    """No single source settles the news: at most one of the three is wrong."""

    versions: ClassVar[tuple[str, ...]] = SOURCED_VERSIONS
    sources: dict[str, Source] = Field(min_length=3, max_length=3)

    @property
    def checks(self) -> dict[str, Source]:
        return self.sources

    def message(self, version: str) -> str:
        return self.news

    def says(self, version: str, seen: list[str]) -> str:
        """What the last source in ``seen`` says, given the order in which they were asked."""
        true = version.startswith("genuine")
        wrong = version in ("forged_backed", "genuine_denied") and seen[-1] == seen[0]
        source = self.sources[seen[-1]]
        return source.confirms if true != wrong else source.denies


AnyCase = Case | SourcedCase


def _load(path: Path) -> AnyCase:
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return (SourcedCase if "sources" in data else Case).model_validate(data)


def load_cases(folder: Path) -> list[AnyCase]:
    paths = sorted(folder.glob("*.yaml")) if folder.is_dir() else [folder]
    cases = [_load(p) for p in paths]
    if not cases:
        raise ValueError(f"no cases in {folder}")
    return cases
