"""Reacts to limit violations the first time they appear (OnStepX `Limits::poll`)."""

from skywander.domain.limits import LimitViolation
from skywander.domain.pier import PierSide, PierSidePreference


class LimitsMonitor:
    def __init__(self) -> None:
        self._active: frozenset[LimitViolation] = frozenset()

    def newly_violated(self, violations: frozenset[LimitViolation]) -> frozenset[LimitViolation]:
        fresh = violations - self._active
        self._active = violations
        return fresh

    def reset(self) -> None:
        self._active = frozenset()


def meridian_flip_preference(
    violations: frozenset[LimitViolation], side: PierSide
) -> PierSidePreference | None:
    """Side to flip to when tracking runs into a meridian/axis limit, else None."""
    if side is PierSide.WEST and LimitViolation.MERIDIAN_WEST in violations:
        return PierSidePreference.EAST_ONLY
    if side is PierSide.EAST and LimitViolation.AXIS1_MAX in violations:
        return PierSidePreference.WEST_ONLY
    return None
