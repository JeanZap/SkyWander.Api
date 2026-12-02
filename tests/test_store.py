from pathlib import Path

from skywander.domain.coordinates import AxisAngles
from skywander.domain.pier import PierSide
from skywander.domain.pointing_model import ModelTerms
from skywander.persistence.store import (
    JsonModelStore,
    JsonStateStore,
    MemoryModelStore,
    MemoryStateStore,
    MountSnapshot,
)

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


TERMS = ModelTerms(ih=200.5, id=-150.0, pz=600.0, pa=-400.0, do=120.0, pd=1.0, df=2.0, tf=3.0)


def test_json_model_store_round_trip(tmp_path: Path) -> None:
    store = JsonModelStore(tmp_path / "pointing_model.json")
    store.save(TERMS)
    assert JsonModelStore(tmp_path / "pointing_model.json").load() == TERMS
    assert [p.name for p in tmp_path.iterdir()] == ["pointing_model.json"]


def test_json_model_store_saves_cleared_model(tmp_path: Path) -> None:
    store = JsonModelStore(tmp_path / "pointing_model.json")
    store.save(TERMS)
    store.save(None)
    assert store.load() is None


def test_json_model_store_ignores_missing_or_corrupt_file(tmp_path: Path) -> None:
    path = tmp_path / "pointing_model.json"
    assert JsonModelStore(path).load() is None
    path.write_text("{not json")
    assert JsonModelStore(path).load() is None


def test_memory_model_store_round_trip() -> None:
    store = MemoryModelStore()
    assert store.load() is None
    store.save(TERMS)
    assert store.load() == TERMS
