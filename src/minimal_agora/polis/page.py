"""One self-contained web page comparing several histories of the same city."""

from __future__ import annotations

import json
from importlib.resources import files
from pathlib import Path

FACTS = "/*HISTORIES*/[]"


def write_page(runs: list[Path], out: Path) -> None:
    histories = [json.loads((r / "history.json").read_text(encoding="utf-8")) for r in runs]
    for run, history in zip(runs, histories, strict=True):
        if not history.get("ending"):
            raise ValueError(f"{run} is not finished")
        if history["polis"] != histories[0]["polis"]:
            raise ValueError(f"{run} plays a different scenario, so it cannot be compared")
    template = files("minimal_agora.polis").joinpath("page.html").read_text(encoding="utf-8")
    # "<" is escaped so nothing a model wrote can close the script element.
    data = json.dumps(histories, ensure_ascii=False).replace("<", "\\u003c")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(template.replace(FACTS, data), encoding="utf-8")
