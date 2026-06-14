"""B25 — Sequential Prophet-6 controller + tools (POLYPHONIC notes + CC).

`Prophet6Controller` is the rig's ONLY true polyphonic voice — the chord/pad
instrument (alongside the mono Pro 3 / Pro 2). Like the Pro 2 it is driven
entirely over MIDI: it plays single notes (`play_note`) AND chords (`play_chord`
— one note_on per voice on the SAME channel, the polyphony the synth exists for)
AND receives parameter changes as control-change (`set_param`, mirroring the
Pro 3/Pro 2). These tests use the in-memory `FakeMidiBackend` and assert on the
exact note/velocity/CC#/value/channel of every emitted message — no real MIDI
port is ever opened, and the multi-note (poly) output is verified directly.

The receive channel and CC numbers are documented defaults pending hardware
confirmation (see hardware_checklist in STATE.yaml); these tests pin the message
*shape* and the param→CC map the code currently uses, so any change is
deliberate.
"""

import pytest

from orchestrator import (
    PRO2_CHANNEL,
    PRO3_CHANNEL,
    PROPHET6_CC,
    PROPHET6_CHANNEL,
    TOOLS,
    Config,
    FakeMidiBackend,
    ForceController,
    Prophet6Controller,
    SessionState,
    execute_action,
)


def _state() -> SessionState:
    return SessionState(bpm=124.0, bar=0, bars_since_change=0)


def make_prophet6() -> tuple[Prophet6Controller, FakeMidiBackend]:
    backend = FakeMidiBackend()
    return Prophet6Controller(backend), backend


# --- Chord (poly) output: one note_on per voice on one channel -------------


def test_play_chord_emits_one_note_on_per_voice():
    """The defining B25 acceptance: a chord = a note_on per voice, all on the
    Prophet-6's single channel, all at the given velocity, in order."""
    p6, backend = make_prophet6()
    chord = [60, 64, 67]  # C major triad
    p6.play_chord(chord, velocity=90)

    assert len(backend.sent) == len(chord)
    for msg, expected_note in zip(backend.sent, chord, strict=True):
        assert msg.type == "note_on"
        assert msg.note == expected_note
        assert msg.velocity == 90
        assert msg.channel == PROPHET6_CHANNEL


def test_play_chord_default_velocity():
    p6, backend = make_prophet6()
    p6.play_chord([48, 55, 60, 63])  # poly: 4-voice chord
    assert len(backend.sent) == 4
    assert all(m.velocity == 100 for m in backend.sent)


def test_play_chord_single_note_in_list():
    p6, backend = make_prophet6()
    p6.play_chord([72])
    assert len(backend.sent) == 1
    assert backend.sent[0].note == 72
    assert backend.sent[0].channel == PROPHET6_CHANNEL


def test_play_chord_de_duplicates_repeated_pitches():
    """F7: a repeated pitch must not send a doubled note_on (which would waste a
    poly voice on a note already sounding). Duplicates collapse to one voice,
    order preserved."""
    p6, backend = make_prophet6()
    p6.play_chord([60, 60, 67, 64, 67], velocity=90)
    notes = [m.note for m in backend.sent]
    # First occurrences only, in order — no repeats.
    assert notes == [60, 67, 64]
    assert all(m.type == "note_on" and m.velocity == 90 for m in backend.sent)


def test_play_chord_respects_configured_channel():
    backend = FakeMidiBackend()
    p6 = Prophet6Controller(backend, channel=5)
    p6.play_chord([60, 64, 67])
    assert all(m.channel == 5 for m in backend.sent)


def test_play_chord_is_atomic_on_bad_note():
    """A bad note anywhere in the chord rejects the WHOLE chord — nothing sent,
    so the synth is never left holding a partial chord."""
    p6, backend = make_prophet6()
    with pytest.raises(ValueError):
        p6.play_chord([60, 200, 67])
    assert backend.sent == []


def test_play_chord_empty_raises():
    p6, backend = make_prophet6()
    with pytest.raises(ValueError):
        p6.play_chord([])
    assert backend.sent == []


@pytest.mark.parametrize("velocity", [-1, 128])
def test_play_chord_out_of_range_velocity_raises(velocity):
    p6, backend = make_prophet6()
    with pytest.raises(ValueError):
        p6.play_chord([60, 64], velocity)
    assert backend.sent == []


def test_notes_off_releases_each_voice():
    p6, backend = make_prophet6()
    p6.notes_off([60, 64, 67])
    assert len(backend.sent) == 3
    for msg, note in zip(backend.sent, [60, 64, 67], strict=True):
        assert msg.type == "note_off"
        assert msg.note == note
        assert msg.channel == PROPHET6_CHANNEL


def test_all_notes_off_sends_cc123():
    p6, backend = make_prophet6()
    p6.all_notes_off()
    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "control_change"
    assert msg.control == 123
    assert msg.channel == PROPHET6_CHANNEL


# --- Single-note path: note/velocity/channel -------------------------------


@pytest.mark.parametrize("note,velocity", [(60, 100), (36, 127), (72, 1), (0, 0)])
def test_play_note_emits_note_on(note, velocity):
    p6, backend = make_prophet6()
    p6.play_note(note, velocity)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "note_on"
    assert msg.note == note
    assert msg.velocity == velocity
    assert msg.channel == PROPHET6_CHANNEL  # 0-indexed channel 3 by default


def test_play_note_default_velocity():
    p6, backend = make_prophet6()
    p6.play_note(60)
    assert backend.sent[0].velocity == 100


def test_note_off_emits_note_off():
    p6, backend = make_prophet6()
    p6.note_off(60)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "note_off"
    assert msg.note == 60
    assert msg.channel == PROPHET6_CHANNEL


@pytest.mark.parametrize("note", [-1, 128, 200])
def test_play_note_out_of_range_note_raises(note):
    p6, backend = make_prophet6()
    with pytest.raises(ValueError):
        p6.play_note(note, 100)
    assert backend.sent == []


@pytest.mark.parametrize("velocity", [-1, 128])
def test_play_note_out_of_range_velocity_raises(velocity):
    p6, backend = make_prophet6()
    with pytest.raises(ValueError):
        p6.play_note(60, velocity)
    assert backend.sent == []


@pytest.mark.parametrize("note", [-1, 128])
def test_note_off_out_of_range_raises(note):
    p6, backend = make_prophet6()
    with pytest.raises(ValueError):
        p6.note_off(note)
    assert backend.sent == []


def test_prophet6_channel_is_distinct_from_pro3_and_pro2():
    """All three Sequential synths must be addressable independently over the mioXM."""
    assert PROPHET6_CHANNEL != PRO3_CHANNEL
    assert PROPHET6_CHANNEL != PRO2_CHANNEL


# --- Parameter (CC) path: CC#/value/channel -------------------------------


def test_set_param_emits_cc_with_mapped_number_value_and_channel():
    p6, backend = make_prophet6()
    p6.set_param("cutoff", 100)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "control_change"
    assert msg.control == PROPHET6_CC["cutoff"]
    assert msg.value == 100
    assert msg.channel == PROPHET6_CHANNEL


def test_set_param_each_known_param_maps_to_its_documented_cc():
    p6, backend = make_prophet6()
    for param, cc in PROPHET6_CC.items():
        backend.sent.clear()
        p6.set_param(param, 64)
        msg = backend.sent[0]
        assert msg.type == "control_change"
        assert msg.control == cc
        assert msg.value == 64
        assert msg.channel == PROPHET6_CHANNEL


def test_set_param_respects_configured_channel():
    backend = FakeMidiBackend()
    p6 = Prophet6Controller(backend, channel=7)
    p6.set_param("resonance", 20)
    assert backend.sent[0].channel == 7


def test_set_param_unknown_param_raises():
    p6 = Prophet6Controller(FakeMidiBackend())
    with pytest.raises(ValueError):
        p6.set_param("not_a_param", 50)


@pytest.mark.parametrize("value", [-1, 128, 200])
def test_set_param_out_of_range_value_raises(value):
    p6 = Prophet6Controller(FakeMidiBackend())
    with pytest.raises(ValueError):
        p6.set_param("cutoff", value)


def test_close_propagates_to_backend():
    p6, backend = make_prophet6()
    assert backend.closed is False
    p6.close()
    assert backend.closed is True


# --- Tool definitions -----------------------------------------------------


def test_play_prophet6_chord_tool_is_registered():
    tool = next((t for t in TOOLS if t["name"] == "play_prophet6_chord"), None)
    assert tool is not None, "play_prophet6_chord tool must be registered"
    props = tool["input_schema"]["properties"]
    notes = props["notes"]
    assert notes["type"] == "array"
    assert notes["items"]["minimum"] == 0 and notes["items"]["maximum"] == 127
    assert notes["minItems"] >= 1
    assert props["velocity"]["minimum"] == 0 and props["velocity"]["maximum"] == 127
    assert tool["input_schema"]["required"] == ["notes"]


def test_play_prophet6_note_tool_is_registered():
    tool = next((t for t in TOOLS if t["name"] == "play_prophet6_note"), None)
    assert tool is not None, "play_prophet6_note tool must be registered"
    props = tool["input_schema"]["properties"]
    assert props["note"]["minimum"] == 0 and props["note"]["maximum"] == 127
    assert props["velocity"]["minimum"] == 0 and props["velocity"]["maximum"] == 127
    assert tool["input_schema"]["required"] == ["note"]


def test_set_prophet6_param_tool_is_registered_with_matching_enum():
    tool = next((t for t in TOOLS if t["name"] == "set_prophet6_param"), None)
    assert tool is not None, "set_prophet6_param tool must be registered"
    enum = tool["input_schema"]["properties"]["param"]["enum"]
    assert sorted(enum) == sorted(PROPHET6_CC)
    value_schema = tool["input_schema"]["properties"]["value"]
    assert value_schema["minimum"] == 0 and value_schema["maximum"] == 127


def test_config_exposes_prophet6_defaults():
    cfg = Config()
    assert cfg.prophet6_channel == PROPHET6_CHANNEL
    assert isinstance(cfg.prophet6_port_hint, str) and cfg.prophet6_port_hint


def test_config_prophet6_env_overrides():
    cfg = Config.from_env(
        {"ORCH_PROPHET6_PORT_HINT": "Prophet 6 Rev2", "ORCH_PROPHET6_CHANNEL": "9"}
    )
    assert cfg.prophet6_port_hint == "Prophet 6 Rev2"
    assert cfg.prophet6_channel == 9


# --- Executor routing -----------------------------------------------------


def test_execute_action_routes_play_prophet6_chord_to_controller():
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    p6 = Prophet6Controller(backend)
    state = _state()

    execute_action(
        {
            "tool": "play_prophet6_chord",
            "input": {"notes": [60, 63, 67], "velocity": 80},
        },
        force,
        state,
        prophet6=p6,
    )

    # Poly: one note_on per voice on the Prophet-6 channel.
    assert len(backend.sent) == 3
    for msg, note in zip(backend.sent, [60, 63, 67], strict=True):
        assert msg.type == "note_on"
        assert msg.note == note
        assert msg.velocity == 80
        assert msg.channel == PROPHET6_CHANNEL
    # The held chord is tracked in state so the next decision sees the harmony.
    assert state.prophet6_notes == [60, 63, 67]
    assert state.last_actions[-1] == {
        "tool": "play_prophet6_chord",
        "input": {"notes": [60, 63, 67], "velocity": 80},
    }


def test_execute_action_play_prophet6_chord_defaults_velocity():
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    p6 = Prophet6Controller(backend)
    state = _state()

    execute_action(
        {"tool": "play_prophet6_chord", "input": {"notes": [60, 64, 67]}},
        force,
        state,
        prophet6=p6,
    )
    assert all(m.velocity == 100 for m in backend.sent)
    assert state.prophet6_notes == [60, 64, 67]


def test_execute_action_routes_play_prophet6_note_to_controller():
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    p6 = Prophet6Controller(backend)
    state = _state()

    execute_action(
        {"tool": "play_prophet6_note", "input": {"note": 72, "velocity": 70}},
        force,
        state,
        prophet6=p6,
    )

    assert len(backend.sent) == 1
    assert backend.sent[0].note == 72
    assert backend.sent[0].channel == PROPHET6_CHANNEL
    assert state.prophet6_notes == [72]


def test_execute_action_routes_set_prophet6_param_to_controller():
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    p6 = Prophet6Controller(backend)
    state = _state()

    execute_action(
        {"tool": "set_prophet6_param", "input": {"param": "cutoff", "value": 90}},
        force,
        state,
        prophet6=p6,
    )

    assert len(backend.sent) == 1
    assert backend.sent[0].control == PROPHET6_CC["cutoff"]
    assert backend.sent[0].value == 90
    assert backend.sent[0].channel == PROPHET6_CHANNEL
    assert state.last_actions[-1] == {
        "tool": "set_prophet6_param",
        "input": {"param": "cutoff", "value": 90},
    }


def test_execute_action_play_prophet6_chord_degrades_without_controller():
    """If no Prophet-6 is connected (prophet6=None) the action is a no-op
    send-wise, not a crash — AI mode still runs, and state still records the
    intended chord."""
    force = ForceController(FakeMidiBackend())
    state = _state()

    execute_action(
        {"tool": "play_prophet6_chord", "input": {"notes": [60, 64, 67]}},
        force,
        state,
        prophet6=None,
    )
    assert state.prophet6_notes == [60, 64, 67]
    assert state.last_actions[-1]["tool"] == "play_prophet6_chord"


def test_execute_action_set_prophet6_param_degrades_without_controller():
    force = ForceController(FakeMidiBackend())
    state = _state()

    execute_action(
        {"tool": "set_prophet6_param", "input": {"param": "cutoff", "value": 90}},
        force,
        state,
        prophet6=None,
    )
    assert state.last_actions[-1]["tool"] == "set_prophet6_param"


def test_session_state_serializes_prophet6_notes():
    state = _state()
    assert "prophet6_notes" in state.to_json()
