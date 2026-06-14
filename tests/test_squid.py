"""B41 — Pioneer Toraiz Squid controller over documented MIDI.

`SquidController` arranges the Squid as a DELEGATED SEQUENCER over the documented
MIDI control surface ONLY — there is NO SysEx serializer (the B40 research gate
established no public Squid SysEx pattern-dump format exists). Two capability
groups, both asserted here against the in-memory `FakeMidiBackend` (no real MIDI
port is ever opened):

  (1) TRANSPORT — System Real-Time Start (0xFA) / Stop (0xFC) / Continue (0xFB),
      plus an optional MIDI clock pulse (0xF8). Channel-less.
  (2) ARRANGEMENT MACROS — `select_pattern` (Program Change, program = pattern,
      on the track's channel) and `mute_track` / `unmute_track` (Control Change
      CC `SQUID_MUTE_CC`, value 127 = mute / 0 = unmute, on the track's channel).

The base channel, per-track channel layout, mute CC, and the pattern-select /
mute-via-MIDI mapping itself are documented defaults pending hardware
confirmation (see hardware_checklist in STATE.yaml — whether mute/unmute and
pattern-change accept INCOMING MIDI on the real unit must be verified). These
tests pin the emitted message *shape* the code currently uses, so any change is
deliberate. They also guard the core B41 constraint: the controller NEVER emits
SysEx.
"""

import mido
import pytest

from orchestrator import (
    SQUID_BASE_CHANNEL,
    SQUID_MUTE_CC,
    SQUID_PATTERN_COUNT,
    SQUID_PORT_HINT,
    SQUID_TRACK_COUNT,
    Config,
    FakeMidiBackend,
    ForceController,
    SessionState,
    SquidController,
    SYSTEM_PROMPT,
    TOOLS,
    execute_action,
)


def make_squid() -> tuple[SquidController, FakeMidiBackend]:
    backend = FakeMidiBackend()
    return SquidController(backend), backend


def _state() -> SessionState:
    return SessionState(bpm=124.0, bar=0, bars_since_change=0)


# --- Transport: System Real-Time messages (channel-less) ------------------


def test_start_emits_system_realtime_start():
    squid, backend = make_squid()
    squid.start()

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "start"
    assert msg.bytes() == [0xFA]


def test_stop_emits_system_realtime_stop():
    squid, backend = make_squid()
    squid.stop()

    assert len(backend.sent) == 1
    assert backend.sent[0].type == "stop"
    assert backend.sent[0].bytes() == [0xFC]


def test_continue_emits_system_realtime_continue():
    squid, backend = make_squid()
    squid.continue_()

    assert len(backend.sent) == 1
    assert backend.sent[0].type == "continue"
    assert backend.sent[0].bytes() == [0xFB]


def test_clock_tick_emits_midi_clock_pulse():
    squid, backend = make_squid()
    squid.clock_tick()

    assert len(backend.sent) == 1
    assert backend.sent[0].type == "clock"
    assert backend.sent[0].bytes() == [0xF8]


def test_transport_messages_carry_no_channel():
    """Start/Stop/Continue/clock are System Real-Time — they must be channel-less."""
    squid, backend = make_squid()
    squid.start()
    squid.stop()
    squid.continue_()
    squid.clock_tick()
    assert all(not hasattr(m, "channel") for m in backend.sent)


# --- Arrangement macro: pattern-select via Program Change -----------------


@pytest.mark.parametrize(
    "track,pattern",
    [(0, 0), (0, 15), (3, 4), (15, 15), (7, 2)],
)
def test_select_pattern_emits_program_change(track, pattern):
    """Pattern-select = Program Change, program = pattern, on the track's channel."""
    squid, backend = make_squid()
    squid.select_pattern(track, pattern)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "program_change"
    assert msg.program == pattern
    assert msg.channel == SQUID_BASE_CHANNEL + track


def test_select_pattern_track_channel_math():
    """Track T addresses channel base + T (each track independently addressable)."""
    backend = FakeMidiBackend()
    squid = SquidController(backend, base_channel=2)
    squid.select_pattern(track=3, pattern=1)
    assert backend.sent[0].channel == 2 + 3


# --- Arrangement macro: mute / unmute via Control Change ------------------


@pytest.mark.parametrize("track", [0, 1, 7, 15])
def test_mute_track_emits_cc_127(track):
    squid, backend = make_squid()
    squid.mute_track(track)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "control_change"
    assert msg.control == SQUID_MUTE_CC
    assert msg.value == 127
    assert msg.channel == SQUID_BASE_CHANNEL + track


@pytest.mark.parametrize("track", [0, 1, 7, 15])
def test_unmute_track_emits_cc_0(track):
    squid, backend = make_squid()
    squid.unmute_track(track)

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "control_change"
    assert msg.control == SQUID_MUTE_CC
    assert msg.value == 0
    assert msg.channel == SQUID_BASE_CHANNEL + track


def test_set_track_muted_dispatches_to_mute_and_unmute():
    squid, backend = make_squid()
    squid.set_track_muted(2, True)
    squid.set_track_muted(2, False)

    assert [m.value for m in backend.sent] == [127, 0]
    assert all(
        m.type == "control_change" and m.control == SQUID_MUTE_CC for m in backend.sent
    )


def test_mute_respects_configured_base_channel():
    backend = FakeMidiBackend()
    squid = SquidController(backend, base_channel=4)
    squid.mute_track(1)
    assert backend.sent[0].channel == 4 + 1


# --- Validation -----------------------------------------------------------


@pytest.mark.parametrize("track", [-1, SQUID_TRACK_COUNT])
def test_select_pattern_track_out_of_range(track):
    squid, backend = make_squid()
    with pytest.raises(ValueError):
        squid.select_pattern(track, 0)
    assert backend.sent == []  # nothing sent on a rejected call


@pytest.mark.parametrize("pattern", [-1, SQUID_PATTERN_COUNT])
def test_select_pattern_pattern_out_of_range(pattern):
    squid, backend = make_squid()
    with pytest.raises(ValueError):
        squid.select_pattern(0, pattern)
    assert backend.sent == []


@pytest.mark.parametrize("track", [-1, SQUID_TRACK_COUNT])
def test_mute_track_out_of_range(track):
    squid, backend = make_squid()
    with pytest.raises(ValueError):
        squid.mute_track(track)
    with pytest.raises(ValueError):
        squid.unmute_track(track)
    assert backend.sent == []


# --- The B41 hard constraint: NO SysEx ever -------------------------------


def test_controller_never_emits_sysex():
    """B41/B40: the Squid has no public SysEx pattern format — the controller must
    drive it over documented MIDI only and never emit a System Exclusive message."""
    squid, backend = make_squid()
    squid.start()
    squid.stop()
    squid.continue_()
    squid.clock_tick()
    for t in range(SQUID_TRACK_COUNT):
        squid.select_pattern(t, t % SQUID_PATTERN_COUNT)
        squid.mute_track(t)
        squid.unmute_track(t)

    assert backend.sent, "controller should have emitted messages"
    assert all(m.type != "sysex" for m in backend.sent)
    # Only the documented message families appear: transport/clock, program_change
    # (pattern-select), control_change (mute/unmute).
    allowed = {"start", "stop", "continue", "clock", "program_change", "control_change"}
    assert {m.type for m in backend.sent} <= allowed


def test_emitted_bytes_are_well_formed_midi():
    """Every emitted message round-trips to/from raw MIDI bytes (real wire shape)."""
    squid, backend = make_squid()
    squid.start()
    squid.select_pattern(5, 3)
    squid.mute_track(5)
    for msg in backend.sent:
        assert mido.Message.from_bytes(msg.bytes()) == msg


# --- Lifecycle ------------------------------------------------------------


def test_close_propagates_to_backend():
    squid, backend = make_squid()
    assert backend.closed is False
    squid.close()
    assert backend.closed is True


# --- Config defaults / env override ---------------------------------------


def test_config_exposes_squid_defaults():
    cfg = Config()
    assert isinstance(cfg.squid_port_hint, str) and cfg.squid_port_hint
    assert cfg.squid_port_hint == SQUID_PORT_HINT
    assert cfg.squid_base_channel == SQUID_BASE_CHANNEL


def test_config_squid_port_hint_env_override():
    cfg = Config.from_env({"ORCH_SQUID_PORT_HINT": "Toraiz SQUID"})
    assert cfg.squid_port_hint == "Toraiz SQUID"


def test_config_squid_base_channel_env_override():
    # The override path threads ORCH_SQUID_BASE_CHANNEL through. With a 16-track
    # Squid the only base that keeps every track on a valid MIDI channel is 0
    # (base + (track_count - 1) <= 15), so 0 is what a real rig uses; assert the
    # env value round-trips.
    cfg = Config.from_env({"ORCH_SQUID_BASE_CHANNEL": "0"})
    assert cfg.squid_base_channel == 0


def test_config_rejects_squid_base_channel_that_overflows_tracks():
    """A base channel that pushes the top track past channel 15 fails fast (F4):
    base + (SQUID_TRACK_COUNT - 1) must be <= 15."""
    with pytest.raises(ValueError, match="squid_base_channel"):
        Config.from_env({"ORCH_SQUID_BASE_CHANNEL": "5"})
    with pytest.raises(ValueError, match="squid_base_channel"):
        Config(squid_base_channel=1)  # 1 + 15 = 16 > 15


def test_squid_track_and_pattern_counts():
    """The Squid is a 16-track sequencer with 16 patterns per track."""
    assert SQUID_TRACK_COUNT == 16
    assert SQUID_PATTERN_COUNT == 16


def test_squid_controller_is_exported():
    import orchestrator

    assert "SquidController" in orchestrator.__all__


# --- B42: arrangement decision shape — tools + executor routing -----------
#
# B42 gives the AI a way to ARRANGE the Squid (select a pre-loaded pattern on a
# track, mute/unmute a track, run the transport) rather than write notes into it.
# These tests assert the arrangement *actions* route through `execute_action` to
# the B41 SquidController and emit the right MIDI via FakeMidiBackend.


def _squid_tool(name: str) -> dict:
    return next(t for t in TOOLS if t["name"] == name)


def test_arrangement_tools_are_registered():
    """The three B42 arrangement tools are in the AI's toolkit."""
    names = {t["name"] for t in TOOLS}
    assert {
        "select_squid_pattern",
        "set_squid_track_mute",
        "set_squid_transport",
    } <= names


def test_arrangement_tools_have_no_note_writing_surface():
    """B42 hard constraint: the AI ARRANGES the Squid, it never writes notes —
    so no Squid tool exposes a `note`/`notes` input (that's the synths' job)."""
    for name in ("select_squid_pattern", "set_squid_track_mute", "set_squid_transport"):
        props = _squid_tool(name)["input_schema"]["properties"]
        assert "note" not in props and "notes" not in props


def test_select_pattern_enums_match_the_squid_dimensions():
    """Tool bounds derive from the Squid's real 16×16 track/pattern grid."""
    props = _squid_tool("select_squid_pattern")["input_schema"]["properties"]
    assert props["track"]["maximum"] == SQUID_TRACK_COUNT - 1
    assert props["pattern"]["maximum"] == SQUID_PATTERN_COUNT - 1


def test_execute_action_routes_select_pattern_to_controller():
    """select_squid_pattern → SquidController.select_pattern → Program Change."""
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    squid = SquidController(backend)
    state = _state()

    execute_action(
        {"tool": "select_squid_pattern", "input": {"track": 3, "pattern": 5}},
        force,
        state,
        squid=squid,
    )

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "program_change"
    assert msg.program == 5
    assert msg.channel == SQUID_BASE_CHANNEL + 3
    # Arrangement echoed in state so the next decision sees it (str track key).
    assert state.squid_patterns["3"] == 5
    assert state.last_actions[-1] == {
        "tool": "select_squid_pattern",
        "input": {"track": 3, "pattern": 5},
    }


def test_execute_action_routes_mute_track_to_controller():
    """set_squid_track_mute(muted=True) → SquidController.mute_track → CC 127."""
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    squid = SquidController(backend)
    state = _state()

    execute_action(
        {"tool": "set_squid_track_mute", "input": {"track": 2, "muted": True}},
        force,
        state,
        squid=squid,
    )

    assert len(backend.sent) == 1
    msg = backend.sent[0]
    assert msg.type == "control_change"
    assert msg.control == SQUID_MUTE_CC
    assert msg.value == 127
    assert msg.channel == SQUID_BASE_CHANNEL + 2
    assert state.squid_muted_tracks == [2]


def test_execute_action_routes_unmute_track_to_controller():
    """set_squid_track_mute(muted=False) → SquidController.unmute_track → CC 0,
    and clears the track from the muted-tracks state."""
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    squid = SquidController(backend)
    state = _state()
    state.squid_muted_tracks = [2, 5]

    execute_action(
        {"tool": "set_squid_track_mute", "input": {"track": 2, "muted": False}},
        force,
        state,
        squid=squid,
    )

    assert backend.sent[0].type == "control_change"
    assert backend.sent[0].value == 0
    assert backend.sent[0].channel == SQUID_BASE_CHANNEL + 2
    assert state.squid_muted_tracks == [5]


@pytest.mark.parametrize(
    "action,want_type,want_bytes",
    [
        ("start", "start", [0xFA]),
        ("stop", "stop", [0xFC]),
        ("continue", "continue", [0xFB]),
    ],
)
def test_execute_action_routes_transport_to_controller(action, want_type, want_bytes):
    """set_squid_transport routes start/stop/continue to the controller's
    System Real-Time transport messages."""
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    squid = SquidController(backend)
    state = _state()

    execute_action(
        {"tool": "set_squid_transport", "input": {"action": action}},
        force,
        state,
        squid=squid,
    )

    assert len(backend.sent) == 1
    assert backend.sent[0].type == want_type
    assert backend.sent[0].bytes() == want_bytes


def test_execute_action_squid_degrades_without_controller():
    """With squid=None the arrangement actions are a no-op send-wise (no crash),
    and the AI's pattern intent is still recorded in state."""
    force = ForceController(FakeMidiBackend())
    state = _state()

    execute_action(
        {"tool": "select_squid_pattern", "input": {"track": 1, "pattern": 7}},
        force,
        state,
        squid=None,
    )
    execute_action(
        {"tool": "set_squid_transport", "input": {"action": "start"}},
        force,
        state,
        squid=None,
    )

    assert state.squid_patterns["1"] == 7
    assert state.last_actions[-1]["tool"] == "set_squid_transport"


def test_execute_action_select_pattern_out_of_range_is_ignored():
    """An out-of-range pattern is warned-and-skipped, not a crash, and emits no
    MIDI and records no arrangement (mirrors the other validated tool paths)."""
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    squid = SquidController(backend)
    state = _state()

    execute_action(
        {
            "tool": "select_squid_pattern",
            "input": {"track": 0, "pattern": SQUID_PATTERN_COUNT},
        },
        force,
        state,
        squid=squid,
    )

    assert backend.sent == []  # rejected — nothing went to the wire
    assert "0" not in state.squid_patterns


def test_execute_action_squid_arrangement_never_emits_sysex():
    """B42 inherits the B40/B41 constraint: arranging the Squid through the
    executor must never produce a SysEx message."""
    backend = FakeMidiBackend()
    force = ForceController(FakeMidiBackend())
    squid = SquidController(backend)
    state = _state()

    for action in (
        {"tool": "set_squid_transport", "input": {"action": "start"}},
        {"tool": "select_squid_pattern", "input": {"track": 0, "pattern": 1}},
        {"tool": "set_squid_track_mute", "input": {"track": 0, "muted": True}},
        {"tool": "set_squid_track_mute", "input": {"track": 0, "muted": False}},
    ):
        execute_action(action, force, state, squid=squid)

    assert backend.sent
    assert all(m.type != "sysex" for m in backend.sent)


def test_system_prompt_frames_squid_as_arranged_not_written():
    """The system prompt must tell the AI it ARRANGES the Squid's pre-loaded
    patterns rather than writing notes into it (the B42 decision shape)."""
    assert "Squid" in SYSTEM_PROMPT
    assert "DELEGATED SEQUENCER" in SYSTEM_PROMPT
    assert "select_squid_pattern" in SYSTEM_PROMPT


def test_session_state_serializes_squid_arrangement():
    state = _state()
    blob = state.to_json()
    assert "squid_patterns" in blob
    assert "squid_muted_tracks" in blob
