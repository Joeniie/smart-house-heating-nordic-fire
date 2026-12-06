"""Pure source-switch interlock for long-cycle pellet appliances.

This policy is deliberately side-effect free. The controller integration must
call it before issuing any start command to an alternate heat source.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from .pellet_stove import PelletPhase, classify_status


class InterlockAction(StrEnum):
    """Decision for a source-switching control cycle."""

    NORMAL = "normal"
    STOP_PELLET_AND_WAIT = "stop_pellet_and_wait"
    WAIT_FOR_PELLET_OFF = "wait_for_pellet_off"
    BLOCK_PELLET_START = "block_pellet_start"


@dataclass(frozen=True, slots=True)
class InterlockDecision:
    action: InterlockAction
    allow_pellet_start: bool
    allow_alternate_start: bool
    reason: str


def evaluate_pellet_interlock(
    *,
    pellet_status: str | None,
    pellet_selected: bool,
    pellet_climate_is_heating: bool,
) -> InterlockDecision:
    """Decide whether a source switch may proceed using the status sensor.

    When switching away from an active pellet stove, request its stop and hold
    the alternate source until the sensor explicitly reports OFF. The known
    ~20-minute burn-out duration is informational only and never releases the
    interlock. When selecting the pellet stove, only OFF permits a new start;
    WORK is already active and is left alone. Unknown and STAND-BY are blocked.
    """
    status = classify_status(pellet_status)

    if pellet_selected:
        if status.phase is PelletPhase.OFF:
            return InterlockDecision(
                InterlockAction.NORMAL, True, False, "pellet_status_off"
            )
        if status.phase is PelletPhase.RUNNING:
            return InterlockDecision(
                InterlockAction.NORMAL, False, False, "pellet_already_running"
            )
        return InterlockDecision(
            InterlockAction.BLOCK_PELLET_START,
            False,
            False,
            f"pellet_status_{status.phase.value}",
        )

    if pellet_climate_is_heating:
        return InterlockDecision(
            InterlockAction.STOP_PELLET_AND_WAIT,
            False,
            False,
            "pellet_shutdown_requested_wait_for_sensor_off",
        )

    if status.phase is PelletPhase.OFF:
        return InterlockDecision(
            InterlockAction.NORMAL, False, True, "pellet_status_off"
        )

    return InterlockDecision(
        InterlockAction.WAIT_FOR_PELLET_OFF,
        False,
        False,
        f"waiting_for_pellet_off_{status.phase.value}",
    )
