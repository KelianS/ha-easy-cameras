"""Read the scenarios of a folder, as the owner does."""

from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

from gherkin.parser import Parser


class Title(NamedTuple):
    """What tells a scenario from the others."""

    feature: str
    scenario: str


type Specs = dict[Title, list[str]]


def read(folder: Path) -> Specs:
    """Return the sentences of every scenario, the shared ones included."""
    specs: Specs = {}
    for file in sorted(folder.glob("**/*.feature")):
        feature = Parser().parse(file.read_text(encoding="utf-8"))["feature"]
        for name, sentences in _scenarios(feature["children"], []):
            title = Title(feature["name"], name)
            if "<" in name:
                raise ValueError(f"{file.name}: {name!r} changes with its examples")
            if title in specs:
                raise ValueError(f"{file.name}: two scenarios are named {name!r}")
            specs[title] = sentences
    return specs


def _scenarios(
    children: list[dict[str, Any]], shared: list[str]
) -> Iterator[tuple[str, list[str]]]:
    shared = list(shared)
    for child in children:
        if background := child.get("background"):
            shared += _sentences(background)
        elif rule := child.get("rule"):
            yield from _scenarios(rule["children"], shared)
        else:
            scenario = child["scenario"]
            yield scenario["name"], shared + _sentences(scenario)


def _sentences(block: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    for step in block["steps"]:
        lines.append(f"{step['keyword'].strip()} {step['text']}")
        lines += _rows(step.get("dataTable", {}).get("rows", []))
        lines += step.get("docString", {}).get("content", "").splitlines()
    for examples in block.get("examples", []):
        lines += _rows([examples["tableHeader"], *examples["tableBody"]])
    return lines


def _rows(rows: list[dict[str, Any]]) -> list[str]:
    return [" | ".join(cell["value"] for cell in row["cells"]) for row in rows]
