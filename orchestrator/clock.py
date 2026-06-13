"""Bar clock (manual; swap to aalink for Ableton Link sync at Stage 2)."""

import asyncio
import time

from .config import DEFAULT_BPM


class BarClock:
    """Simple monotonic bar clock. Beats per bar fixed at 4."""

    def __init__(self, bpm: float = DEFAULT_BPM, beats_per_bar: int = 4):
        self.bpm = bpm
        self.beats_per_bar = beats_per_bar
        self._start = time.monotonic()

    @property
    def beat(self) -> float:
        return (time.monotonic() - self._start) * (self.bpm / 60)

    @property
    def bar(self) -> float:
        return self.beat / self.beats_per_bar

    async def sync(self, quantum_bars: int = 1) -> None:
        """Sleep until the next quantum_bars boundary."""
        current = self.bar
        target = (int(current / quantum_bars) + 1) * quantum_bars
        seconds = (target - current) * self.beats_per_bar * (60 / self.bpm)
        await asyncio.sleep(seconds)
