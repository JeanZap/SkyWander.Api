import skywander


def test_package_exposes_version() -> None:
    assert skywander.__version__ == "2.0.0"
