from pathlib import Path

import pytest

from skywander.config import ConfigError, StartupMode, load_config, parse_config
from skywander.domain.pier import PierSidePreference

ROOT = Path(__file__).resolve().parents[1]


def test_example_config_loads() -> None:
    config = load_config(ROOT / "config.example.toml")
    assert config.site.latitude == pytest.approx(-20.3367)
    assert config.startup_mode is StartupMode.ASSUME_HOME
    assert config.axes["ra"].driver == "gpio"
    assert config.axes["ra"].driver_options["step_pin"] == 19
    assert config.axes["dec"].axis.gear_ratio == pytest.approx(99.5)
    assert set(config.frontends) >= {"stellarium", "lx200", "indi", "alpaca", "button"}


def test_simulator_config_loads() -> None:
    config = load_config(ROOT / "config.simulator.toml")
    assert config.axes["ra"].driver == "simulated"


def test_defaults_apply_for_minimal_config() -> None:
    config = parse_config({"site": {"latitude": 10.0, "longitude": 20.0}})
    assert config.mount.pier_side_preference is PierSidePreference.BEST
    assert config.limits.meridian_east == 15.0
    assert config.axes["ra"].driver == "simulated"
    assert config.frontends == {}


def test_invalid_microsteps_names_the_key() -> None:
    raw = {
        "site": {"latitude": 0.0, "longitude": 0.0},
        "axes": {"ra": {"microsteps": 0}},
    }
    with pytest.raises(ConfigError, match=r"axes\.ra\.microsteps"):
        parse_config(raw)


def test_unknown_pier_preference_is_rejected() -> None:
    raw = {
        "site": {"latitude": 0.0, "longitude": 0.0},
        "mount": {"pier_side_preference": "sideways"},
    }
    with pytest.raises(ConfigError, match=r"mount\.pier_side_preference"):
        parse_config(raw)


def test_wrong_type_is_rejected() -> None:
    with pytest.raises(ConfigError, match=r"site\.latitude"):
        parse_config({"site": {"latitude": "south", "longitude": 0.0}})


def test_missing_site_is_rejected() -> None:
    with pytest.raises(ConfigError, match="site"):
        parse_config({})
