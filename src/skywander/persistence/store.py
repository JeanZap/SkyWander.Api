"""Mount state that survives restarts (written atomically, like OnStepX park records)."""

import json
import logging
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from skywander.domain.coordinates import AxisAngles
from skywander.domain.pier import PierSide

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class MountSnapshot:
    axes: AxisAngles
    pier_side: PierSide
    parked: bool
    park_axes: AxisAngles | None = None
    park_side: PierSide | None = None


class StateStore(Protocol):
    def load(self) -> MountSnapshot | None: ...

    def save(self, snapshot: MountSnapshot) -> None: ...


class MemoryStateStore:
    def __init__(self) -> None:
        self._snapshot: MountSnapshot | None = None

    def load(self) -> MountSnapshot | None:
        return self._snapshot

    def save(self, snapshot: MountSnapshot) -> None:
        self._snapshot = snapshot


def _axes_to_json(axes: AxisAngles | None) -> list[float] | None:
    return None if axes is None else [axes.axis1, axes.axis2]


def _axes_from_json(value: Any) -> AxisAngles | None:
    return None if value is None else AxisAngles(float(value[0]), float(value[1]))


class JsonStateStore:
    def __init__(self, path: Path) -> None:
        self._path = path

    def load(self) -> MountSnapshot | None:
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            axes = _axes_from_json(data["axes"])
            if axes is None:
                raise ValueError("axes missing")
            park_side = data.get("park_side")
            return MountSnapshot(
                axes=axes,
                pier_side=PierSide(data["pier_side"]),
                parked=bool(data["parked"]),
                park_axes=_axes_from_json(data.get("park_axes")),
                park_side=None if park_side is None else PierSide(park_side),
            )
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
            log.warning("ignoring unreadable mount state %s: %s", self._path, error)
            return None

    def save(self, snapshot: MountSnapshot) -> None:
        data = {
            "axes": _axes_to_json(snapshot.axes),
            "pier_side": snapshot.pier_side.value,
            "parked": snapshot.parked,
            "park_axes": _axes_to_json(snapshot.park_axes),
            "park_side": None if snapshot.park_side is None else snapshot.park_side.value,
        }
        self._path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=self._path.parent, prefix=".state-")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(data, handle, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self._path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
