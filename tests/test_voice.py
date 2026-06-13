"""B26 — Voice-assignment concept (state field + assign_voice tool).

Voice assignment is a PURELY CONCEPTUAL layer: a map of compositional ROLE
(melody / bass / chord / pad) -> which device currently plays it. It sends no
MIDI; it is a planning aid the AI maintains in `SessionState.voice_assignments`
via the `assign_voice` tool so it composes across the rig with one clear owner
per role. These tests cover:
  - the state field exists, defaults to the rig's natural roles, serializes, and
    is per-instance (no shared dict),
  - the `assign_voice` tool is registered with role/device enums that match the
    config roster,
  - the executor re-assigns a role, clears a role to None, and degrades safely on
    unknown role/device — all without opening a real MIDI port.
No real MIDI port and no Anthropic call are ever made.
"""

import pytest

from orchestrator import (
    DEFAULT_VOICE_ASSIGNMENTS,
    TOOLS,
    VOICE_DEVICES,
    VOICE_ROLES,
    FakeMidiBackend,
    ForceController,
    SessionState,
    execute_action,
)
from orchestrator.tools import VOICE_CLEAR


def _state() -> SessionState:
    return SessionState(bpm=124.0, bar=0, bars_since_change=0)


# --- State field ----------------------------------------------------------


def test_state_defaults_to_natural_role_assignments():
    state = _state()
    assert state.voice_assignments == DEFAULT_VOICE_ASSIGNMENTS
    # The documented natural roles for the rig.
    assert state.voice_assignments["bass"] == "pro3"
    assert state.voice_assignments["melody"] == "pro2"
    assert state.voice_assignments["chord"] == "prophet6"
    assert state.voice_assignments["pad"] == "prophet6"


def test_default_assignments_cover_every_role_with_real_devices():
    """Every role has a default, and each default is a known device."""
    assert set(DEFAULT_VOICE_ASSIGNMENTS) == set(VOICE_ROLES)
    for role, device in DEFAULT_VOICE_ASSIGNMENTS.items():
        assert device in VOICE_DEVICES, f"{role} default {device!r} not in roster"


def test_voice_assignments_is_per_instance_not_shared():
    """Mutating one state's map must not leak into another (no shared dict)."""
    a = _state()
    b = _state()
    a.voice_assignments["bass"] = "pro2"
    assert b.voice_assignments["bass"] == "pro3"
    assert a.voice_assignments is not b.voice_assignments
    # And the module default itself is untouched.
    assert DEFAULT_VOICE_ASSIGNMENTS["bass"] == "pro3"


def test_session_state_serializes_voice_assignments():
    state = _state()
    assert "voice_assignments" in state.to_json()
    assert '"bass": "pro3"' in state.to_json()


# --- Tool definition ------------------------------------------------------


def test_assign_voice_tool_is_registered_with_matching_enums():
    tool = next((t for t in TOOLS if t["name"] == "assign_voice"), None)
    assert tool is not None, "assign_voice tool must be registered"
    props = tool["input_schema"]["properties"]
    # The role enum exactly matches the config roles.
    assert sorted(props["role"]["enum"]) == sorted(VOICE_ROLES)
    # The device enum is the roster plus the 'none' clear sentinel.
    assert sorted(props["device"]["enum"]) == sorted([*VOICE_DEVICES, VOICE_CLEAR])
    assert tool["input_schema"]["required"] == ["role", "device"]


# --- Executor routing -----------------------------------------------------


def test_execute_action_reassigns_a_role():
    force = ForceController(FakeMidiBackend())
    state = _state()

    execute_action(
        {"tool": "assign_voice", "input": {"role": "bass", "device": "pro2"}},
        force,
        state,
    )

    assert state.voice_assignments["bass"] == "pro2"
    # Other roles are untouched.
    assert state.voice_assignments["melody"] == "pro2"
    assert state.voice_assignments["chord"] == "prophet6"
    assert state.last_actions[-1] == {
        "tool": "assign_voice",
        "input": {"role": "bass", "device": "pro2"},
    }


@pytest.mark.parametrize("device", list(VOICE_DEVICES))
def test_execute_action_accepts_every_roster_device(device):
    force = ForceController(FakeMidiBackend())
    state = _state()
    execute_action(
        {"tool": "assign_voice", "input": {"role": "melody", "device": device}},
        force,
        state,
    )
    assert state.voice_assignments["melody"] == device


def test_execute_action_clears_a_role_to_none():
    force = ForceController(FakeMidiBackend())
    state = _state()
    execute_action(
        {"tool": "assign_voice", "input": {"role": "pad", "device": VOICE_CLEAR}},
        force,
        state,
    )
    assert state.voice_assignments["pad"] is None


def test_execute_action_sends_no_midi():
    """assign_voice is pure planning — it must never open a port or emit MIDI."""
    backend = FakeMidiBackend()
    force = ForceController(backend)
    state = _state()
    execute_action(
        {"tool": "assign_voice", "input": {"role": "chord", "device": "pro2"}},
        force,
        state,
    )
    assert backend.sent == []


def test_execute_action_unknown_role_is_ignored():
    force = ForceController(FakeMidiBackend())
    state = _state()
    before = dict(state.voice_assignments)
    execute_action(
        {"tool": "assign_voice", "input": {"role": "drums", "device": "pro2"}},
        force,
        state,
    )
    # No role added, existing map unchanged.
    assert state.voice_assignments == before
    assert "drums" not in state.voice_assignments


def test_execute_action_unknown_device_is_ignored():
    force = ForceController(FakeMidiBackend())
    state = _state()
    execute_action(
        {"tool": "assign_voice", "input": {"role": "bass", "device": "moog"}},
        force,
        state,
    )
    # Role keeps its prior (default) owner; the bad device is rejected.
    assert state.voice_assignments["bass"] == "pro3"


# --- System prompt --------------------------------------------------------


def test_system_prompt_mentions_voice_roles_and_tool():
    from orchestrator import SYSTEM_PROMPT

    for role in VOICE_ROLES:
        assert role in SYSTEM_PROMPT
    assert "assign_voice" in SYSTEM_PROMPT
    assert "voice_assignments" in SYSTEM_PROMPT
