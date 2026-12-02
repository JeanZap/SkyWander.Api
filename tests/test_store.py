from pathlib import Path

from skywander.domain.coordinates import AxisAngles
from skywander.domain.pier import PierSide
from skywander.persistence.store import JsonStateStore, MemoryStateStore, MountSnapshot

SNAPSHOT = MountSnapshot(
    axes=AxisAngles(91.5, -89.25),
    pier_side=PierSide.WEST,
    parked=True,
    park_axes=AxisAngles(90.0, -90.0),
    park_side=PierSide.EAST,
)


def test_json_store_round_trip(tmp_path: Path) -> None:
    store = JsonStateStore(tmp_path / "state.json")
    store.save(SNAPSHOT)
    assert JsonStateStore(tmp_path / "state.json").load() == SNAPSHOT


def test_missing_file_loads_nothing(tmp_path: Path) -> None:
    assert JsonStateStore(tmp_path / "absent.json").load() is None


def test_truncated_file_loads_nothing(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    JsonStateStore(path).save(SNAPSHOT)
    path.write_text(path.read_text()[:20])
    assert JsonStateStore(path).load() is None


def test_save_leaves_no_temporary_file(tmp_path: Path) -> None:
    JsonStateStore(tmp_path / "state.json").save(SNAPSHOT)
    assert [p.name for p in tmp_path.iterdir()] == ["state.json"]


def test_save_creates_parent_directory(tmp_path: Path) -> None:
    store = JsonStateStore(tmp_path / "nested" / "state.json")
    store.save(SNAPSHOT)
    assert store.load() == SNAPSHOT


def test_memory_store_round_trip() -> None:
    store = MemoryStateStore()
    assert store.load() is None
    store.save(SNAPSHOT)
    assert store.load() == SNAPSHOT
