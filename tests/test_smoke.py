"""B00 smoke tests: core modes import and run against the fake backend.

No real MIDI port is opened and no Anthropic API is called.
"""

import asyncio

import orchestrator
from orchestrator import BarClock, FakeMidiBackend, ForceController, loop_random


def test_module_imports_core_symbols():
    # The pieces the CLI commands rely on must be importable without hardware.
    for name in (
        "MidiBackend",
        "MidoBackend",
        "FakeMidiBackend",
        "MidiInputBackend",
        "MidoInputBackend",
        "FakeMidiInputBackend",
        "ForceController",
        "KBoardListener",
        "cmd_list_ports",
        "cmd_random",
        "cmd_ai",
        "loop_random",
    ):
        assert hasattr(orchestrator, name), name


def test_random_loop_runs_against_fake_backend():
    """loop_random fires clips through an injected fake backend, no port opened."""
    backend = FakeMidiBackend()
    force = ForceController(backend)
    # quantum 4 bars at a very high BPM => sync sleeps are tiny.
    clock = BarClock(bpm=100000.0)

    async def driver():
        task = asyncio.create_task(loop_random(force, clock))
        # Let a few cycles fire, then stop.
        while len(backend.sent) < 3:
            await asyncio.sleep(0.001)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(driver())

    assert len(backend.sent) >= 3
    for msg in backend.sent:
        assert msg.type == "note_on"
        assert msg.channel == 15
        # random mode launches rhythm tracks 0-3, scenes 0-7
        # note = 36 + 8*track + scene, track in 0..3, scene in 0..7
        assert 36 <= msg.note <= 36 + 8 * 3 + 7
