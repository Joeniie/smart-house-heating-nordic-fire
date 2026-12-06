from custom_components.smart_house_heating_nordic_fire.nordic_fire import (
    InterlockAction,
    classify_status,
    evaluate_pellet_interlock,
)


def test_only_literal_off_allows_pellet_start():
    assert classify_status("OFF").safe_to_start
    for value in (
        "CHECK UP",
        "LOAD PELLET",
        "FLAME LIGHT",
        "WORK",
        "STAND-BY",
        "FINAL CLEANING",
        None,
        "unavailable",
    ):
        assert not classify_status(value).safe_to_start


def test_switching_away_stops_pellet_and_waits():
    decision = evaluate_pellet_interlock(
        pellet_status="WORK", pellet_selected=False, pellet_climate_is_heating=True
    )
    assert decision.action is InterlockAction.STOP_PELLET_AND_WAIT
    assert not decision.allow_alternate_start


def test_alternate_source_waits_for_explicit_off():
    for status in ("FINAL CLEANING", "STAND-BY", "unknown", None):
        decision = evaluate_pellet_interlock(
            pellet_status=status, pellet_selected=False, pellet_climate_is_heating=False
        )
        assert decision.action is InterlockAction.WAIT_FOR_PELLET_OFF
        assert not decision.allow_alternate_start


def test_alternate_source_released_only_after_off():
    decision = evaluate_pellet_interlock(
        pellet_status="OFF", pellet_selected=False, pellet_climate_is_heating=False
    )
    assert decision.action is InterlockAction.NORMAL
    assert decision.allow_alternate_start
