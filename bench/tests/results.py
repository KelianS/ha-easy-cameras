"""Keep the outcome of every scenario, for the review sheet.

The report pytest-bdd writes holds the steps that ran, not the ones that could
not: a sentence nothing plays would look fine.
"""

from collections.abc import Generator
import json
from pathlib import Path

import pytest

TITLE = pytest.StashKey[tuple[str, str]]()
RESULTS = pytest.StashKey[dict[tuple[str, str], bool]]()


def pytest_addoption(parser: pytest.Parser) -> None:
    """Add the option that says where to write."""
    parser.addoption("--results", type=Path, help="write each scenario's outcome here")


def pytest_configure(config: pytest.Config) -> None:
    """Start with nothing played."""
    config.stash[RESULTS] = {}


def pytest_bdd_before_scenario(
    request: pytest.FixtureRequest, feature, scenario
) -> None:
    """Remember which scenario the test plays."""
    request.node.stash[TITLE] = (feature.name, scenario.name)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_makereport(
    item: pytest.Item,
) -> Generator[None, pytest.TestReport, pytest.TestReport]:
    """Fail the scenario if anything failed, its examples and its cleaning included."""
    report = yield
    if title := item.stash.get(TITLE, None):
        results = item.config.stash[RESULTS]
        results[title] = results.get(title, True) and report.passed
    return report


def pytest_sessionfinish(session: pytest.Session) -> None:
    """Write the outcomes."""
    if file := session.config.option.results:
        outcomes = [
            {"feature": feature, "scenario": scenario, "passed": passed}
            for (feature, scenario), passed in session.config.stash[RESULTS].items()
        ]
        file.write_text(json.dumps(outcomes, indent=2), encoding="utf-8")
