"""Bar clocks.

Two interchangeable clocks share one interface so the run loops don't care
which is driving them:

  * ``BarClock``  — a self-contained monotonic clock (the default). No external
    sync; the tempo is whatever it was constructed with.
  * ``LinkClock`` — an Ableton Link clock (B22). It rides the shared Link
    session so the Mac, Force, MPC, etc. all agree on tempo and phase. Link is
    provided by the optional ``aalink`` dependency, imported lazily so the test
    suite and the default ``--clock manual`` runtime never need it installed.

The shared interface (what the run loops in ``agent.py`` rely on):
  * ``.bpm``                      — current tempo, float
  * ``.beats_per_bar``            — int, fixed at 4
  * ``.beat`` / ``.bar``          — current position, float (monotonic-ish)
  * ``async sync(quantum_bars)``  — resolve on the next ``quantum_bars`` boundary

Use ``make_clock(kind, bpm=...)`` to construct the one selected by the
``--clock link|manual`` CLI flag; ``manual`` stays the default.
"""

import asyncio
import time

from .config import DEFAULT_BPM


class BarClock:
    """Simple monotonic bar clock. Beats per bar fixed at 4.

    This is the default clock and the only one exercised by the test suite.
    It has no external dependency and no notion of peers — the tempo is fixed
    at construction.
    """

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


class LinkClock:
    """Ableton Link bar clock (B22), exposing the same interface as ``BarClock``.

    Wraps the optional ``aalink`` library (``pip install 'orchestra[link]'``).
    ``aalink`` is imported LAZILY in ``__init__`` so that:
      * the package imports and the test suite run without it installed, and
      * ``--clock manual`` (the default) never touches it;
    only choosing ``--clock link`` without ``aalink`` available raises a clear
    error telling you how to install it.

    The aalink API used here (verified against artfwo/aalink src/aalink.cpp):
      * ``Link(bpm, loop=None)``   — construct with an initial BPM; loop is
                                     resolved lazily, so we omit it (no running
                                     loop exists yet when the CLI builds us)
      * ``link.enabled = True``    — join the Link session (read/write property)
      * ``link.tempo``             — current shared tempo in BPM (read/write)
      * ``link.beat``              — current beat position (readonly property)
      * ``await link.sync(n)``     — resolve on the next n-th beat on the
                                     shared Link timeline

    Because there are no real Link peers in CI (the hard rule), the live
    tempo-lock is a hardware_checklist item; tests cover the interface contract
    (manual path) and the import-guard on the link path.
    """

    def __init__(self, bpm: float = DEFAULT_BPM, beats_per_bar: int = 4):
        # Lazy import (tests exercise the failure path via a mocked __import__).
        try:
            import aalink
        except ImportError as e:  # pragma: no cover
            raise RuntimeError(
                "The 'link' clock requires the optional 'aalink' dependency, "
                "which is not installed. Install it with:\n"
                "    uv pip install 'orchestra[link]'\n"
                "or pass --clock manual (the default) to use the built-in clock."
            ) from e

        self.beats_per_bar = beats_per_bar
        # Link owns the tempo once enabled; seed it with our initial BPM so a
        # session with no other peers still runs at the requested tempo.
        self._link = aalink.Link(bpm)
        self._link.enabled = True

    @property
    def bpm(self) -> float:
        # Link is the source of truth once enabled — peers may have changed it.
        return float(self._link.tempo)

    @property
    def beat(self) -> float:
        return float(self._link.beat)

    @property
    def bar(self) -> float:
        return self.beat / self.beats_per_bar

    async def sync(self, quantum_bars: int = 1) -> None:
        """Resolve on the next quantum_bars boundary on the shared Link timeline."""
        await self._link.sync(quantum_bars * self.beats_per_bar)


def make_clock(kind: str = "manual", bpm: float = DEFAULT_BPM, beats_per_bar: int = 4):
    """Construct the clock selected by the ``--clock`` flag.

    ``"manual"`` (default) -> ``BarClock``; ``"link"`` -> ``LinkClock`` (which
    lazily requires the optional ``aalink`` dependency). Any other value raises
    a clear ``ValueError`` so a typo'd flag fails fast at startup.
    """
    if kind == "manual":
        return BarClock(bpm=bpm, beats_per_bar=beats_per_bar)
    if kind == "link":
        return LinkClock(bpm=bpm, beats_per_bar=beats_per_bar)
    raise ValueError(f"Unknown clock '{kind}'. Known: 'manual', 'link'.")
