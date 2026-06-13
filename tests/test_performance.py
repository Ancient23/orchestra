"""B13 — K-Board performance mode.

The B12 decision was (a) performance mode: the human's K-Board notes pass
through to an AI-selected target synth's MIDI output while the AI orchestrates
the rest of the rig around them. The listener gains a runtime mode
("listening" | "performance", default "listening" so B11 is unchanged) and a
forward target; in performance mode `KBoardListener._on_message` forwards
note_on/note_off (+ pitch-bend / channel aftertouch) to the current target's
output on that synth's receive channel, while the B11 summarization keeps
running in parallel. The AI curates the target via the `set_performance_target`
tool (Stage 1 enum: `pro3` only).

These tests push SYNTHETIC events into the listener via a `FakeMidiInputBackend`
and assert forwarded output bytes on a `FakeMidiBackend` — no real input or
output port is ever opened, no API is called.
"""

import asyncio

import mido
import pytest

from orchestrator import (
    PERFORMANCE_TARGET,
    PERFORMANCE_TARGETS,
    PRO3_CHANNEL,
    TOOLS,
    BarClock,
    Config,
    FakeMidiBackend,
    FakeMidiInputBackend,
    ForceController,
    KBoardListener,
    MusicAgent,
    Pro3Controller,
    SessionState,
    execute_action,
    loop_ai,
)


def _note_on(note: int, velocity: int = 100, channel: int = 3) -> mido.Message:
    # Channel 3 on purpose: the K-Board sends on some channel; the forward must
    # re-stamp it onto the Pro 3's receive channel, so a non-zero source channel
    # proves the re-channeling rather than a passthrough of the original.
    return mido.Message("note_on", note=note, velocity=velocity, channel=channel)


def _note_off(note: int, channel: int = 3) -> mido.Message:
    return mido.Message("note_off", note=note, velocity=0, channel=channel)


def _perf_listener(in_backend, out_backend, channel=PRO3_CHANNEL, **kw):
    """Listener in performance mode routing to a Pro 3 on `out_backend`."""
    pro3 = Pro3Controller(out_backend, channel=channel)
    listener = KBoardListener(
        in_backend, mode="performance", targets={"pro3": pro3}, **kw
    )
    return listener, pro3


def _state() -> SessionState:
    return SessionState(bpm=124.0, bar=0, bars_since_change=0)


# --- Performance mode forwards notes to the target output ------------------


def test_performance_mode_forwards_note_on_to_target_on_target_channel():
    in_backend = FakeMidiInputBackend()
    out_backend = FakeMidiBackend()
    _perf_listener(in_backend, out_backend)

    in_backend.feed(_note_on(60, velocity=100, channel=3))

    assert len(out_backend.sent) == 1
    msg = out_backend.sent[0]
    assert msg.type == "note_on"
    assert msg.note == 60
    assert msg.velocity == 100
    # Re-stamped onto the Pro 3's receive channel, not the K-Board's source ch.
    assert msg.channel == PRO3_CHANNEL


def test_performance_mode_forwards_note_off():
    in_backend = FakeMidiInputBackend()
    out_backend = FakeMidiBackend()
    _perf_listener(in_backend, out_backend)

    in_backend.feed(_note_on(64))
    in_backend.feed(_note_off(64))

    assert [m.type for m in out_backend.sent] == ["note_on", "note_off"]
    assert out_backend.sent[1].note == 64
    assert out_backend.sent[1].channel == PRO3_CHANNEL


def test_performance_mode_forwards_pitchbend_and_aftertouch():
    in_backend = FakeMidiInputBackend()
    out_backend = FakeMidiBackend()
    _perf_listener(in_backend, out_backend)

    in_backend.feed(mido.Message("pitchwheel", pitch=2000, channel=3))
    in_backend.feed(mido.Message("aftertouch", value=80, channel=3))

    types = [m.type for m in out_backend.sent]
    assert "pitchwheel" in types
    assert "aftertouch" in types
    for m in out_backend.sent:
        assert m.channel == PRO3_CHANNEL


def test_performance_mode_does_not_forward_polytouch_or_cc():
    """Only the cheap, musically relevant types pass; polytouch/CC are dropped."""
    in_backend = FakeMidiInputBackend()
    out_backend = FakeMidiBackend()
    _perf_listener(in_backend, out_backend)

    in_backend.feed(mido.Message("polytouch", note=60, value=50, channel=3))
    in_backend.feed(mido.Message("control_change", control=1, value=64, channel=3))

    assert out_backend.sent == []


def test_pro3_forward_returns_true_only_for_forwardable_types():
    out_backend = FakeMidiBackend()
    pro3 = Pro3Controller(out_backend)
    assert pro3.forward(mido.Message("note_on", note=60, velocity=90)) is True
    assert pro3.forward(mido.Message("polytouch", note=60, value=50)) is False
    # The polytouch was not sent (only the note_on).
    assert len(out_backend.sent) == 1


# --- Listening mode stays B11: no forwarding -------------------------------


def test_listening_mode_does_not_forward():
    """The SAME fed events that forward in performance mode emit nothing in
    listening mode — B11 behaviour is intact."""
    in_backend = FakeMidiInputBackend()
    out_backend = FakeMidiBackend()
    pro3 = Pro3Controller(out_backend)
    # Default mode is listening even though a target is wired.
    listener = KBoardListener(in_backend, mode="listening", targets={"pro3": pro3})

    in_backend.feed(_note_on(60))
    in_backend.feed(_note_off(60))
    in_backend.feed(mido.Message("aftertouch", value=120, channel=3))

    assert out_backend.sent == []
    # ...but the summary still captured the input (listening behaviour).
    assert listener.summary() != ""


def test_default_mode_is_listening():
    listener = KBoardListener(FakeMidiInputBackend())
    assert listener.mode == "listening"


# --- Summarization keeps running in parallel during performance ------------


def test_performance_mode_still_summarizes_in_parallel():
    in_backend = FakeMidiInputBackend()
    out_backend = FakeMidiBackend()
    listener, _ = _perf_listener(in_backend, out_backend)

    for n in (60, 63, 67, 70, 74):  # Cm9, all held
        in_backend.feed(_note_on(n))
    in_backend.feed(mido.Message("aftertouch", value=120, channel=3))

    # Notes were forwarded (5 note_on + 1 aftertouch)...
    assert len(out_backend.sent) == 6
    # ...AND the listener still produced the listening-mode summary.
    summary = listener.summary()
    assert "Cmin9" in summary
    assert "heavy sustained pressure" in summary


# --- set_target validation + re-routing ------------------------------------


def test_set_target_rejects_unknown_target():
    in_backend = FakeMidiInputBackend()
    listener, _ = _perf_listener(in_backend, FakeMidiBackend())
    with pytest.raises(ValueError):
        listener.set_target("prophet6")  # not a Stage-1 target


def test_switching_target_reroutes_subsequent_notes():
    """Two targets on separate backends: notes go to the current target only,
    and switching re-routes subsequent notes to the new one."""
    in_backend = FakeMidiInputBackend()
    out_a = FakeMidiBackend()
    out_b = FakeMidiBackend()
    pro3 = Pro3Controller(out_a)
    other = Pro3Controller(out_b, channel=7)
    listener = KBoardListener(
        in_backend,
        mode="performance",
        targets={"pro3": pro3, "other": other},
        target="pro3",
    )

    in_backend.feed(_note_on(60))  # → pro3 (out_a)
    listener.set_target("other")
    in_backend.feed(_note_on(64))  # → other (out_b)

    assert [m.note for m in out_a.sent] == [60]
    assert [m.note for m in out_b.sent] == [64]
    assert out_b.sent[0].channel == 7  # routed on the new target's channel
    assert listener.target == "other"


def test_set_mode_switches_forwarding_on_and_off():
    in_backend = FakeMidiInputBackend()
    out_backend = FakeMidiBackend()
    pro3 = Pro3Controller(out_backend)
    listener = KBoardListener(in_backend, mode="listening", targets={"pro3": pro3})

    in_backend.feed(_note_on(60))  # listening: not forwarded
    assert out_backend.sent == []

    listener.set_mode("performance")
    in_backend.feed(_note_on(64))  # performance: forwarded
    assert [m.note for m in out_backend.sent] == [64]


def test_unknown_mode_raises_in_constructor_and_setter():
    with pytest.raises(ValueError):
        KBoardListener(FakeMidiInputBackend(), mode="conductor")
    listener = KBoardListener(FakeMidiInputBackend())
    with pytest.raises(ValueError):
        listener.set_mode("conductor")


# --- The set_performance_target tool ---------------------------------------


def test_set_performance_target_tool_is_registered_with_matching_enum():
    tool = next((t for t in TOOLS if t["name"] == "set_performance_target"), None)
    assert tool is not None, "set_performance_target tool must be registered"
    enum = tool["input_schema"]["properties"]["target"]["enum"]
    assert enum == list(PERFORMANCE_TARGETS)
    assert "pro3" in enum


# --- execute_action routing for set_performance_target ---------------------


def test_execute_action_set_performance_target_reroutes_listener():
    in_backend = FakeMidiInputBackend()
    out_a = FakeMidiBackend()
    out_b = FakeMidiBackend()
    pro3 = Pro3Controller(out_a)
    other = Pro3Controller(out_b, channel=7)
    listener = KBoardListener(
        in_backend,
        mode="performance",
        targets={"pro3": pro3, "other": other},
        target="other",
    )
    force = ForceController(FakeMidiBackend())
    state = _state()

    execute_action(
        {"tool": "set_performance_target", "input": {"target": "pro3"}},
        force,
        state,
        pro3,
        listener,
    )

    assert listener.target == "pro3"
    assert state.performance_target == "pro3"
    # Recorded in rolling history like every tool.
    assert state.last_actions[-1] == {
        "tool": "set_performance_target",
        "input": {"target": "pro3"},
    }
    # Subsequent notes now route to pro3 (out_a), proving the re-route stuck.
    in_backend.feed(_note_on(60))
    assert [m.note for m in out_a.sent] == [60]
    assert out_b.sent == []


def test_execute_action_set_performance_target_without_kboard_records_intent():
    """No K-Board connected: the action is a no-op route but still records the
    AI's chosen target in state (and does not crash)."""
    force = ForceController(FakeMidiBackend())
    state = _state()

    execute_action(
        {"tool": "set_performance_target", "input": {"target": "pro3"}},
        force,
        state,
        None,
        None,
    )
    assert state.performance_target == "pro3"
    assert state.last_actions[-1]["tool"] == "set_performance_target"


def test_execute_action_set_performance_target_unknown_target_is_noop():
    force = ForceController(FakeMidiBackend())
    state = _state()
    # An invalid target (shouldn't happen — the enum guards it — but be safe).
    execute_action(
        {"tool": "set_performance_target", "input": {"target": "prophet6"}},
        force,
        state,
        None,
        None,
    )
    # State unchanged (still the default), but recorded in history.
    assert state.performance_target == PERFORMANCE_TARGET
    assert state.last_actions[-1]["tool"] == "set_performance_target"


# --- Config: mode + target with env overrides + validation -----------------


def test_config_exposes_kboard_mode_and_performance_target_defaults():
    cfg = Config()
    assert cfg.kboard_mode == "listening"
    assert cfg.performance_target == "pro3"


def test_config_from_env_overrides_mode_and_target():
    cfg = Config.from_env(
        env={"ORCH_KBOARD_MODE": "performance", "ORCH_PERFORMANCE_TARGET": "pro3"}
    )
    assert cfg.kboard_mode == "performance"
    assert cfg.performance_target == "pro3"


def test_config_rejects_unknown_mode_and_target():
    with pytest.raises(ValueError):
        Config(kboard_mode="conductor")
    with pytest.raises(ValueError):
        Config(performance_target="prophet6")


# --- End-to-end through loop_ai (no hardware) ------------------------------


class _RecordingClient:
    def __init__(self):
        self.last_request = None
        self.messages = self

    async def create(self, **kwargs):
        self.last_request = kwargs
        return _FakeResponse()


class _FakeResponse:
    content: list = []


def test_loop_ai_performance_mode_forwards_and_summarizes():
    """In performance mode, notes fed during the cycle are forwarded to the
    Pro 3 output AND summarized into the request the agent builds — both paths
    run with no hardware and no API."""
    in_backend = FakeMidiInputBackend()
    out_backend = FakeMidiBackend()
    listener, pro3 = _perf_listener(in_backend, out_backend)

    # Human holds a Cm9 with heavy pressure before the decision fires.
    for n in (60, 63, 67, 70, 74):
        in_backend.feed(_note_on(n))
    in_backend.feed(mido.Message("aftertouch", value=120, channel=3))

    stub = _RecordingClient()
    agent = MusicAgent(client=stub)
    force = ForceController(FakeMidiBackend())
    clock = BarClock(bpm=100000.0)

    async def driver():
        task = asyncio.create_task(
            loop_ai(
                force,
                clock,
                agent,
                decision_interval_bars=1,
                pro3=pro3,
                kboard=listener,
            )
        )
        while stub.last_request is None:
            await asyncio.sleep(0.001)
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    asyncio.run(driver())

    # Forwarded: 5 note_on + 1 aftertouch reached the Pro 3 output.
    forwarded = [m for m in out_backend.sent if m.type in ("note_on", "aftertouch")]
    assert len(forwarded) == 6
    for m in forwarded:
        assert m.channel == PRO3_CHANNEL
    # Summarized: the same playing reached the agent's request.
    user_turn = stub.last_request["messages"][0]["content"]
    assert "holding Cmin9" in user_turn
    assert "heavy sustained pressure" in user_turn
