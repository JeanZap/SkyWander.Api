from collections.abc import Iterator

import pytest
from helpers.rig import Rig, build_rig


@pytest.fixture
def rig() -> Iterator[Rig]:
    yield build_rig()
