"""Typed application configuration loaded from TOML and validated with explicit messages."""

import tomllib
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, fields
from enum import Enum
from pathlib import Path
from typing import Any, Literal, TypeVar

from skywander.astro.site import Site
from skywander.domain.coordinates import AxisAngles
from skywander.domain.limits import MountLimits
from skywander.domain.pier import PierSidePreference
from skywander.motion.axis import AxisConfig

AxisName = Literal["ra", "dec"]
AXIS_NAMES: tuple[AxisName, AxisName] = ("ra", "dec")
T = TypeVar("T")


class ConfigError(ValueError):
    pass


class StartupMode(Enum):
    ASSUME_HOME = "assume_home"
    UNTRUSTED = "untrusted"


@dataclass(frozen=True)
class MountConfig:
    pier_side_preference: PierSidePreference = PierSidePreference.BEST
    meridian_flip_waypoint: bool = True
    auto_meridian_flip: bool = False
    goto_rate_deg_s: float = 3.0
    guide_rate_sidereal: float = 0.5
    sync_pole_limit: float = 85.0
    goto_settle_seconds: float = 1.0
    release_manual_to_home: bool = False
    home_axes: AxisAngles | None = None


@dataclass(frozen=True)
class AxisSettings:
    driver: str = "simulated"
    driver_options: Mapping[str, Any] = field(default_factory=dict)
    axis: AxisConfig = field(default_factory=AxisConfig)


@dataclass(frozen=True)
class AppConfig:
    site: Site
    mount: MountConfig
    limits: MountLimits
    axes: Mapping[AxisName, AxisSettings]
    startup_mode: StartupMode
    state_path: Path
    frontends: Mapping[str, Mapping[str, Any]]


def _section(raw: Mapping[str, Any], key: str, path: str) -> Mapping[str, Any]:
    value = raw.get(key, {})
    if not isinstance(value, Mapping):
        raise ConfigError(f"{path}{key} must be a table")
    return value


def _number(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ConfigError(f"{path} must be a number")
    return float(value)


def _coerce(value: Any, default: Any, path: str) -> Any:
    """Convert a TOML value to the type of the dataclass default it replaces."""
    if isinstance(default, Enum):
        try:
            return type(default)(value)
        except ValueError:
            options = ", ".join(str(member.value) for member in type(default))
            raise ConfigError(f"{path} must be one of: {options}") from None
    if isinstance(default, bool):
        if not isinstance(value, bool):
            raise ConfigError(f"{path} must be true or false")
        return value
    if isinstance(default, int):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"{path} must be an integer")
        return value
    if isinstance(default, float):
        return _number(value, path)
    return value


def _build(
    cls: Callable[..., T], defaults: T, raw: Mapping[str, Any], path: str, skip: set[str]
) -> T:
    known = {f.name for f in fields(defaults)} - skip  # type: ignore[arg-type]
    unknown = set(raw) - known - skip
    if unknown:
        raise ConfigError(f"unknown key(s) in {path.rstrip('.') or 'root'}: {sorted(unknown)}")
    values = {
        name: _coerce(raw[name], getattr(defaults, name), f"{path}{name}")
        for name in known
        if name in raw
    }
    return cls(**values)


def _positive(value: float, path: str) -> None:
    if value <= 0:
        raise ConfigError(f"{path} must be greater than zero")


def _parse_site(raw: Mapping[str, Any]) -> Site:
    if "site" not in raw:
        raise ConfigError("site section is required (latitude, longitude)")
    section = _section(raw, "site", "")
    for key in ("latitude", "longitude"):
        if key not in section:
            raise ConfigError(f"site.{key} is required")
    site = Site(
        latitude=_number(section["latitude"], "site.latitude"),
        longitude=_number(section["longitude"], "site.longitude"),
    )
    site = _build(Site, site, section, "site.", skip=set())
    if not -90 <= site.latitude <= 90:
        raise ConfigError("site.latitude must be within -90..90")
    return site


def _parse_mount(raw: Mapping[str, Any]) -> MountConfig:
    section = _section(raw, "mount", "")
    mount = _build(MountConfig, MountConfig(), section, "mount.", skip={"home_axes"})
    for name in ("goto_rate_deg_s", "guide_rate_sidereal", "sync_pole_limit"):
        _positive(getattr(mount, name), f"mount.{name}")
    home = section.get("home_axes")
    if home is not None:
        if not isinstance(home, list) or len(home) != 2:
            raise ConfigError("mount.home_axes must be [axis1, axis2] in degrees")
        axes = AxisAngles(_number(home[0], "mount.home_axes[0]"),
                          _number(home[1], "mount.home_axes[1]"))
        mount = MountConfig(**{**mount.__dict__, "home_axes": axes})
    return mount


def _parse_axis(raw: Mapping[str, Any], name: AxisName) -> AxisSettings:
    section = _section(_section(raw, "axes", ""), name, "axes.")
    path = f"axes.{name}."
    driver = section.get("driver", "simulated")
    if not isinstance(driver, str):
        raise ConfigError(f"{path}driver must be a string")
    options = _section(section, "driver_options", path)
    axis = _build(AxisConfig, AxisConfig(), section, path, skip={"driver", "driver_options"})
    for key in ("motor_steps_per_rev", "microsteps", "gear_ratio", "max_rate_deg_s",
                "acceleration_deg_s2", "abort_deceleration_deg_s2"):
        _positive(getattr(axis, key), f"{path}{key}")
    if axis.backlash_steps < 0:
        raise ConfigError(f"{path}backlash_steps must not be negative")
    return AxisSettings(driver=driver, driver_options=dict(options), axis=axis)


def parse_config(raw: Mapping[str, Any]) -> AppConfig:
    startup = _section(raw, "startup", "")
    state = _section(raw, "state", "")
    frontends = _section(raw, "frontends", "")
    for name, settings in frontends.items():
        if not isinstance(settings, Mapping):
            raise ConfigError(f"frontends.{name} must be a table")
    return AppConfig(
        site=_parse_site(raw),
        mount=_parse_mount(raw),
        limits=_build(MountLimits, MountLimits(), _section(raw, "limits", ""), "limits.",
                      skip=set()),
        axes={name: _parse_axis(raw, name) for name in AXIS_NAMES},
        startup_mode=_coerce(startup.get("mode", "assume_home"), StartupMode.ASSUME_HOME,
                             "startup.mode"),
        state_path=Path(str(state.get("path", "state.json"))),
        frontends={name: dict(settings) for name, settings in frontends.items()},
    )


def load_config(path: Path) -> AppConfig:
    try:
        with path.open("rb") as handle:
            raw = tomllib.load(handle)
    except OSError as error:
        raise ConfigError(f"cannot read {path}: {error}") from error
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(f"{path} is not valid TOML: {error}") from error
    return parse_config(raw)
