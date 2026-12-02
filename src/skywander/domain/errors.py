"""Errors raised by mount operations. Adapters translate them to protocol replies."""


class MountError(Exception):
    """Base class for every rejected mount request."""


class NotTrusted(MountError):
    def __init__(self) -> None:
        super().__init__("mount position is not established; sync or reset at home first")


class OutsideLimits(MountError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Parked(MountError):
    def __init__(self) -> None:
        super().__init__("mount is parked")


class Busy(MountError):
    def __init__(self, activity: str) -> None:
        super().__init__(f"mount is busy: {activity}")


class HardwareFault(MountError):
    pass


class InvalidRequest(MountError):
    pass
