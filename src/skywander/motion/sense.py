"""Digital input debouncing, OnStepX `SenseInput` style: a state is accepted once stable."""


class Debouncer:
    def __init__(self, stable_seconds: float, initial: bool = False) -> None:
        self._stable_seconds = stable_seconds
        self._state = initial
        self._candidate = initial
        self._candidate_since: float | None = None

    @property
    def state(self) -> bool:
        return self._state

    def update(self, raw: bool, now: float) -> bool:
        if self._candidate_since is None or raw != self._candidate:
            self._candidate = raw
            self._candidate_since = now
        if now - self._candidate_since >= self._stable_seconds:
            self._state = self._candidate
        return self._state
