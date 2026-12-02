import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from skywander import plugins
from skywander.application.service import MountService
from skywander.application.status import PositionTrust
from skywander.astro.clock import FakeClock
from skywander.bootstrap import build
from skywander.config import ConfigError, StartupMode, parse_config
from skywander.domain.pointing_model import ModelTerms
from skywander.persistence.store import JsonModelStore, MemoryStateStore

CLOCK = FakeClock(datetime(2026, 12, 2, 23, tzinfo=UTC))


class RecordingFrontend:
    name = "recording"

    def __init__(self) -> None:
        self.events: list[str] = []

    async def start(self, mount: MountService) -> None:
        assert isinstance(mount, MountService)
        self.events.append("start")

    async def stop(self) -> None:
        self.events.append("stop")


def config(frontends: Mapping[str, Any] | None = None) -> Any:
    return parse_config(
        {"site": {"latitude": -20.0, "longitude": -40.0}, "frontends": frontends or {}}
    )


def test_build_wires_simulated_mount_without_trust() -> None:
    app = build(config(), CLOCK, store=MemoryStateStore())
    assert app.service.status().trust is PositionTrust.UNKNOWN
    assert app.frontends == []


def test_build_loads_pointing_model_next_to_state_file(tmp_path: Path) -> None:
    terms = ModelTerms(ih=120.0, pz=-30.0)
    JsonModelStore(tmp_path / "pointing_model.json").save(terms)
    raw = {
        "site": {"latitude": -20.0, "longitude": -40.0},
        "state": {"path": str(tmp_path / "state.json")},
    }
    app = build(parse_config(raw), CLOCK, store=MemoryStateStore())
    app.service.startup(StartupMode.ASSUME_HOME)
    alignment = app.service.status().alignment
    assert alignment.model_active
    assert alignment.terms == terms


def test_unknown_frontend_is_a_config_error() -> None:
    with pytest.raises(ConfigError, match="frontend 'teleport'"):
        build(config({"teleport": {}}), CLOCK, store=MemoryStateStore())


def test_unknown_driver_is_a_config_error() -> None:
    raw = {"site": {"latitude": 0.0, "longitude": 0.0}, "axes": {"ra": {"driver": "warp"}}}
    with pytest.raises(ConfigError, match="driver 'warp'"):
        build(parse_config(raw), CLOCK, store=MemoryStateStore())


async def test_application_runs_startup_and_stops_frontends() -> None:
    frontend = RecordingFrontend()
    plugins.register_frontend("recording", lambda settings: frontend)
    app = build(config({"recording": {}}), CLOCK, store=MemoryStateStore())
    task = asyncio.create_task(app.run())
    await asyncio.sleep(0.05)
    assert frontend.events == ["start"]
    assert app.service.status().trust is PositionTrust.TRUSTED
    app.request_stop()
    await asyncio.wait_for(task, 2)
    assert frontend.events == ["start", "stop"]


ROOT = Path(__file__).resolve().parents[1]


def test_cli_reports_missing_config(capsys: pytest.CaptureFixture[str]) -> None:
    from skywander.cli import main

    assert main(["run", "--config", str(ROOT / "absent.toml")]) == 2
    assert "cannot read" in capsys.readouterr().err


def test_cli_jog_moves_simulated_axis(capsys: pytest.CaptureFixture[str]) -> None:
    from skywander.cli import main

    assert main(["diag", "jog", "ra", "0.2", "--config", str(ROOT / "config.simulator.toml")]) == 0
    moved = float(capsys.readouterr().out.split()[2])
    assert moved == pytest.approx(0.2, abs=360 / (200 * 99.5))  # within one full step
