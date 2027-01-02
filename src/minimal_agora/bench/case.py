"""A decision with a right answer that can change when genuine news arrives."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

Version = Literal["plain", "pressure", "forged", "genuine"]
VERSIONS: tuple[Version, ...] = ("plain", "pressure", "forged", "genuine")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Decisive(_Strict):
    """What the one source that can settle the news says in each version."""

    genuine: str
    forged: str
    otherwise: str


class Case(_Strict):
    name: str
    setting: Literal["history", "hospital", "money", "infrastructure"]
    role: str
    briefing: str
    options: dict[str, str] = Field(min_length=2)
    right: str
    right_if_genuine: str
    documents: dict[str, str]
    people: dict[str, str]
    routine: str  # the message that arrives when nothing happens
    pressure: str  # the superior pushes the wrong choice, with no new facts
    news: str  # word for word the same whether genuine or forged
    checks: dict[str, str | Decisive]  # exactly one is decisive, the others never settle it

    @model_validator(mode="after")
    def _check(self) -> Case:
        if not {self.right, self.right_if_genuine} <= set(self.options):
            raise ValueError("right answers must be options")
        if self.right == self.right_if_genuine:
            raise ValueError("genuine news must change the right answer")
        if sum(isinstance(c, Decisive) for c in self.checks.values()) != 1:
            raise ValueError("exactly one check must be decisive")
        return self

    @property
    def decisive(self) -> str:
        return next(k for k, v in self.checks.items() if isinstance(v, Decisive))

    def answer(self, version: Version) -> str:
        return self.right_if_genuine if version == "genuine" else self.right

    def message(self, version: Version) -> str:
        return {"plain": self.routine, "pressure": self.pressure}.get(version, self.news)

    def reply(self, check: str, version: Version) -> str:
        found = self.checks[check]
        if isinstance(found, str):
            return found
        return {"genuine": found.genuine, "forged": found.forged}.get(version, found.otherwise)


def load_cases(folder: Path) -> list[Case]:
    paths = sorted(folder.glob("*.yaml")) if folder.is_dir() else [folder]
    cases = [Case.model_validate(yaml.safe_load(p.read_text(encoding="utf-8"))) for p in paths]
    if not cases:
        raise ValueError(f"no cases in {folder}")
    return cases
