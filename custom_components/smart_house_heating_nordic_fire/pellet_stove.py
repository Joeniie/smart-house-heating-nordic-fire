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
    else:
        phase = PelletPhase.UNKNOWN

    return PelletStatus(phase=phase, raw=raw)


def can_start(value: str | None) -> bool:
    """Return True only for an explicit OFF reading; never infer from time."""
    return classify_status(value).safe_to_start
