"""B23 — Akai MPC Live 2 controller + tools.

`MpcController` fires clip/sequence launches and track stops as MIDI note_on
messages, using the SAME note-map convention as the Force (note 36 + 8*track +
scene, stops at 100 + track) on its own control channel. The `launch_mpc_clip`
and `stop_mpc_track` tools drive it through `execute_action`. These tests use
the in-memory `FakeMidiBackend` and assert on the exact note/velocity/channel of
every emitted message — no real MIDI port is ever opened.

The control channel / base notes are documented defaults pending hardware
confirmation (see hardware_checklist in STATE.yaml); these tests pin the message
*shape* and the note math the code currently uses, so any change is deliberate.
"""

import pytest

from orchestrator import (
    MPC_CLIP_BASE_NOTE,
    MPC_CONTROL_CH,
    MPC_STOP_BASE_NOTE,
    TOOLS,
    Config,
    FakeMidiBackend,
    ForceController,
    MpcController,
    SessionState,
    execute_action,
)


def _state() -> SessionState:
    return SessionState(bpm=124.0, bar=0, bars_since_change=0)


def make_mpc() -> tuple[MpcController, FakeMidiBackend]:
    backend = FakeMidiBackend()
    return MpcController(backend), backend


# --- Controller emits the right note math / velocity / channel ------------


@pytest.mark.parametrize(
    "track,scene",
    [(0, 0), (0, 7), (3, 4), (7, 7), (5, 2)],
)
def test_launch_clip_note_math(track, scene):
    """Clip note = 36 + 8*track + scene, note_on, velocity 127, MPC control channel."""
    mpc, backend = make_mpc()
    mpc.launch_clip(track, scene)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "note_on"
    assert msg.note == MPC_CLIP_BASE_NOTE + 8 * track + scene
    assert msg.note == 36 + 8 * track + scene  # same convention as Force
    assert msg.velocity == 127
    assert msg.channel == MPC_CONTROL_CH


@pytest.mark.parametrize("track", [0, 1, 4, 7])
def test_stop_track_note_math(track):
    """Stop note = 100 + track, note_on, MPC control channel."""
    mpc, backend = make_mpc()
    mpc.stop_track(track)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "note_on"
    assert msg.note == MPC_STOP_BASE_NOTE + track
    assert msg.note == 100 + track
    assert msg.channel == MPC_CONTROL_CH


def test_mpc_control_channel_is_distinct_from_force():
    """The MPC must not collide with the Force's control channel on a shared bus."""
    from orchestrator import FORCE_CONTROL_CH

    assert MPC_CONTROL_CH != FORCE_CONTROL_CH


def test_launch_clip_respects_configured_channel():
    backend = FakeMidiBackend()
    mpc = MpcController(backend, channel=3)  # 0-indexed channel 4
    mpc.launch_clip(2, 1)
    assert backend.sent[0].channel == 3


# --- Validation -----------------------------------------------------------


@pytest.mark.parametrize(
    "track,scene",
    [(-1, 0), (8, 0), (0, -1), (0, 8)],
)
def test_launch_clip_out_of_range(track, scene):
    mpc, backend = make_mpc()
    with pytest.raises(ValueError):
        mpc.launch_clip(track, scene)
    assert backend.sent == []  # nothing sent on a rejected call


@pytest.mark.parametrize("track", [-1, 8])
def test_stop_track_out_of_range(track):
    mpc, backend = make_mpc()
    with pytest.raises(ValueError):
        mpc.stop_track(track)
    assert backend.sent == []


def test_close_propagates_to_backend():
    mpc, backend = make_mpc()
    assert backend.closed is False
    mpc.close()
    assert backend.closed is True


# --- Tool definitions -----------------------------------------------------


def test_launch_mpc_clip_tool_is_registered():
    tool = next((t for t in TOOLS if t["name"] == "launch_mpc_clip"), None)
    assert tool is not None, "launch_mpc_clip tool must be registered"
    props = tool["input_schema"]["properties"]
    assert props["track"]["minimum"] == 0 and props["track"]["maximum"] == 7
    assert props["scene"]["minimum"] == 0 and props["scene"]["maximum"] == 7
    assert tool["input_schema"]["required"] == ["track", "scene"]


def test_stop_mpc_track_tool_is_registered():
    tool = next((t for t in TOOLS if t["name"] == "stop_mpc_track"), None)
    assert tool is not None, "stop_mpc_track tool must be registered"
    props = tool["input_schema"]["properties"]
    assert props["track"]["minimum"] == 0 and props["track"]["maximum"] == 7
    assert tool["input_schema"]["required"] == ["track"]


def test_config_exposes_mpc_defaults():
    cfg = Config()
    assert isinstance(cfg.mpc_port_hint, str) and cfg.mpc_port_hint


def test_config_mpc_port_hint_env_override():
    cfg = Config.from_env({"ORCH_MPC_PORT_HINT": "Akai MPC Live"})
    assert cfg.mpc_port_hint == "Akai MPC Live"


# --- Executor routing -----------------------------------------------------


def test_execute_action_routes_launch_mpc_clip_to_controller():
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    mpc = MpcController(backend)
    state = _state()

    execute_action(
        {"tool": "launch_mpc_clip", "input": {"track": 3, "scene": 2}},
        force,
        state,
        mpc=mpc,
    )

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "note_on"
    assert msg.note == 36 + 8 * 3 + 2
    assert msg.channel == MPC_CONTROL_CH
    # MPC clip state is tracked separately from the Force's active_clips.
    assert state.mpc_active_clips == [[3, 2]]
    assert state.active_clips == []
    assert state.last_actions[-1] == {
        "tool": "launch_mpc_clip",
        "input": {"track": 3, "scene": 2},
    }


def test_execute_action_launch_mpc_clip_replaces_clip_on_same_track():
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    mpc = MpcController(backend)
    state = _state()

    execute_action(
        {"tool": "launch_mpc_clip", "input": {"track": 1, "scene": 0}},
        force,
        state,
        mpc=mpc,
    )
    execute_action(
        {"tool": "launch_mpc_clip", "input": {"track": 1, "scene": 5}},
        force,
        state,
        mpc=mpc,
    )
    # Only one clip per track stays active (the latest).
    assert state.mpc_active_clips == [[1, 5]]


def test_execute_action_routes_stop_mpc_track_to_controller():
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    mpc = MpcController(backend)
    state = _state()
    state.mpc_active_clips = [[2, 4]]

    execute_action(
        {"tool": "stop_mpc_track", "input": {"track": 2}},
        force,
        state,
        mpc=mpc,
    )

    assert len(backend.sent) == 1
    assert backend.sent[0].note == 100 + 2
    assert backend.sent[0].channel == MPC_CONTROL_CH
    assert state.mpc_active_clips == []  # cleared the stopped track


def test_execute_action_launch_mpc_clip_degrades_without_controller():
    """If no MPC is connected (mpc=None) the action is a no-op send-wise, not a
    crash — AI mode still runs, and state still records the intent."""
    force = ForceController(FakeMidiBackend())
    state = _state()

    execute_action(
        {"tool": "launch_mpc_clip", "input": {"track": 0, "scene": 0}},
        force,
        state,
        mpc=None,
    )
    # No crash; intent recorded in both state fields.
    assert state.mpc_active_clips == [[0, 0]]
    assert state.last_actions[-1]["tool"] == "launch_mpc_clip"


def test_execute_action_stop_mpc_track_degrades_without_controller():
    force = ForceController(FakeMidiBackend())
    state = _state()
    state.mpc_active_clips = [[0, 0]]

    execute_action(
        {"tool": "stop_mpc_track", "input": {"track": 0}},
        force,
        state,
        mpc=None,
    )
    assert state.mpc_active_clips == []
    assert state.last_actions[-1]["tool"] == "stop_mpc_track"


def test_session_state_serializes_mpc_active_clips():
    state = _state()
    assert "mpc_active_clips" in state.to_json()
