"""Vocabulary shared by the service and its adapters."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from skywander.astro.astrometry import ObservedPosition
from skywander.domain.coordinates import AxisAngles, EquatorialCoordinate
from skywander.domain.pier import PierSide
from skywander.domain.pointing_model import ModelTerms

SIDEREAL_ARCSEC_PER_SECOND = 15.041067


class MountState(Enum):
    PARKED = "parked"
    IDLE = "idle"
    TRACKING = "tracking"
    SLEWING = "slewing"
    PARKING = "parking"


class PositionTrust(Enum):
    UNKNOWN = "unknown"
    TRUSTED = "trusted"


class TrackingRate(Enum):
    """ASCOM DriveRates, in arc-seconds of RA per second."""

    SIDEREAL = SIDEREAL_ARCSEC_PER_SECOND
    LUNAR = 14.685
    SOLAR = 15.0
    KING = 15.0369

    @property
    def ra_drift_arcsec_per_second(self) -> float:
        """How fast a target tracked at this rate moves east relative to the stars."""
        return SIDEREAL_ARCSEC_PER_SECOND - self.value


class GuideDirection(Enum):
    NORTH = "north"
    SOUTH = "south"
    EAST = "east"
    WEST = "west"

    @property
    def is_declination(self) -> bool:
        return self in (GuideDirection.NORTH, GuideDirection.SOUTH)


class AxisId(Enum):
    PRIMARY = 1
    SECONDARY = 2


@dataclass(frozen=True)
class AlignmentStatus:
    """Alignment session progress and the pointing model in use (terms in arc-seconds)."""

    active: bool
    stars_recorded: int
    stars_expected: int
    model_active: bool
    rms_arcsec: float | None
    terms: ModelTerms


@dataclass(frozen=True)
class MountStatus:
    utc: datetime
    state: MountState
    trust: PositionTrust
    tracking: bool
    tracking_rate: TrackingRate
    pier_side: PierSide
    axes: AxisAngles
    observed: ObservedPosition
    icrs: EquatorialCoordinate
    jnow: EquatorialCoordinate
    sidereal_time: float
    at_home: bool
    at_park: bool
    slewing: bool
    pulse_guiding: bool
    last_error: str | None
    alignment: AlignmentStatus
