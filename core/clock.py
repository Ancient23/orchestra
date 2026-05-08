"""Bar/beat clock — ManualClock for Stage 1, LinkClock for Stage 2+ (gated import)."""

from __future__ import annotations

import asyncio
import time
from typing import Callable, Protocol, runtime_checkable


@runtime_checkable
class Clock(Protocol):
    bpm: float
    beats_per_bar: int

    @property
    def beat(self) -> float: ...
    @property
    def bar(self) -> float: ...
    @property
    def phase(self) -> float: ...

    async def sync(self, quantum_bars: int = 1) -> None: ...

    def on_tempo_change(self, callback: Callable[[float], None]) -> None: ...


class ManualClock:
    """Monotonic-time clock. Stage 1 default — no external sync."""

    def __init__(self, bpm: float = 124.0, beats_per_bar: int = 4) -> None:
        self.bpm = bpm
        self.beats_per_bar = beats_per_bar
        self._start = time.monotonic()

    @property
    def beat(self) -> float:
        return (time.monotonic() - self._start) * (self.bpm / 60)

    @property
    def bar(self) -> float:
        return self.beat / self.beats_per_bar

    @property
    def phase(self) -> float:
        return self.beat % self.beats_per_bar

    async def sync(self, quantum_bars: int = 1) -> None:
        current = self.bar
        target = (int(current / quantum_bars) + 1) * quantum_bars
        seconds = (target - current) * self.beats_per_bar * (60 / self.bpm)
        await asyncio.sleep(seconds)

    def on_tempo_change(self, callback: Callable[[float], None]) -> None:
        return None


class LinkClock:
    """aalink-backed clock for Ableton Link sessions. Stage 2+."""

    def __init__(
        self,
        bpm: float = 124.0,
        beats_per_bar: int = 4,
        *,
        loop: asyncio.AbstractEventLoop | None = None,
    ) -> None:
        try:
            import aalink  # noqa: F401
        except ImportError as e:
            raise RuntimeError(
                "LinkClock requires aalink. Install with `uv sync --extra link`."
            ) from e
        raise NotImplementedError(
            "LinkClock implementation lands at Stage 2. See architecture.md §2.1."
        )

    @property
    def num_peers(self) -> int:
        raise NotImplementedError
