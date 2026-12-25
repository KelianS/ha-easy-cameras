"""What the bench reports is what happened."""

import json

import pytest

FEATURE = """
Feature: Cameras
  Scenario: Adding a camera
    Given a camera
{sentences}
"""
STEPS = """
from pytest_bdd import given, parsers, scenarios, then

scenarios("cameras.feature")

@given("a camera")
def camera(): pass

@then("it is added")
def added(): pass

@then("it is lost")
def lost(): assert False
"""


@pytest.mark.parametrize(
    ("sentences", "passed"),
    [
        ("    Then it is added", True),
        ("    Then it is lost", False),
        ("    Then nothing plays this sentence", False),
    ],
)
def test_result_should_be_a_pass_only_when_every_sentence_was_played(
    pytester: pytest.Pytester, sentences: str, passed: bool
) -> None:
    pytester.makefile(".feature", cameras=FEATURE.format(sentences=sentences))
    pytester.makepyfile(STEPS)

    pytester.runpytest("-p", "results", "--results=results.json")

    assert json.loads((pytester.path / "results.json").read_text()) == [
        {"feature": "Cameras", "scenario": "Adding a camera", "passed": passed}
    ]
