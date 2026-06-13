"""B10 — Sequential Pro 3 parameter control (MIDI CC tools).

`Pro3Controller` sends MIDI control-change messages on the Pro 3's receive
channel; the `set_pro3_param` tool drives it through `execute_action`. These
tests use the in-memory `FakeMidiBackend` and assert on the exact CC#, value,
and channel of the emitted messages — no real port is opened.

The CC numbers themselves are documented defaults pending hardware confirmation
(see hardware_checklist in STATE.yaml); these tests pin the message *shape* and
the param->CC mapping the code currently uses, so any change is deliberate.
"""

import pytest

from orchestrator import (
    PRO3_CC,
    PRO3_CHANNEL,
    TOOLS,
    Config,
    FakeMidiBackend,
    ForceController,
    Pro3Controller,
    SessionState,
    execute_action,
)


def _state() -> SessionState:
    return SessionState(bpm=124.0, bar=0, bars_since_change=0)


# --- Controller emits the right CC#/value/channel -------------------------


def test_set_param_emits_cc_with_mapped_number_value_and_channel():
    backend = FakeMidiBackend()
    pro3 = Pro3Controller(backend)
    pro3.set_param("cutoff", 100)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "control_change"
    assert msg.control == PRO3_CC["cutoff"]  # documented default CC
    assert msg.value == 100
    assert msg.channel == PRO3_CHANNEL  # 0-indexed channel 1 by default


def test_set_param_each_known_param_maps_to_its_documented_cc():
    backend = FakeMidiBackend()
    pro3 = Pro3Controller(backend)
    for param, cc in PRO3_CC.items():
        backend.sent.clear()
        pro3.set_param(param, 64)
        msg = backend.sent[0]
        assert msg.type == "control_change"
        assert msg.control == cc
        assert msg.value == 64
        assert msg.channel == PRO3_CHANNEL


def test_set_param_respects_configured_channel():
    backend = FakeMidiBackend()
    pro3 = Pro3Controller(backend, channel=5)  # 0-indexed channel 6
    pro3.set_param("resonance", 20)
    assert backend.sent[0].channel == 5


# --- Validation -----------------------------------------------------------


def test_set_param_unknown_param_raises():
    pro3 = Pro3Controller(FakeMidiBackend())
    with pytest.raises(ValueError):
        pro3.set_param("not_a_param", 50)


@pytest.mark.parametrize("value", [-1, 128, 200])
def test_set_param_out_of_range_value_raises(value):
    pro3 = Pro3Controller(FakeMidiBackend())
    with pytest.raises(ValueError):
        pro3.set_param("cutoff", value)


# --- Tool definition ------------------------------------------------------


def test_set_pro3_param_tool_is_registered_with_matching_enum():
    tool = next((t for t in TOOLS if t["name"] == "set_pro3_param"), None)
    assert tool is not None, "set_pro3_param tool must be registered"
    enum = tool["input_schema"]["properties"]["param"]["enum"]
    # The tool's advertised params must exactly match the CC map keys.
    assert sorted(enum) == sorted(PRO3_CC)
    value_schema = tool["input_schema"]["properties"]["value"]
    assert value_schema["minimum"] == 0 and value_schema["maximum"] == 127


def test_config_exposes_pro3_defaults():
    cfg = Config()
    assert cfg.pro3_channel == PRO3_CHANNEL
    assert isinstance(cfg.pro3_port_hint, str) and cfg.pro3_port_hint


# --- Executor routing -----------------------------------------------------


def test_execute_action_routes_set_pro3_param_to_controller():
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    pro3 = Pro3Controller(backend)
    state = _state()

    execute_action(
        {"tool": "set_pro3_param", "input": {"param": "cutoff", "value": 90}},
        force,
        state,
        pro3,
    )

    assert len(backend.sent) == 1
    assert backend.sent[0].control == PRO3_CC["cutoff"]
    assert backend.sent[0].value == 90
    # The action is recorded in rolling history like every other tool.
    assert state.last_actions[-1] == {
        "tool": "set_pro3_param",
        "input": {"param": "cutoff", "value": 90},
    }


def test_execute_action_set_pro3_param_degrades_without_controller():
    """If no Pro 3 is connected (pro3=None) the action is a no-op, not a crash —
    AI mode still runs Force-only."""
    force = ForceController(FakeMidiBackend())
    state = _state()

    # Should not raise even though no Pro 3 controller was passed.
    execute_action(
        {"tool": "set_pro3_param", "input": {"param": "cutoff", "value": 90}},
        force,
        state,
        None,
    )
    # Still recorded in history.
    assert state.last_actions[-1]["tool"] == "set_pro3_param"
