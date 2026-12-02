"""Pier side choice, following OnStepX `Goto::setTarget`."""

from collections.abc import Mapping
from enum import Enum

from skywander.domain.coordinates import AxisAngles
from skywander.domain.errors import OutsideLimits


class PierSide(Enum):
    """ASCOM semantics: EAST is the side whose axis1 equals the hour angle."""

    EAST = "east"
    WEST = "west"

    @property
    def opposite(self) -> "PierSide":
        return PierSide.WEST if self is PierSide.EAST else PierSide.EAST


class PierSidePreference(Enum):
    BEST = "best"
    EAST = "east"
    WEST = "west"
    EAST_ONLY = "east_only"
    WEST_ONLY = "west_only"
    SAME_ONLY = "same_only"


def axes_distance(a: AxisAngles, b: AxisAngles) -> float:
    """Largest single-axis travel between two axis positions (OnStepX `dist`)."""
    return max(abs(a.axis1 - b.axis1), abs(a.axis2 - b.axis2))


class PierSideSelector:
    def select(
        self,
        reachable: Mapping[PierSide, AxisAngles],
        current_axes: AxisAngles,
        current_side: PierSide,
        preference: PierSidePreference,
        at_home: bool,
        target_ha: float,
        allow_closer_side: bool = True,
    ) -> PierSide:
        """Pick the side for a target. `reachable` holds the axes of each side within limits."""
        prefer_closer = preference is PierSidePreference.BEST
        if preference is PierSidePreference.BEST:
            preference = PierSidePreference(current_side.value)
        elif preference is PierSidePreference.SAME_ONLY:
            preference = PierSidePreference(f"{current_side.value}_only")
        if at_home:
            preference = PierSidePreference.WEST if target_ha < 0 else PierSidePreference.EAST

        if preference is PierSidePreference.EAST_ONLY:
            return self._require(reachable, PierSide.EAST)
        if preference is PierSidePreference.WEST_ONLY:
            return self._require(reachable, PierSide.WEST)

        preferred = PierSide(preference.value)
        other = preferred.opposite
        if other in reachable and preferred not in reachable:
            return other
        if (
            allow_closer_side
            and prefer_closer
            and other in reachable
            and preferred in reachable
            and axes_distance(current_axes, reachable[other])
            < axes_distance(current_axes, reachable[preferred])
        ):
            return other
        return self._require(reachable, preferred)

    @staticmethod
    def _require(reachable: Mapping[PierSide, AxisAngles], side: PierSide) -> PierSide:
        if side not in reachable:
            raise OutsideLimits(f"target not reachable on the {side.value} side of the pier")
        return side
