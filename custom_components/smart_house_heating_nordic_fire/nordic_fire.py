"""Pure, side-effect-free status handling for a Nordic Fire pellet stove.

This module intentionally does not issue Home Assistant service calls. The
status sensor is the source of truth; timers and climate attributes cannot
prove that the appliance has completed its shutdown cycle.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class PelletPhase(StrEnum):
    """Normalized operational phase of the pellet stove."""

    OFF = "off"
    STARTING = "starting"
    RUNNING = "running"
    STANDBY = "standby"
    SHUTTING_DOWN = "shutting_down"
    ALARM = "alarm"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class PelletStatus:
    """Normalized status plus the original sensor value."""

    phase: PelletPhase
    raw: str

    @property
    def is_starting(self) -> bool:
        return self.phase is PelletPhase.STARTING

    @property
    def is_shutting_down(self) -> bool:
        return self.phase is PelletPhase.SHUTTING_DOWN

    @property
    def is_running(self) -> bool:
        return self.phase is PelletPhase.RUNNING

    @property
    def safe_to_start(self) -> bool:
        """Only a positively observed OFF state permits a start."""
        return self.phase is PelletPhase.OFF


def classify_status(value: str | None) -> PelletStatus:
    """Map the Nordic Fire status text to a conservative normalized phase."""
    raw = (value or "").strip()
    normalized = " ".join(raw.upper().replace("_", " ").replace("-", " ").split())

    if normalized == "OFF":
        phase = PelletPhase.OFF
    elif normalized in {"CHECK UP", "LOAD PELLET", "FLAME LIGHT"}:
        phase = PelletPhase.STARTING
    elif normalized == "WORK":
        phase = PelletPhase.RUNNING
    elif normalized == "STAND BY":
        # The appliance-specific meaning has not yet been confirmed.
        phase = PelletPhase.STANDBY
    elif normalized == "FINAL CLEANING":
        phase = PelletPhase.SHUTTING_DOWN
    elif normalized == "ALARM":
        phase = PelletPhase.ALARM
    else:
        phase = PelletPhase.UNKNOWN

    return PelletStatus(phase=phase, raw=raw)


def can_start(value: str | None) -> bool:
    """Return True only for an explicit OFF reading; never infer from time."""
    return classify_status(value).safe_to_start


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
            return InterlockDecision(InterlockAction.NORMAL, True, False, "pellet_status_off")
        if status.phase is PelletPhase.RUNNING:
            return InterlockDecision(InterlockAction.NORMAL, False, False, "pellet_already_running")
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
        return InterlockDecision(InterlockAction.NORMAL, False, True, "pellet_status_off")

    return InterlockDecision(
        InterlockAction.WAIT_FOR_PELLET_OFF,
        False,
        False,
        f"waiting_for_pellet_off_{status.phase.value}",
    )
