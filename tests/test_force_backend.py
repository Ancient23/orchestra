"""B00 — MIDI backend abstraction + test harness.

Verifies ForceController emits the correct mido messages through an injected
FakeMidiBackend, with no real MIDI port ever opened.
"""

import mido
import pytest

from orchestrator import (
    FORCE_CLIP_BASE_NOTE,
    FORCE_CONTROL_CH,
    FORCE_STOP_BASE_NOTE,
    FakeMidiBackend,
    ForceController,
)


def make_force() -> tuple[ForceController, FakeMidiBackend]:
    backend = FakeMidiBackend()
    return ForceController(backend), backend


@pytest.mark.parametrize(
    "track,scene",
    [(0, 0), (0, 7), (3, 4), (7, 7), (5, 2)],
)
def test_launch_clip_note_math(track, scene):
    """Clip note = 36 + 8*track + scene, note_on, velocity 127, channel 16 (idx 15)."""
    force, backend = make_force()
    force.launch_clip(track, scene)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "note_on"
    assert msg.note == FORCE_CLIP_BASE_NOTE + 8 * track + scene
    assert msg.note == 36 + 8 * track + scene
    assert msg.velocity == 127
    assert msg.channel == FORCE_CONTROL_CH == 15  # MIDI channel 16, 0-indexed


@pytest.mark.parametrize("track", [0, 1, 4, 7])
def test_stop_track_note_math(track):
    """Stop note = 100 + track, note_on, channel 16 (idx 15)."""
    force, backend = make_force()
    force.stop_track(track)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "note_on"
    assert msg.note == FORCE_STOP_BASE_NOTE + track
    assert msg.note == 100 + track
    assert msg.channel == 15


def test_send_cc_message_shape():
    """send_cc emits a control_change with the given control/value on channel 16 (idx 15)."""
    force, backend = make_force()
    force.send_cc(control=74, value=64)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "control_change"
    assert msg.control == 74
    assert msg.value == 64
    assert msg.channel == 15


@pytest.mark.parametrize(
    "track,scene",
    [(-1, 0), (8, 0), (0, -1), (0, 8)],
)
def test_launch_clip_out_of_range(track, scene):
    force, backend = make_force()
    with pytest.raises(ValueError):
        force.launch_clip(track, scene)
    assert backend.sent == []  # nothing sent on a rejected call


@pytest.mark.parametrize("track", [-1, 8])
def test_stop_track_out_of_range(track):
    force, backend = make_force()
    with pytest.raises(ValueError):
        force.stop_track(track)
    assert backend.sent == []


def test_close_propagates_to_backend():
    force, backend = make_force()
    assert backend.closed is False
    force.close()
    assert backend.closed is True


def test_fake_backend_records_raw_messages():
    backend = FakeMidiBackend()
    msg = mido.Message("note_on", channel=15, note=36, velocity=127)
    backend.send(msg)
    assert backend.sent == [msg]
