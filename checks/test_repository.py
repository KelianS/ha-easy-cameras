"""The rules of the repository a tool can hold."""

from collections.abc import Iterator
import ipaddress
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).parent.parent
PRODUCT = ROOT / "custom_components/easy_cameras"
TRANSLATIONS = PRODUCT / "translations"

# A scenario is read by someone who does not code.
JARGON = re.compile(
    r"\b(API|HTTPS?|JSON|YAML|XML|SOAP|endpoint|websocket|token|payload"
    r"|config entry|config flow|entity|entities|callback|coroutine|exception)\b",
    re.IGNORECASE,
)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[a-z]{2,}", re.IGNORECASE)
IPV4 = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
MAC = re.compile(r"\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b", re.IGNORECASE)

TEST = re.compile(r"\s*(?:async )?def (test_\w+)")
TEST_NAME = re.compile(r"test_\w+_should_\w+_when_\w+")

# Reserved for documentation, or nobody's in particular.
NEUTRAL_NETWORKS = [
    ipaddress.ip_network(network)
    for network in ("0.0.0.0/32", "127.0.0.0/8", "192.0.2.0/24", "239.255.255.250/32")
]
NEUTRAL_MAC = "00:00:5E:00:53"


def lines() -> Iterator[tuple[str, str]]:
    """Return every line Git would publish, with where it is."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        check=True,
        text=True,
    ).stdout
    for name in filter(None, listed.split("\0")):
        file = ROOT / name
        if not file.is_file() or b"\0" in (content := file.read_bytes()):
            continue
        for number, line in enumerate(content.decode().splitlines(), start=1):
            yield f"{name}:{number}", line


def is_private(address: str) -> bool:
    """Whether an address could be someone's."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return not any(ip in network for network in NEUTRAL_NETWORKS)


def sentences(node: dict | str, path: str = "") -> set[str]:
    """Return the place of every sentence of a translation."""
    if isinstance(node, str):
        return {path}
    return set().union(
        *(sentences(child, f"{path}/{key}") for key, child in node.items())
    )


def test_text_should_hold_no_em_dash_when_published() -> None:
    assert [where for where, line in lines() if "\N{EM DASH}" in line] == []


def test_text_should_hold_no_private_value_when_published() -> None:
    found = [
        where
        for where, line in lines()
        if EMAIL.search(line)
        or any(is_private(address) for address in IPV4.findall(line))
        or any(not mac.upper().startswith(NEUTRAL_MAC) for mac in MAC.findall(line))
    ]

    assert found == []


def test_scenario_should_hold_no_jargon_when_the_owner_reads_it() -> None:
    found = [
        where
        for where, line in lines()
        if where.startswith("specs/") and JARGON.search(line)
    ]

    assert found == []


def test_translations_should_say_the_same_things_when_the_language_changes() -> None:
    languages = {
        file.stem: sentences(json.loads(file.read_text(encoding="utf-8")))
        for file in TRANSLATIONS.glob("*.json")
    }

    assert {"en", "fr"} <= languages.keys()
    assert [name for name, said in languages.items() if said != languages["en"]] == []


def test_kinds_should_be_the_same_when_an_action_or_an_automation_offers_them() -> None:
    [everyday] = re.findall(
        r"^EVERYDAY = \((.+)\)$", (PRODUCT / "frigate.py").read_text(), re.MULTILINE
    )
    kinds = everyday.replace('"', "")

    for file in ("services.yaml", "triggers.yaml"):
        assert f"options: [{kinds}]" in (PRODUCT / file).read_text()
    for file in TRANSLATIONS.glob("*.json"):
        named = json.loads(file.read_text(encoding="utf-8"))["selector"]["kind"]
        assert list(named["options"]) == kinds.split(", ")


def test_test_should_say_subject_effect_and_condition_when_it_is_named() -> None:
    names = [
        name[1]
        for where, line in lines()
        if ".py:" in where and (name := TEST.match(line))
    ]

    assert [name for name in names if not TEST_NAME.fullmatch(name)] == []
