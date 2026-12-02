"""Long-running mount operations driven by the service's control loop."""

from enum import Enum
from typing import Protocol

from skywander.application.status import MountState


class OperationState(Enum):
    RUNNING = "running"
    DONE = "done"
    ABORTED = "aborted"
    FAILED = "failed"

    @property
    def finished(self) -> bool:
        return self is not OperationState.RUNNING


class Operation(Protocol):
    @property
    def kind(self) -> MountState: ...

    @property
    def error(self) -> str | None: ...

    def tick(self, now: float) -> OperationState: ...

    def abort(self) -> None: ...
