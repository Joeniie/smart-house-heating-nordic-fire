"""Tests for the Nordic Fire source-switch interlock policy."""

import pytest

from custom_components.smart_house_heating_nordic_fire.nordic_fire import (
    InterlockAction,
    evaluate_pellet_interlock,
)


@pytest.mark.parametrize(
    "status",
    [
        "CHECK UP",
        "LOAD PELLET",
        "FLAME LIGHT",
        "STAND-BY",
        "FINAL CLEANING",
        None,
        "unavailable",
    ],
)
def test_other_source_waits_until_explicit_off_when_pellet_not_selected(status):
    decision = evaluate_pellet_interlock(
        pellet_status=status,
        pellet_selected=False,
        pellet_climate_is_heating=False,
    )
    assert decision.action is InterlockAction.WAIT_FOR_PELLET_OFF
    assert decision.allow_alternate_start is False


def test_other_source_starts_after_explicit_off():
    decision = evaluate_pellet_interlock(
        pellet_status="OFF",
        pellet_selected=False,
        pellet_climate_is_heating=False,
    )
    assert decision.action is InterlockAction.NORMAL
    assert decision.allow_alternate_start is True
    assert decision.allow_pellet_start is False


def test_switching_away_requests_stop_and_holds_alternate_source():
    decision = evaluate_pellet_interlock(
        pellet_status="WORK",
        pellet_selected=False,
        pellet_climate_is_heating=True,
    )
    assert decision.action is InterlockAction.STOP_PELLET_AND_WAIT
    assert decision.allow_alternate_start is False


@pytest.mark.parametrize(
    "status",
    [
        "CHECK UP",
        "LOAD PELLET",
        "FLAME LIGHT",
        "STAND-BY",
        "FINAL CLEANING",
        None,
        "unavailable",
    ],
)
def test_pellet_start_is_blocked_unless_status_is_off(status):
    decision = evaluate_pellet_interlock(
        pellet_status=status,
        pellet_selected=True,
        pellet_climate_is_heating=False,
    )
    assert decision.action is InterlockAction.BLOCK_PELLET_START
    assert decision.allow_pellet_start is False
    assert decision.allow_alternate_start is False


def test_running_pellet_stove_is_not_restarted_or_replaced():
    decision = evaluate_pellet_interlock(
        pellet_status="WORK",
        pellet_selected=True,
        pellet_climate_is_heating=True,
    )
    assert decision.allow_pellet_start is False
    assert decision.allow_alternate_start is False
