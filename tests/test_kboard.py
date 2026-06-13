"""B11 — K-Board Pro 4 listening mode.

The orchestrator runs the K-Board in "listening mode": it captures what the
human plays as data and feeds a rolling summary into the next AI decision. It
does NOT pass notes through to a synth and does NOT fire tool calls (those are
performance/conductor modes, gated behind B12).

These tests feed SYNTHETIC MIDI-in events into the listener via a
`FakeMidiInputBackend` — no real input port is ever opened. They assert:
  - the rolling `user_input` summary the listener produces (held notes, chord
    recognition, sustained pressure, "just played" after release),
  - that this summary reaches the agent's request (lands in SessionState and is
    serialized into the messages decide() sends), wired through loop_ai.
"""

import asyncio

import mido

from orchestrator import (
    BarClock,
    Config,
    FakeMidiBackend,
    FakeMidiInputBackend,
    ForceController,
    KBoardListener,
    MusicAgent,
    SessionState,
    describe_chord,
    loop_ai,
    note_name,
)


def _note_on(note: int, velocity: int = 100, channel: int = 0) -> mido.Message:
    return mido.Message("note_on", note=note, velocity=velocity, channel=channel)


def _note_off(note: int, channel: int = 0) -> mido.Message:
    return mido.Message("note_off", note=note, velocity=0, channel=channel)


# --- Note / chord naming ---------------------------------------------------


def test_note_name_uses_middle_c_is_c4():
    assert note_name(60) == "C4"
    assert note_name(61) == "C#4"
    assert note_name(48) == "C3"
    assert note_name(69) == "A4"


def test_describe_chord_recognizes_common_triads_in_any_inversion():
    # C major: C E G
    assert describe_chord([60, 64, 67]) == "C"
    # C minor: C Eb G
    assert describe_chord([60, 63, 67]) == "Cmin"
    # The quality match is octave-agnostic (root pitch class stays on the
    # bottom): C2 + E4 + G4 is still a C major triad.
    assert describe_chord([48, 64, 67]) == "C"


def test_describe_chord_recognizes_extended_voicings():
    # Cm9: C Eb G Bb D
    assert describe_chord([60, 63, 67, 70, 74]) == "Cmin9"
    # Cmaj7: C E G B
    assert describe_chord([60, 64, 67, 71]) == "Cmaj7"


def test_describe_chord_single_note_and_unknown_shape():
    assert describe_chord([60]) == "C4"
    assert describe_chord([]) == ""
    # A shape not in the table falls back to a slash-joined pitch list.
    weird = describe_chord([60, 61, 62])
    assert weird == "C/C#/D"


# --- Listener summary from synthetic events --------------------------------


def test_summary_empty_when_nothing_played():
    listener = KBoardListener(FakeMidiInputBackend())
    assert listener.summary() == ""


def test_summary_reports_held_chord():
    backend = FakeMidiInputBackend()
    listener = KBoardListener(backend)
    for n in (60, 63, 67, 70, 74):  # Cm9, all held
        backend.feed(_note_on(n))
    summary = listener.summary()
    assert "holding" in summary
    assert "Cmin9" in summary


def test_summary_reports_sustained_pressure():
    backend = FakeMidiInputBackend()
    listener = KBoardListener(backend)
    backend.feed(_note_on(60))
    backend.feed(_note_on(63))
    backend.feed(_note_on(67))
    backend.feed(mido.Message("aftertouch", value=120, channel=0))
    summary = listener.summary()
    assert "Cmin" in summary
    assert "heavy sustained pressure" in summary


def test_summary_reports_poly_pressure():
    backend = FakeMidiInputBackend()
    listener = KBoardListener(backend)
    backend.feed(_note_on(60))
    backend.feed(mido.Message("polytouch", note=60, value=60, channel=0))
    assert "moderate pressure" in listener.summary()


def test_summary_after_release_reports_just_played():
    backend = FakeMidiInputBackend()
    listener = KBoardListener(backend)
    # Play and fully release a C major triad.
    for n in (60, 64, 67):
        backend.feed(_note_on(n))
    for n in (60, 64, 67):
        backend.feed(_note_off(n))
    summary = listener.summary()
    assert "just played" in summary
    assert "C" in summary
    # Nothing is held anymore.
    assert "holding" not in summary


def test_held_notes_win_over_released_history():
    backend = FakeMidiInputBackend()
    listener = KBoardListener(backend)
    backend.feed(_note_on(48))  # play & release one note
    backend.feed(_note_off(48))
    backend.feed(_note_on(67))  # now hold a different one
    summary = listener.summary()
    assert summary.startswith("holding")


def test_clear_resets_pressure_and_recent_but_keeps_held():
    backend = FakeMidiInputBackend()
    listener = KBoardListener(backend)
    backend.feed(_note_on(60))
    backend.feed(_note_on(64))
    backend.feed(_note_on(67))
    backend.feed(mido.Message("aftertouch", value=120, channel=0))
    assert "heavy sustained pressure" in listener.summary()

    listener.clear()
    # Notes are still physically held → still "holding", but pressure is gone.
    summary = listener.summary()
    assert summary.startswith("holding")
    assert "pressure" not in summary

    # After releasing everything and clearing, the summary goes empty.
    for n in (60, 64, 67):
        backend.feed(_note_off(n))
    listener.clear()
    assert listener.summary() == ""


# --- Config ----------------------------------------------------------------


def test_config_exposes_kboard_port_hint_with_env_override():
    assert Config().kboard_port_hint == "K-Board"
    cfg = Config.from_env(env={"ORCH_KBOARD_PORT_HINT": "Keith McMillen"})
    assert cfg.kboard_port_hint == "Keith McMillen"


# --- The summary reaches the agent request ---------------------------------


class _RecordingClient:
    """Records the request decide() builds; returns no tool calls."""

    def __init__(self):
        self.last_request = None
        self.messages = self

    async def create(self, **kwargs):
        self.last_request = kwargs
        return _FakeResponse()


class _FakeResponse:
    content: list = []


def test_user_input_field_serializes_into_decide_request():
    """A populated user_input lands in the JSON the agent sends to Claude."""
    stub = _RecordingClient()
    agent = MusicAgent(client=stub)
    state = SessionState(bpm=124.0, bar=0, bars_since_change=0)
    state.user_input = "holding Cmin9, heavy sustained pressure"

    asyncio.run(agent.decide(state))

    user_turn = stub.last_request["messages"][0]["content"]
    assert "holding Cmin9, heavy sustained pressure" in user_turn


def test_loop_ai_pipes_kboard_summary_into_agent_request():
    """End-to-end (no hardware): synthetic K-Board events become the listener's
    summary, loop_ai copies it into state.user_input, and it reaches the request
    the agent builds for Claude."""
    in_backend = FakeMidiInputBackend()
    listener = KBoardListener(in_backend)
    # Human holds a Cm9 with heavy pressure before the decision fires.
    for n in (60, 63, 67, 70, 74):
        in_backend.feed(_note_on(n))
    in_backend.feed(mido.Message("aftertouch", value=120, channel=0))

    stub = _RecordingClient()
    agent = MusicAgent(client=stub)
    force = ForceController(FakeMidiBackend())
    # Very high BPM => clock.sync sleeps are tiny but still yield to the loop
    # (mirrors test_agent.py's loop_ai driver). No real port, no hardware.
    clock = BarClock(bpm=100000.0)

    async def driver():
        task = asyncio.create_task(
            loop_ai(
                force,
                clock,
                agent,
                decision_interval_bars=1,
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

    user_turn = stub.last_request["messages"][0]["content"]
    assert "holding Cmin9" in user_turn
    assert "heavy sustained pressure" in user_turn
    # Listening mode emits no MIDI of its own (it only reads the K-Board).
    # The only possible MIDI would come from tool calls, and the stub returned
    # none — so the Force backend stayed silent.
    assert force.backend.sent == []


def test_listener_close_closes_backend():
    backend = FakeMidiInputBackend()
    listener = KBoardListener(backend)
    listener.close()
    assert backend.closed is True
