import math

import pytest

from skywander.domain.coordinates import HourAngleCoordinate
from skywander.domain.errors import InvalidRequest
from skywander.domain.pier import PierSide
from skywander.domain.pointing_model import (
    AlignmentStar,
    ModelTerms,
    PointingModel,
    fit_model,
)

LATITUDE = -20.3367
SIDES = [PierSide.EAST, PierSide.WEST]
FULL = ModelTerms(ih=120, id=-60, pz=300, pa=-200, do=90, pd=30, df=20, tf=15)
TRUTH = ModelTerms(ih=200, id=-150, pz=600, pa=-400, do=120)


def separation_arcsec(a: HourAngleCoordinate, b: HourAngleCoordinate) -> float:
    dha = (a.ha - b.ha + 180.0) % 360.0 - 180.0
    return math.hypot(dha * math.cos(math.radians(a.dec)), a.dec - b.dec) * 3600.0


def make_stars(
    model: PointingModel, specs: list[tuple[float, float, PierSide]]
) -> list[AlignmentStar]:
    stars = []
    for ha, dec, side in specs:
        observed = HourAngleCoordinate(ha, dec)
        stars.append(AlignmentStar(observed, model.observed_to_mount(observed, side), side))
    return stars


SIX = [
    (-60.0, -30.0, PierSide.WEST),
    (-20.0, 20.0, PierSide.WEST),
    (-90.0, -70.0, PierSide.WEST),
    (40.0, 10.0, PierSide.EAST),
    (75.0, -55.0, PierSide.EAST),
    (15.0, -5.0, PierSide.EAST),
]


@pytest.mark.parametrize("side", SIDES)
def test_identity_model_is_a_no_op(side: PierSide) -> None:
    model = PointingModel(ModelTerms.NONE, LATITUDE)
    position = HourAngleCoordinate(37.5, -12.25)
    assert model.is_identity
    assert model.mount_to_observed(position, side) == position
    assert model.observed_to_mount(position, side) == position


@pytest.mark.parametrize("side", SIDES)
@pytest.mark.parametrize(("ha", "dec"), [(-60.0, -30.0), (30.0, 10.0), (120.0, -70.0)])
def test_round_trip(side: PierSide, ha: float, dec: float) -> None:
    model = PointingModel(FULL, LATITUDE)
    observed = HourAngleCoordinate(ha, dec)
    back = model.mount_to_observed(model.observed_to_mount(observed, side), side)
    assert not model.is_identity
    assert separation_arcsec(back, observed) < 0.2


def test_pole_uses_index_correction_only() -> None:
    model = PointingModel(FULL, LATITUDE)
    mount = model.observed_to_mount(HourAngleCoordinate(10.0, -89.99), PierSide.EAST)
    assert math.isfinite(mount.ha)
    assert math.isfinite(mount.dec)
    # EAST: p = +1, so a1 -= IH and a2 -= ID * (-p)
    assert mount.ha == pytest.approx(10.0 - 120.0 / 3600.0)
    assert mount.dec == pytest.approx(-89.99 - 60.0 / 3600.0)


def test_index_term_shifts_hour_angle() -> None:
    model = PointingModel(ModelTerms(ih=3600), LATITUDE)
    observed = model.mount_to_observed(HourAngleCoordinate(10.0, 20.0), PierSide.EAST)
    assert observed.ha == pytest.approx(11.0, abs=1e-12)
    assert observed.dec == pytest.approx(20.0, abs=1e-12)


def test_fit_recovers_true_model() -> None:
    true_model = PointingModel(TRUTH, LATITUDE)
    result = fit_model(make_stars(true_model, SIX), LATITUDE)
    assert result.fitted == ("ih", "id", "pz", "pa", "do", "pd", "df", "tf")
    for name in result.fitted:
        assert getattr(result.model.terms, name) == pytest.approx(
            getattr(TRUTH, name), abs=5.0
        ), name
    assert result.rms_arcsec < 1.0
    assert result.model.latitude == LATITUDE


@pytest.mark.parametrize(
    ("count", "expected"),
    [
        (2, ("ih", "id", "pz", "pa")),
        (3, ("ih", "id", "pz", "pa", "do")),
        (4, ("ih", "id", "pz", "pa", "do")),
        (5, ("ih", "id", "pz", "pa", "do", "pd", "df", "tf")),
    ],
)
def test_terms_by_star_count(count: int, expected: tuple[str, ...]) -> None:
    stars = make_stars(PointingModel(TRUTH, LATITUDE), SIX[:count])
    result = fit_model(stars, LATITUDE)
    assert result.fitted == expected
    for name in ("ih", "id", "pz", "pa", "do", "pd", "df", "tf"):
        if name not in expected:
            assert getattr(result.model.terms, name) == 0.0


def test_one_star_is_rejected() -> None:
    stars = make_stars(PointingModel(TRUTH, LATITUDE), SIX[:1])
    with pytest.raises(InvalidRequest):
        fit_model(stars, LATITUDE)


def test_identical_stars_are_rejected() -> None:
    stars = make_stars(PointingModel(TRUTH, LATITUDE), [SIX[0]] * 3)
    with pytest.raises(InvalidRequest):
        fit_model(stars, LATITUDE)


def test_out_of_bounds_coefficient_is_rejected() -> None:
    # A 1 degree tube flex is far beyond OnStepX's 256" bound.
    huge = PointingModel(ModelTerms(tf=3600), LATITUDE)
    stars = make_stars(huge, SIX)
    with pytest.raises(InvalidRequest, match=r'term TF = .* exceeds 256"'):
        fit_model(stars, LATITUDE)


# Golden values hand-computed from OnStepX Align.hs.cpp `mountToObservedPlace` (GEM): each
# term is 3600" = 1 degree, so the correction in degrees is the trig factor alone. With p = +1
# EAST / -1 WEST and mount (ha, dec) = (30, 60):
#   a2 += ID * -p; observed = (a1 - (c1 + PDh + DOh + TFh), a2 - (c2 + DFd + TFd)) with
#   c1 = -PZ cos a1 tan a2 + PA sin a1 tan a2, c2 = PZ sin a1 + PA cos a1, DOh = DO / cos a2 * p,
#   PDh = -PD tan a2 * p, DFd = -DF (cos lat cos a1 + sin lat tan a2),
#   TFh = TF cos lat sin a1 / cos a2, TFd = TF (cos lat cos a1 sin a2 - sin lat cos a2).
GOLDEN_HA, GOLDEN_DEC = 30.0, 60.0
_S1, _C1 = math.sin(math.radians(30.0)), math.cos(math.radians(30.0))
_S2, _C2 = math.sin(math.radians(60.0)), math.cos(math.radians(60.0))
_T2 = _S2 / _C2


def _golden(name: str, p: float, lat: float) -> tuple[float, float]:
    """Expected (dha, ddec) in degrees for a 1 degree term `name`."""
    sl, cl = math.sin(math.radians(lat)), math.cos(math.radians(lat))
    return {
        "id": (0.0, 1.0 * -p),
        "pz": (-(-1.0 * _C1 * _T2), -(1.0 * _S1)),
        "pa": (-(1.0 * _S1 * _T2), -(1.0 * _C1)),
        "do": (-(1.0 / _C2 * p), 0.0),
        "pd": (-(-1.0 * _T2 * p), 0.0),
        "df": (0.0, -(-1.0 * (cl * _C1 + sl * _T2))),
        "tf": (-(1.0 * cl * _S1 / _C2), -(1.0 * (cl * _C1 * _S2 - sl * _C2))),
    }[name]


@pytest.mark.parametrize("latitude", [LATITUDE, 45.0])
@pytest.mark.parametrize(("side", "p"), [(PierSide.EAST, 1.0), (PierSide.WEST, -1.0)])
@pytest.mark.parametrize("name", ["id", "pz", "pa", "do", "pd", "df", "tf"])
def test_forward_matches_onstepx_formulas(
    name: str, side: PierSide, p: float, latitude: float
) -> None:
    model = PointingModel(ModelTerms(**{name: 3600.0}), latitude)
    observed = model.mount_to_observed(HourAngleCoordinate(GOLDEN_HA, GOLDEN_DEC), side)
    dha, ddec = _golden(name, p, latitude)
    assert observed.ha == pytest.approx(GOLDEN_HA + dha, abs=1e-9)
    assert observed.dec == pytest.approx(GOLDEN_DEC + ddec, abs=1e-9)


def test_cone_term_sign_by_pier_side() -> None:
    # DO = 3600" at dec 60: 1 deg / cos 60 = 2 deg, subtracted on EAST, added on WEST.
    model = PointingModel(ModelTerms(do=3600), LATITUDE)
    east = model.mount_to_observed(HourAngleCoordinate(30.0, 60.0), PierSide.EAST)
    west = model.mount_to_observed(HourAngleCoordinate(30.0, 60.0), PierSide.WEST)
    assert east.ha == pytest.approx(30.0 - 2.0, abs=1e-9)
    assert west.ha == pytest.approx(30.0 + 2.0, abs=1e-9)


@pytest.mark.parametrize(("ha", "ih", "expected"), [(179.5, 3600, -179.5), (-179.5, -3600, 179.5)])
def test_forward_wraps_hour_angle(ha: float, ih: float, expected: float) -> None:
    model = PointingModel(ModelTerms(ih=ih), LATITUDE)
    observed = model.mount_to_observed(HourAngleCoordinate(ha, 20.0), PierSide.EAST)
    assert observed.ha == pytest.approx(expected, abs=1e-9)
    assert -180.0 < observed.ha <= 180.0


def test_clustered_stars_are_rejected() -> None:
    """Three stars within ~2 degrees fit with tiny residuals but a model wild elsewhere."""
    clustered = [
        (-30.0, -30.0, PierSide.WEST),
        (-29.0, -31.0, PierSide.WEST),
        (-31.0, -29.5, PierSide.WEST),
    ]
    stars = make_stars(PointingModel(TRUTH, LATITUDE), clustered)
    with pytest.raises(InvalidRequest, match="spread"):
        fit_model(stars, LATITUDE)


def test_stars_in_a_small_triangle_are_rejected() -> None:
    triangle = [
        (-30.0, -30.0, PierSide.WEST),
        (-28.0, -30.0, PierSide.WEST),
        (-30.0, -28.0, PierSide.WEST),
    ]
    stars = make_stars(PointingModel(TRUTH, LATITUDE), triangle)
    with pytest.raises(InvalidRequest, match="spread"):
        fit_model(stars, LATITUDE)
