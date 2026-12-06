"""Unit tests for conservative Nordic Fire status classification."""

import pytest

from custom_components.smart_house_heating_nordic_fire.pellet_stove import (
    PelletPhase,
    can_start,
    classify_status,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("OFF", PelletPhase.OFF),
        ("CHECK UP", PelletPhase.STARTING),
        ("LOAD PELLET", PelletPhase.STARTING),
        ("FLAME LIGHT", PelletPhase.STARTING),
        ("WORK", PelletPhase.RUNNING),
        ("STAND-BY", PelletPhase.STANDBY),
        ("STAND BY", PelletPhase.STANDBY),
        ("FINAL CLEANING", PelletPhase.SHUTTING_DOWN),
        (None, PelletPhase.UNKNOWN),
        ("unavailable", PelletPhase.UNKNOWN),
        ("unexpected value", PelletPhase.UNKNOWN),
    ],
)
def test_classify_status(raw: str | None, expected: PelletPhase) -> None:
    assert classify_status(raw).phase is expected


@pytest.mark.parametrize(
    "raw",
    [
        "CHECK UP",
        "LOAD PELLET",
        "FLAME LIGHT",
        "WORK",
        "STAND-BY",
        "STAND BY",
        "FINAL CLEANING",
        None,
        "unavailable",
        "unknown",
    ],
)
def test_only_explicit_off_allows_start(raw: str | None) -> None:
    assert can_start(raw) is False


def test_off_allows_start() -> None:
    assert can_start("OFF") is True


def test_normalization_accepts_spacing_and_case() -> None:
    assert can_start(" off ") is True
