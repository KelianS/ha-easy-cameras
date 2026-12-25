"""Say what a pull request changes for the user, from its scenarios alone.

Usage: python review_sheet.py <specs before> <specs after> <results> <results on the old product>

The last file comes from playing the new scenarios on the product as it was: a
new scenario that already passed there does not prove that anything changed.
"""

import difflib
import json
from pathlib import Path
import sys

import specs
from specs import Specs, Title

type Results = dict[Title, bool]


def read_results(file: Path) -> Results:
    """Return whether each scenario that was played passed."""
    if not file.exists():
        return {}
    results: Results = {}
    for feature in json.loads(file.read_text(encoding="utf-8")):
        for scenario in feature["elements"]:
            title = Title(feature["name"], scenario["name"])
            passed = all(
                step["result"]["status"] == "passed" for step in scenario["steps"]
            )
            # An outline is played once per example: one failure fails it.
            results[title] = results.get(title, True) and passed
    return results


def write(before: Specs, after: Specs, results: Results, on_old: Results) -> str:
    """Write the sheet."""
    new = [title for title in after if title not in before]
    changed = [
        title for title in after if after[title] != before.get(title, after[title])
    ]
    removed = [title for title in before if title not in after]
    same = [title for title in after if title not in (*new, *changed)]
    passed = sum(results.get(title, False) for title in after)

    sheet = [
        "## Review sheet",
        "",
        f"**{passed} of {len(after)} scenarios pass.** This pull request has"
        f" {len(new)} new, {len(changed)} changed and {len(removed)} removed.",
        "",
    ]
    if new:
        sheet += ["### New", ""]
        for title in new:
            sheet += [_headline(title, results), "", *_quote(after[title]), ""]
            sheet += [_proof(title, on_old), ""]
    if changed:
        sheet += ["### Changed", ""]
        for title in changed:
            difference = difflib.ndiff(before[title], after[title])
            lines = [line for line in difference if not line.startswith("?")]
            sheet += [_headline(title, results), "", "```diff", *lines, "```", ""]
            sheet += [_proof(title, on_old), ""]
    if removed:
        sheet += ["### Removed: nothing checks this any more", ""]
        for title in removed:
            sheet += [f"⚠️ **{title.scenario}** ({title.feature})", ""]
            sheet += [*_quote(before[title]), ""]
    if same:
        sheet += [f"<details><summary>{len(same)} unchanged</summary>", ""]
        sheet += [f"- {_headline(title, results)}" for title in same]
        sheet += ["", "</details>", ""]
    return "\n".join(sheet)


def _headline(title: Title, results: Results) -> str:
    outcome = {True: "✅", False: "❌", None: "❌ not played:"}[results.get(title)]
    return f"{outcome} **{title.scenario}** ({title.feature})"


def _quote(sentences: list[str]) -> list[str]:
    return [f"> {sentence}  " for sentence in sentences]


def _proof(title: Title, on_old: Results) -> str:
    return {
        True: "_Already true before this pull request._",
        False: "_Fails without this pull request: it proves the change._",
        None: "_Not played without this pull request._",
    }[on_old.get(title)]


if __name__ == "__main__":
    before, after, results, on_old = map(Path, sys.argv[1:])
    print(
        write(
            specs.read(before),
            specs.read(after),
            read_results(results),
            read_results(on_old),
        )
    )
