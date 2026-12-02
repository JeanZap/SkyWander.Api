"""Pointing model for a German equatorial mount, ported from OnStepX `GeoAlign`.

Terms are in arc-seconds; public angles are degrees. Mount coordinates are the hour angle
(axis 1, a1) and declination (axis 2, a2) the axes report; observed coordinates are where
the telescope really points. `mount_to_observed` is OnStepX `mountToObservedPlace` and
`observed_to_mount` its fixed-point inverse `observedPlaceToMount`.
"""

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from typing import ClassVar

import numpy as np
import numpy.typing as npt

from skywander.domain.angles import normalize_180
from skywander.domain.coordinates import HourAngleCoordinate
from skywander.domain.errors import InvalidRequest
from skywander.domain.pier import PierSide

_ARCSEC = math.pi / (180.0 * 3600.0)
_POLE_GUARD = math.radians(89.98333333)
_INVERSE_PASSES = 16
_INVERSE_TOLERANCE = 0.125 * _ARCSEC
_FIT_ITERATIONS = 10
_FIT_STEP_TOLERANCE = 1e-6  # arc-seconds
_JACOBIAN_STEP = 1.0  # arc-seconds
# Largest condition number of the column-normalised Jacobian accepted. Well-spread star sets
# measure 5-95; three stars inside a 2 degree triangle measure ~400 and amplify centring
# noise into errors of degrees away from them.
_MAX_CONDITION = 250.0

# OnStepX `AlignBounds`, arc-seconds.
_BOUNDS = {
    "ih": 360.0 * 3600.0,
    "id": 360.0 * 3600.0,
    "pz": 32768.0,
    "pa": 32768.0,
    "do": 16384.0,
    "pd": 512.0,
    "df": 512.0,
    "tf": 256.0,
}

# OnStepX `autoModel`: terms fitted for a given number of stars.
_BASE_TERMS = ("ih", "id", "pz", "pa")
_CONE_TERMS = (*_BASE_TERMS, "do")
_ALL_TERMS = (*_CONE_TERMS, "pd", "df", "tf")


@dataclass(frozen=True)
class ModelTerms:
    """Pointing model coefficients in arc-seconds.

    ih/id index offsets, pz/pa polar azimuth/altitude misalignment, do cone, pd axes
    non-perpendicularity, df declination axis flex, tf tube flex.
    """

    NONE: ClassVar["ModelTerms"]

    ih: float = 0.0
    id: float = 0.0
    pz: float = 0.0
    pa: float = 0.0
    do: float = 0.0
    pd: float = 0.0
    df: float = 0.0
    tf: float = 0.0


ModelTerms.NONE = ModelTerms()


def _side_sign(side: PierSide) -> float:
    return 1.0 if side is PierSide.EAST else -1.0


def _clamp_dec(a2: float) -> float:
    return max(-math.pi / 2, min(math.pi / 2, a2))


@dataclass(frozen=True)
class PointingModel:
    terms: ModelTerms
    latitude: float

    @property
    def is_identity(self) -> bool:
        return self.terms == ModelTerms.NONE

    def _correction(self, a1: float, a2: float, p: float) -> tuple[float, float]:
        """OnStepX correction (radians) evaluated at index-corrected mount angles."""
        t = self.terms
        lat = math.radians(self.latitude)
        cos_lat, sin_lat = math.cos(lat), math.sin(lat)
        sin1, cos1 = math.sin(a1), math.cos(a1)
        sin2, cos2 = math.sin(a2), math.cos(a2)
        tan2 = sin2 / cos2
        do_h = t.do * _ARCSEC / cos2 * p
        pd_h = -t.pd * _ARCSEC * tan2 * p
        df_d = -t.df * _ARCSEC * (cos_lat * cos1 + sin_lat * tan2)
        tf_h = t.tf * _ARCSEC * cos_lat * sin1 / cos2
        tf_d = t.tf * _ARCSEC * (cos_lat * cos1 * sin2 - sin_lat * cos2)
        pz, pa = t.pz * _ARCSEC, t.pa * _ARCSEC
        c1 = -pz * cos1 * tan2 + pa * sin1 * tan2
        c2 = pz * sin1 + pa * cos1
        return c1 + pd_h + do_h + tf_h, c2 + df_d + tf_d

    def mount_to_observed(
        self, position: HourAngleCoordinate, side: PierSide
    ) -> HourAngleCoordinate:
        if self.is_identity:
            return position
        p = _side_sign(side)
        a1 = math.radians(position.ha) + self.terms.ih * _ARCSEC
        a2 = _clamp_dec(math.radians(position.dec) + self.terms.id * _ARCSEC * -p)
        if abs(a2) < _POLE_GUARD:
            d1, d2 = self._correction(a1, a2, p)
            if math.isfinite(d1) and math.isfinite(d2):
                a1, a2 = a1 - d1, a2 - d2
        # OnStepX wraps the GEM hour angle into +-180 degrees.
        ha = normalize_180(math.degrees(a1))
        return HourAngleCoordinate(ha, math.degrees(_clamp_dec(a2)))

    def observed_to_mount(
        self, position: HourAngleCoordinate, side: PierSide
    ) -> HourAngleCoordinate:
        """Mount dec may exceed +-90 degrees after the index offsets, as in OnStepX."""
        if self.is_identity:
            return position
        p = _side_sign(side)
        ax1 = math.radians(position.ha)
        ax2 = _clamp_dec(math.radians(position.dec))
        a1, a2 = ax1, ax2
        if abs(ax2) < _POLE_GUARD:
            converged = False
            cos_target = abs(math.cos(ax2))
            for step in range(_INVERSE_PASSES):
                if not abs(a2) < _POLE_GUARD:
                    break
                d1, d2 = self._correction(a1, a2, p)
                next1, next2 = ax1 + d1, ax2 + d2
                if not (
                    math.isfinite(next1) and math.isfinite(next2) and abs(next2) < _POLE_GUARD
                ):
                    break
                if (
                    step >= 2
                    and abs(next1 - a1) * cos_target <= _INVERSE_TOLERANCE
                    and abs(next2 - a2) <= _INVERSE_TOLERANCE
                ):
                    converged = True
                    break
                a1, a2 = next1, next2
            if not converged:
                a1, a2 = ax1, ax2
        a1 -= self.terms.ih * _ARCSEC
        a2 -= self.terms.id * _ARCSEC * -p
        return HourAngleCoordinate(math.degrees(a1), math.degrees(a2))


@dataclass(frozen=True)
class AlignmentStar:
    """`observed` is where the star really is; `mount` is what the axes reported centred."""

    observed: HourAngleCoordinate
    mount: HourAngleCoordinate
    side: PierSide


@dataclass(frozen=True)
class FitResult:
    model: PointingModel
    rms_arcsec: float
    fitted: tuple[str, ...]


def _terms_for(count: int) -> tuple[str, ...]:
    if count >= 5:
        return _ALL_TERMS
    if count >= 3:
        return _CONE_TERMS
    return _BASE_TERMS


Vector = npt.NDArray[np.float64]


def _residuals_function(
    stars: Sequence[AlignmentStar], latitude: float, names: tuple[str, ...]
) -> Callable[[Vector], Vector]:
    def residuals(values: Vector) -> Vector:
        terms = replace(ModelTerms.NONE, **dict(zip(names, map(float, values), strict=True)))
        model = PointingModel(terms, latitude)
        out = np.empty(2 * len(stars))
        for i, star in enumerate(stars):
            predicted = model.mount_to_observed(star.mount, star.side)
            weight = math.cos(math.radians(star.observed.dec))
            out[2 * i] = normalize_180(star.observed.ha - predicted.ha) * weight * 3600.0
            out[2 * i + 1] = (star.observed.dec - predicted.dec) * 3600.0
        return out

    return residuals


def _jacobian(residuals: Callable[[Vector], Vector], values: Vector) -> Vector:
    columns = []
    for j in range(values.size):
        step = np.zeros_like(values)
        step[j] = _JACOBIAN_STEP
        forward, backward = residuals(values + step), residuals(values - step)
        columns.append((forward - backward) / (2.0 * _JACOBIAN_STEP))
    return np.column_stack(columns)


def fit_model(stars: Sequence[AlignmentStar], latitude: float) -> FitResult:
    """Least-squares fit of the OnStepX GEM model (Gauss-Newton on OnStepX's residuals)."""
    if len(stars) < 2:
        raise InvalidRequest("a pointing model needs at least 2 alignment stars")
    names = _terms_for(len(stars))
    residuals = _residuals_function(stars, latitude, names)

    values = np.zeros(len(names))
    offsets = [normalize_180(s.observed.ha - s.mount.ha) * 3600.0 for s in stars]
    values[names.index("ih")] = sum(offsets) / len(offsets)

    for _ in range(_FIT_ITERATIONS):
        jacobian = _jacobian(residuals, values)
        if np.linalg.matrix_rank(jacobian) < len(names):
            raise InvalidRequest("alignment stars do not constrain the pointing model")
        normalised = jacobian / np.linalg.norm(jacobian, axis=0)
        if np.linalg.cond(normalised) > _MAX_CONDITION:
            raise InvalidRequest(
                "alignment stars are too close together to fit the pointing model; "
                "spread them across the sky"
            )
        # Gauss-Newton: J = dr/dx, so r(x + dx) ~ r(x) + J dx; minimise over dx.
        step, *_ = np.linalg.lstsq(jacobian, -residuals(values), rcond=None)
        values = values + step
        if not np.all(np.isfinite(values)):
            raise InvalidRequest("pointing model fit diverged")
        if float(np.max(np.abs(step))) < _FIT_STEP_TOLERANCE:
            break

    fitted = dict(zip(names, map(float, values), strict=True))
    for name, value in fitted.items():
        if not (math.isfinite(value) and abs(value) <= _BOUNDS[name]):
            limit = _BOUNDS[name]
            raise InvalidRequest(
                f"pointing model term {name.upper()} = {value:.1f}\" exceeds {limit:.0f}\""
            )

    final = residuals(values)
    rms = math.sqrt(float(np.mean(final**2)))
    model = PointingModel(replace(ModelTerms.NONE, **fitted), latitude)
    return FitResult(model=model, rms_arcsec=rms, fitted=names)
