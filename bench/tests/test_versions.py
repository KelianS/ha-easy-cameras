"""The bench runs the versions of bench/.env."""

import os

from conftest import FRIGATE, HomeAssistant
import requests


def test_home_assistant_should_be_the_pinned_version_when_the_bench_runs(
    home_assistant: HomeAssistant,
) -> None:
    version = home_assistant.get("config").json()["version"]

    assert version == os.environ["HOME_ASSISTANT_VERSION"]


def test_frigate_should_be_the_pinned_version_when_the_bench_runs() -> None:
    version = requests.get(f"{FRIGATE}/api/version", timeout=30).text

    # Frigate adds its build after a dash.
    assert version.partition("-")[0] == os.environ["FRIGATE_VERSION"]
