"""Time-stamped numeric samples for one variable, used by live history and playback graphs."""

import bisect

MAX_SAMPLES = 100_000
TRIM_FRACTION = 0.1


class Series:
    def __init__(self, max_samples: int = MAX_SAMPLES) -> None:
        self.times: list[float] = []
        self.values: list[float] = []
        self._max_samples = max_samples

    def append(self, time: float, value: float) -> None:
        if self.times and time < self.times[-1]:
            return
        self.times.append(time)
        self.values.append(value)
        if len(self.times) > self._max_samples:
            drop = max(1, int(self._max_samples * TRIM_FRACTION))
            del self.times[:drop]
            del self.values[:drop]

    def window(self, end: float, span: float | None) -> tuple[list[float], list[float]]:
        low = 0 if span is None else bisect.bisect_left(self.times, end - span)
        high = bisect.bisect_right(self.times, end)
        return self.times[low:high], self.values[low:high]
