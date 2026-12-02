"""Command line: `skywander run` and hardware diagnostics."""

import argparse
import contextlib
import asyncio
import logging
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from skywander import __version__
from skywander.astro.clock import SystemClock
from skywander.bootstrap import build, build_axes
from skywander.config import AXIS_NAMES, AppConfig, ConfigError, load_config

DEFAULT_CONFIG = Path("/etc/skywander/config.toml")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="skywander", description="SkyWander mount controller")
    parser.add_argument("--version", action="version", version=f"skywander {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    run = commands.add_parser("run", help="run the mount controller")
    run.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    run.add_argument("--log-level", default="INFO")

    diag = commands.add_parser("diag", help="hardware diagnostics")
    diag_commands = diag.add_subparsers(dest="diag", required=True)
    jog = diag_commands.add_parser("jog", help="move one axis by some degrees and report")
    jog.add_argument("axis", choices=AXIS_NAMES)
    jog.add_argument("degrees", type=float)
    jog.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    return parser


def _run(config: AppConfig) -> int:
    app = build(config, SystemClock())
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(app.run())
    return 0


def _jog(config: AppConfig, axis_name: str, degrees: float) -> int:
    axes, drivers = build_axes(config, SystemClock())
    axis = axes[AXIS_NAMES.index(axis_name)]  # type: ignore[arg-type]
    try:
        axis.set_angle(0.0)
        axis.move_to(degrees)
        deadline = time.monotonic() + 600
        while axis.is_moving and time.monotonic() < deadline:
            time.sleep(0.05)
        print(f"{axis_name} moved {axis.angle:.3f} deg "
              f"({axis.angle * axis.steps_per_degree:.0f} steps); "
              "check the direction against docs/commissioning.md")
    finally:
        for driver in drivers:
            driver.close()
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=getattr(args, "log_level", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    try:
        config = load_config(args.config)
        if args.command == "run":
            return _run(config)
        return _jog(config, args.axis, args.degrees)
    except ConfigError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
