"""B22 — clock-interface contract + Ableton Link clock selection.

Covers:
  * the manual `BarClock` interface contract (the default, fully exercised);
  * `make_clock` selection by the `--clock manual|link` flag + unknown-kind error;
  * the `LinkClock` IMPORT GUARD — choosing `link` without `aalink` installed
    raises a clear error (simulated by making the lazy `import aalink` fail);
  * the `LinkClock` interface contract against a FAKE in-process `aalink` module
    (no real Link peers, per the hard rules — Link tempo-lock with real gear is
    a hardware_checklist item, not tested here);
  * the `clock` Config field + ORCH_CLOCK override + validation.

No real MIDI port is opened, no Anthropic API is called, and no real Ableton
Link session is joined.
"""

import asyncio
import builtins
import sys
import time
import types

import pytest

from orchestrator import (
    CLOCK_KINDS,
    DEFAULT_CLOCK,
    BarClock,
    Config,
    LinkClock,
    make_clock,
)


# --- manual BarClock interface contract -----------------------------------


def test_barclock_exposes_clock_interface():
    clock = BarClock(bpm=120.0)
    assert clock.bpm == 120.0
    assert clock.beats_per_bar == 4
    assert isinstance(clock.beat, float)
    assert isinstance(clock.bar, float)
    assert clock.beat >= 0.0
    assert clock.bar >= 0.0
    # bar is beat / beats_per_bar. Pin the clock's origin to "now" so both
    # readings sit on the same instant (the properties re-read the monotonic
    # clock on every access, so we freeze it for the comparison).
    clock._start = time.monotonic()
    beat = clock.beat
    bar = clock.bar
    assert bar == pytest.approx(beat / clock.beats_per_bar, abs=1e-3)


def test_barclock_sync_resolves_on_boundary():
    # At an absurd tempo the sync sleep is tiny; we only assert it resolves.
    clock = BarClock(bpm=100000.0)
    asyncio.run(clock.sync(quantum_bars=1))


# --- make_clock selection --------------------------------------------------


def test_make_clock_manual_is_default_and_builds_barclock():
    assert DEFAULT_CLOCK == "manual"
    clock = make_clock(bpm=128.0)  # kind defaults to manual
    assert isinstance(clock, BarClock)
    assert clock.bpm == 128.0


def test_make_clock_unknown_kind_raises():
    with pytest.raises(ValueError, match="Unknown clock"):
        make_clock("wallclock")


# --- LinkClock import guard ------------------------------------------------


def test_linkclock_without_aalink_raises_clear_error(monkeypatch):
    """`--clock link` without the optional `aalink` dependency must fail with a
    clear, actionable message (not a bare ImportError)."""
    # Ensure any real/fake aalink is gone, and make importing it fail.
    monkeypatch.delitem(sys.modules, "aalink", raising=False)
    real_import = builtins.__import__

    def _no_aalink(name, *args, **kwargs):
        if name == "aalink":
            raise ImportError("No module named 'aalink'")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _no_aalink)

    with pytest.raises(RuntimeError, match="optional 'aalink' dependency"):
        LinkClock(bpm=124.0)

    # And the same path via make_clock("link").
    with pytest.raises(RuntimeError, match="optional 'aalink' dependency"):
        make_clock("link", bpm=124.0)


# --- LinkClock interface contract against a FAKE aalink --------------------


class _FakeLink:
    """In-process stand-in for aalink.Link — no real Link session, no peers.

    Implements only the surface LinkClock uses (verified against
    artfwo/aalink src/aalink.cpp): constructor takes bpm, `.enabled` and
    `.tempo` read/write properties, a readonly-ish `.beat`, and an awaitable
    `.sync(beat, offset=0)` that resolves immediately for tests.
    """

    def __init__(self, bpm, loop=None):
        self.tempo = bpm
        self.enabled = False
        self.beat = 0.0
        self.sync_calls = []

    async def sync(self, beat, offset=0):
        self.sync_calls.append(beat)
        # Advance our fake timeline so `.beat`/`.bar` move, then resolve now.
        self.beat = float(beat)
        return float(beat)


@pytest.fixture
def fake_aalink(monkeypatch):
    module = types.ModuleType("aalink")
    module.Link = _FakeLink
    monkeypatch.setitem(sys.modules, "aalink", module)
    return module


def test_linkclock_implements_clock_interface(fake_aalink):
    clock = LinkClock(bpm=126.0)
    # Same attributes as BarClock.
    assert clock.beats_per_bar == 4
    assert clock.bpm == 126.0  # read from link.tempo
    assert isinstance(clock.beat, float)
    assert isinstance(clock.bar, float)
    # Joined the session on construction.
    assert clock._link.enabled is True


def test_linkclock_bpm_tracks_link_tempo(fake_aalink):
    clock = LinkClock(bpm=120.0)
    # A peer changes the shared tempo: bpm reflects link.tempo, not the seed.
    clock._link.tempo = 140.0
    assert clock.bpm == 140.0


def test_linkclock_sync_uses_beats_per_bar_quantum(fake_aalink):
    clock = LinkClock(bpm=120.0)
    asyncio.run(clock.sync(quantum_bars=2))
    # quantum_bars * beats_per_bar beats requested on the Link timeline.
    assert clock._link.sync_calls == [2 * 4]
    # bar tracks the synced beat position (8 beats / 4 = bar 2.0).
    assert clock.bar == 2.0


def test_make_clock_link_builds_linkclock(fake_aalink):
    clock = make_clock("link", bpm=124.0)
    assert isinstance(clock, LinkClock)
    assert clock.bpm == 124.0


# --- Config clock field ----------------------------------------------------


def test_config_clock_default_is_manual():
    assert Config().clock == "manual"
    assert set(CLOCK_KINDS) == {"manual", "link"}


def test_config_clock_env_override():
    config = Config.from_env(env={"ORCH_CLOCK": "link"})
    assert config.clock == "link"


def test_config_rejects_unknown_clock():
    with pytest.raises(ValueError, match="Unknown clock"):
        Config(clock="wallclock")
