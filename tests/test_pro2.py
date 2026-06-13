"""B24 — Sequential Pro 2 controller + tools (MIDI notes + CC).

`Pro2Controller` is the SECOND mono/paraphonic voice (alongside the Pro 3). It
is driven entirely over MIDI: it plays pitched notes (note_on / note_off — the
AI's `play_pro2_note` tool) AND receives parameter changes as control-change
(the AI's `set_pro2_param` tool, mirroring the Pro 3's `set_pro3_param`). These
tests use the in-memory `FakeMidiBackend` and assert on the exact
note/velocity/CC#/value/channel of every emitted message — no real MIDI port is
ever opened.

The receive channel and CC numbers are documented defaults pending hardware
confirmation (see hardware_checklist in STATE.yaml); these tests pin the message
*shape* and the param→CC map the code currently uses, so any change is
deliberate.
"""

import pytest

from orchestrator import (
    PRO2_CC,
    PRO2_CHANNEL,
    PRO3_CHANNEL,
    TOOLS,
    Config,
    FakeMidiBackend,
    ForceController,
    Pro2Controller,
    SessionState,
    execute_action,
)


def _state() -> SessionState:
    return SessionState(bpm=124.0, bar=0, bars_since_change=0)


def make_pro2() -> tuple[Pro2Controller, FakeMidiBackend]:
    backend = FakeMidiBackend()
    return Pro2Controller(backend), backend


# --- Note-output path: note/velocity/channel ------------------------------


@pytest.mark.parametrize("note,velocity", [(60, 100), (36, 127), (72, 1), (0, 0)])
def test_play_note_emits_note_on(note, velocity):
    pro2, backend = make_pro2()
    pro2.play_note(note, velocity)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "note_on"
    assert msg.note == note
    assert msg.velocity == velocity
    assert msg.channel == PRO2_CHANNEL  # 0-indexed channel 2 by default


def test_play_note_default_velocity():
    pro2, backend = make_pro2()
    pro2.play_note(60)
    assert backend.sent[0].velocity == 100


def test_note_off_emits_note_off():
    pro2, backend = make_pro2()
    pro2.note_off(60)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "note_off"
    assert msg.note == 60
    assert msg.channel == PRO2_CHANNEL


def test_play_note_respects_configured_channel():
    backend = FakeMidiBackend()
    pro2 = Pro2Controller(backend, channel=5)  # 0-indexed channel 6
    pro2.play_note(64, 90)
    assert backend.sent[0].channel == 5


def test_pro2_channel_is_distinct_from_pro3():
    """Both Sequential synths must be addressable independently over the mioXM."""
    assert PRO2_CHANNEL != PRO3_CHANNEL


# --- Parameter (CC) path: CC#/value/channel -------------------------------


def test_set_param_emits_cc_with_mapped_number_value_and_channel():
    pro2, backend = make_pro2()
    pro2.set_param("cutoff", 100)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "control_change"
    assert msg.control == PRO2_CC["cutoff"]
    assert msg.value == 100
    assert msg.channel == PRO2_CHANNEL


def test_set_param_each_known_param_maps_to_its_documented_cc():
    pro2, backend = make_pro2()
    for param, cc in PRO2_CC.items():
        backend.sent.clear()
        pro2.set_param(param, 64)
        msg = backend.sent[0]
        assert msg.type == "control_change"
        assert msg.control == cc
        assert msg.value == 64
        assert msg.channel == PRO2_CHANNEL


def test_set_param_respects_configured_channel():
    backend = FakeMidiBackend()
    pro2 = Pro2Controller(backend, channel=7)
    pro2.set_param("resonance", 20)
    assert backend.sent[0].channel == 7


# --- Validation -----------------------------------------------------------


@pytest.mark.parametrize("note", [-1, 128, 200])
def test_play_note_out_of_range_note_raises(note):
    pro2, backend = make_pro2()
    with pytest.raises(ValueError):
        pro2.play_note(note, 100)
    assert backend.sent == []  # nothing sent on a rejected call


@pytest.mark.parametrize("velocity", [-1, 128])
def test_play_note_out_of_range_velocity_raises(velocity):
    pro2, backend = make_pro2()
    with pytest.raises(ValueError):
        pro2.play_note(60, velocity)
    assert backend.sent == []


@pytest.mark.parametrize("note", [-1, 128])
def test_note_off_out_of_range_raises(note):
    pro2, backend = make_pro2()
    with pytest.raises(ValueError):
        pro2.note_off(note)
    assert backend.sent == []


def test_set_param_unknown_param_raises():
    pro2 = Pro2Controller(FakeMidiBackend())
    with pytest.raises(ValueError):
        pro2.set_param("not_a_param", 50)


@pytest.mark.parametrize("value", [-1, 128, 200])
def test_set_param_out_of_range_value_raises(value):
    pro2 = Pro2Controller(FakeMidiBackend())
    with pytest.raises(ValueError):
        pro2.set_param("cutoff", value)


def test_close_propagates_to_backend():
    pro2, backend = make_pro2()
    assert backend.closed is False
    pro2.close()
    assert backend.closed is True


# --- Tool definitions -----------------------------------------------------


def test_play_pro2_note_tool_is_registered():
    tool = next((t for t in TOOLS if t["name"] == "play_pro2_note"), None)
    assert tool is not None, "play_pro2_note tool must be registered"
    props = tool["input_schema"]["properties"]
    assert props["note"]["minimum"] == 0 and props["note"]["maximum"] == 127
    assert props["velocity"]["minimum"] == 0 and props["velocity"]["maximum"] == 127
    assert tool["input_schema"]["required"] == ["note"]


def test_set_pro2_param_tool_is_registered_with_matching_enum():
    tool = next((t for t in TOOLS if t["name"] == "set_pro2_param"), None)
    assert tool is not None, "set_pro2_param tool must be registered"
    enum = tool["input_schema"]["properties"]["param"]["enum"]
    # The tool's advertised params must exactly match the CC map keys.
    assert sorted(enum) == sorted(PRO2_CC)
    value_schema = tool["input_schema"]["properties"]["value"]
    assert value_schema["minimum"] == 0 and value_schema["maximum"] == 127


def test_config_exposes_pro2_defaults():
    cfg = Config()
    assert cfg.pro2_channel == PRO2_CHANNEL
    assert isinstance(cfg.pro2_port_hint, str) and cfg.pro2_port_hint


def test_config_pro2_env_overrides():
    cfg = Config.from_env(
        {"ORCH_PRO2_PORT_HINT": "Pro 2 Rev2", "ORCH_PRO2_CHANNEL": "9"}
    )
    assert cfg.pro2_port_hint == "Pro 2 Rev2"
    assert cfg.pro2_channel == 9


# --- Executor routing -----------------------------------------------------


def test_execute_action_routes_play_pro2_note_to_controller():
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    pro2 = Pro2Controller(backend)
    state = _state()

    execute_action(
        {"tool": "play_pro2_note", "input": {"note": 64, "velocity": 90}},
        force,
        state,
        pro2=pro2,
    )

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "note_on"
    assert msg.note == 64
    assert msg.velocity == 90
    assert msg.channel == PRO2_CHANNEL
    # The current Pro 2 note is tracked in state so the next decision sees it.
    assert state.pro2_note == 64
    assert state.last_actions[-1] == {
        "tool": "play_pro2_note",
        "input": {"note": 64, "velocity": 90},
    }


def test_execute_action_play_pro2_note_defaults_velocity():
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    pro2 = Pro2Controller(backend)
    state = _state()

    execute_action(
        {"tool": "play_pro2_note", "input": {"note": 60}},
        force,
        state,
        pro2=pro2,
    )
    assert backend.sent[0].velocity == 100
    assert state.pro2_note == 60


def test_execute_action_routes_set_pro2_param_to_controller():
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    pro2 = Pro2Controller(backend)
    state = _state()

    execute_action(
        {"tool": "set_pro2_param", "input": {"param": "cutoff", "value": 90}},
        force,
        state,
        pro2=pro2,
    )

    assert len(backend.sent) == 1
    assert backend.sent[0].control == PRO2_CC["cutoff"]
    assert backend.sent[0].value == 90
    assert backend.sent[0].channel == PRO2_CHANNEL
    assert state.last_actions[-1] == {
        "tool": "set_pro2_param",
        "input": {"param": "cutoff", "value": 90},
    }


def test_execute_action_play_pro2_note_degrades_without_controller():
    """If no Pro 2 is connected (pro2=None) the action is a no-op send-wise, not a
    crash — AI mode still runs, and state still records the intended note."""
    force = ForceController(FakeMidiBackend())
    state = _state()

    execute_action(
        {"tool": "play_pro2_note", "input": {"note": 67, "velocity": 80}},
        force,
        state,
        pro2=None,
    )
    # No crash; intent recorded in state + history.
    assert state.pro2_note == 67
    assert state.last_actions[-1]["tool"] == "play_pro2_note"


def test_execute_action_set_pro2_param_degrades_without_controller():
    force = ForceController(FakeMidiBackend())
    state = _state()

    execute_action(
        {"tool": "set_pro2_param", "input": {"param": "cutoff", "value": 90}},
        force,
        state,
        pro2=None,
    )
    assert state.last_actions[-1]["tool"] == "set_pro2_param"


def test_session_state_serializes_pro2_note():
    state = _state()
    assert "pro2_note" in state.to_json()
