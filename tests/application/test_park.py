import pytest
from helpers.rig import Rig, build_rig

from skywander.application.status import MountState, PositionTrust
from skywander.config import StartupMode
from skywander.domain.errors import NotTrusted, Parked


def finished(rig: Rig) -> bool:
    return rig.service.status().state not in (MountState.SLEWING, MountState.PARKING)


def park_from_sky(rig: Rig) -> None:
    rig.service.startup(StartupMode.ASSUME_HOME)
    rig.service.goto(rig.sky(ha=-40, dec=-30))
    rig.run_until(lambda: finished(rig), timeout=120)
    rig.service.park()
    assert rig.service.status().state is MountState.PARKING
    rig.run_until(lambda: finished(rig), timeout=180)


def test_startup_assume_home_trusts_home(rig: Rig) -> None:
    rig.service.startup(StartupMode.ASSUME_HOME)
    status = rig.service.status()
    assert status.trust is PositionTrust.TRUSTED
    assert status.at_home
    assert status.state is MountState.IDLE


def test_startup_untrusted_requires_sync(rig: Rig) -> None:
    rig.service.startup(StartupMode.UNTRUSTED)
    assert rig.service.status().trust is PositionTrust.UNKNOWN


def test_park_requires_trust(rig: Rig) -> None:
    with pytest.raises(NotTrusted):
        rig.service.park()


def test_park_lands_on_home_and_records_it(rig: Rig) -> None:
    park_from_sky(rig)
    status = rig.service.status()
    assert status.state is MountState.PARKED
    assert status.at_park
    assert not status.tracking
    snapshot = rig.store.load()
    assert snapshot is not None and snapshot.parked
    assert snapshot.axes.axis1 == pytest.approx(90, abs=0.02)
    assert snapshot.axes.axis2 == pytest.approx(-90, abs=0.02)


def test_restart_restores_parked_position(rig: Rig) -> None:
    park_from_sky(rig)
    restarted = build_rig(store=rig.store, clock=rig.clock)
    restarted.service.startup(StartupMode.ASSUME_HOME)
    status = restarted.service.status()
    assert status.state is MountState.PARKED
    assert status.trust is PositionTrust.TRUSTED
    assert status.axes.axis1 == pytest.approx(90, abs=0.02)


def test_parked_mount_refuses_motion_until_unparked(rig: Rig) -> None:
    park_from_sky(rig)
    with pytest.raises(Parked):
        rig.service.goto(rig.sky(ha=-30, dec=-30))
    rig.service.unpark()
    assert rig.service.status().state is MountState.IDLE
    snapshot = rig.store.load()
    assert snapshot is not None and not snapshot.parked
    rig.service.goto(rig.sky(ha=-30, dec=-30))


def test_set_park_changes_park_position(rig: Rig) -> None:
    rig.service.startup(StartupMode.ASSUME_HOME)
    rig.service.goto(rig.sky(ha=30, dec=-50))
    rig.run_until(lambda: finished(rig), timeout=120)
    rig.service.set_tracking(False)
    rig.run(2)
    chosen = rig.service.status().axes
    rig.service.set_park()
    rig.service.goto_home()
    rig.run_until(lambda: finished(rig), timeout=120)
    rig.service.park()
    rig.run_until(lambda: finished(rig), timeout=120)
    landed = rig.service.status().axes
    assert landed.axis1 == pytest.approx(chosen.axis1, abs=0.02)
    assert landed.axis2 == pytest.approx(chosen.axis2, abs=0.02)


def test_abort_while_parking_leaves_mount_unparked(rig: Rig) -> None:
    rig.service.startup(StartupMode.ASSUME_HOME)
    rig.service.goto(rig.sky(ha=-60, dec=-30))
    rig.run_until(lambda: finished(rig), timeout=120)
    rig.service.park()
    rig.run(2)
    rig.service.abort()
    rig.run_until(lambda: finished(rig), timeout=10)
    assert rig.service.status().state is MountState.IDLE
    snapshot = rig.store.load()
    assert snapshot is None or not snapshot.parked


def test_goto_home_returns_to_home(rig: Rig) -> None:
    rig.service.startup(StartupMode.ASSUME_HOME)
    rig.service.goto(rig.sky(ha=-30, dec=-30))
    rig.run_until(lambda: finished(rig), timeout=120)
    rig.service.goto_home()
    rig.run_until(lambda: finished(rig), timeout=120)
    status = rig.service.status()
    assert status.at_home
    assert not status.tracking
    assert status.axes.axis2 == pytest.approx(-90, abs=0.02)


def test_restart_after_unparked_session_does_not_assume_home(rig: Rig) -> None:
    rig.service.startup(StartupMode.ASSUME_HOME)
    rig.service.goto(rig.sky(ha=-40, dec=-30))
    rig.run_until(lambda: finished(rig), timeout=120)
    rig.service.park()
    rig.run_until(lambda: finished(rig), timeout=180)
    rig.service.unpark()  # session continues unparked, then the process dies
    restarted = build_rig(store=rig.store, clock=rig.clock)
    restarted.service.startup(StartupMode.ASSUME_HOME)
    assert restarted.service.status().trust is PositionTrust.UNKNOWN
