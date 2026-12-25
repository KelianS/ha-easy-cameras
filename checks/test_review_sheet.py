"""The review sheet tells the owner the truth."""

import json
from pathlib import Path

import pytest
from review_sheet import read_results, write

import specs
from specs import Title

ADD = Title("Cameras", "Adding a camera")
CUT = Title("Cameras", "Cutting a camera")


def test_sheet_should_say_a_new_scenario_proves_the_change_when_it_failed_before() -> (
    None
):
    sheet = write({}, {ADD: ["Then it is added"]}, {ADD: True}, {ADD: False})

    assert "**1 of 1 scenarios pass.**" in sheet
    assert "✅ **Adding a camera** (Cameras)" in sheet
    assert "> Then it is added" in sheet
    assert "Fails without this pull request" in sheet


def test_sheet_should_say_a_new_scenario_proves_nothing_when_it_passed_before() -> None:
    sheet = write({}, {ADD: ["Then it is added"]}, {ADD: True}, {ADD: True})

    assert "Already true before this pull request" in sheet


def test_sheet_should_show_both_wordings_when_a_scenario_changes() -> None:
    sheet = write(
        {ADD: ["Then I wait 1 s"]}, {ADD: ["Then I wait 9 s"]}, {ADD: True}, {}
    )

    assert "### Changed" in sheet
    assert "- Then I wait 1 s" in sheet
    assert "+ Then I wait 9 s" in sheet


def test_sheet_should_warn_when_a_scenario_is_removed() -> None:
    sheet = write({ADD: [], CUT: ["Then it is off"]}, {ADD: []}, {ADD: True}, {})

    assert "0 new, 0 changed and 1 removed" in sheet
    assert "⚠️ **Cutting a camera** (Cameras)" in sheet


def test_sheet_should_count_a_scenario_as_failed_when_it_was_not_played() -> None:
    sheet = write({ADD: [], CUT: []}, {ADD: [], CUT: []}, {ADD: True}, {})

    assert "**1 of 2 scenarios pass.**" in sheet
    assert "❌ not played: **Cutting a camera**" in sheet


def test_results_should_fail_an_outline_when_one_example_fails(tmp_path: Path) -> None:
    def example(status: str) -> dict:
        return {"name": ADD.scenario, "steps": [{"result": {"status": status}}]}

    report = [{"name": "Cameras", "elements": [example("failed"), example("passed")]}]
    file = tmp_path / "scenarios.json"
    file.write_text(json.dumps(report))

    assert read_results(file) == {ADD: False}


def test_specs_should_include_the_shared_sentences_when_there_is_a_background(
    tmp_path: Path,
) -> None:
    (tmp_path / "cameras.feature").write_text(
        "Feature: Cameras\n"
        "  Background:\n    Given a camera\n"
        "  Scenario: Adding a camera\n    Then it is added\n"
    )

    assert specs.read(tmp_path) == {ADD: ["Given a camera", "Then it is added"]}


def test_specs_should_be_refused_when_two_scenarios_have_the_same_name(
    tmp_path: Path,
) -> None:
    scenario = "  Scenario: Adding a camera\n    Then it is added\n"
    (tmp_path / "cameras.feature").write_text("Feature: Cameras\n" + scenario * 2)

    with pytest.raises(ValueError, match="two scenarios are named"):
        specs.read(tmp_path)
