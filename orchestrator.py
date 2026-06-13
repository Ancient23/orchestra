"""
AI Music Orchestrator — Starter (Stage 1)
==========================================

Minimal but working AI control agent for hardware music gear.
Stage 1 target: Mac + Akai Force + Sequential Pro 3 + K-Board Pro 4.

Run modes:
    python orchestrator.py list-ports      # show available MIDI devices
    python orchestrator.py random          # random clip launches (no AI)
    python orchestrator.py ai              # Claude-driven decisions

Setup:
    pip install anthropic mido python-rtmidi typer
    export ANTHROPIC_API_KEY=sk-ant-...

On the Force, MIDI Learn must map clip slots to Note On messages on
channel 16 (0-indexed: 15), starting at note 36 = (track 0, scene 0),
incrementing by 1 across scenes, by 8 across tracks. Track stops
mapped to notes 100-107.
"""

import asyncio
import json
import os
import random
import threading
import time
from dataclasses import dataclass, field, asdict
from typing import Protocol

import mido
import typer
from anthropic import AsyncAnthropic

app = typer.Typer(no_args_is_help=True)


# ---------------------------------------------------------------------------
# Configuration
#
# All tunables live on a single `Config` dataclass resolved once at startup.
# `Config.from_env()` reads optional `ORCH_*` environment overrides so the same
# code runs in different rooms/tempos without edits. The module-level constants
# below are the defaults (and the fixed MIDI map the Force is MIDI-Learned to);
# they stay importable for tests and controllers.
# ---------------------------------------------------------------------------

# Current Claude model id (see the `claude-api` skill / Anthropic docs — do not
# guess). Opus 4.8 is the current Opus-tier model; the starter pinned 4.7.
MODEL = "claude-opus-4-8"
DECISION_INTERVAL_BARS = 8
DEFAULT_BPM = 124.0

FORCE_PORT_HINT = "Force"  # substring match on MIDI port name
FORCE_CONTROL_CH = 15  # 0-indexed: MIDI channel 16
FORCE_CLIP_BASE_NOTE = 36  # note 36 = (track 0, scene 0)
FORCE_STOP_BASE_NOTE = 100  # note 100 = stop track 0

# --- Sequential Pro 3 (Stage 1 voice) -------------------------------------
# The Pro 3 connects over its own USB-B port and receives parameter changes as
# MIDI CC (see wiring guide §Stage 1). Its receive channel is the Pro 3's global
# MIDI channel; the factory default is channel 1 (0-indexed 0).
#
# PRO3_CC maps friendly parameter names -> CC numbers. These are sensible
# documented defaults: cutoff/resonance use the MIDI-standard sound-controller
# CCs (74 "Brightness", 71 "Harmonic Content") that the Pro 3 honors, and the
# rest use a coherent guess at the Pro 3's assignable CC layout. EVERY number
# here must be confirmed against the real hardware (NRPN<->CC table in the Pro 3
# manual / Global settings) before a studio session — see hardware_checklist.
PRO3_PORT_HINT = "Pro 3"  # substring match on the Pro 3's USB MIDI port name
PRO3_CHANNEL = 0  # 0-indexed: MIDI channel 1 (Pro 3 factory default)

# --- K-Board Pro 4 (Stage 1 human input surface) --------------------------
# The K-Board is a class-compliant USB MIDI *input* device (see wiring guide
# §Stage 1). At Stage 1 the orchestrator runs it in "listening mode": it does
# not pass the notes through to a synth — it captures what the human plays as
# data ("held a Cm9 with sustained pressure") and feeds a rolling summary into
# the next AI decision. Performance/Conductor modes are gated behind B12.
KBOARD_PORT_HINT = "K-Board"  # substring match on the K-Board's USB MIDI port name
KBOARD_INPUT_WINDOW = 16  # how many recent input events the summary considers

# K-Board runtime mode (B12 decision = performance mode). "listening" keeps the
# B11 behaviour (summarize only); "performance" ALSO forwards the human's notes
# straight through to an AI-selected target synth's MIDI output (the summary
# still runs in parallel so the AI can play around them). Default "listening"
# so existing behaviour is unchanged unless explicitly opted in.
KBOARD_MODE = "listening"  # "listening" | "performance"
KBOARD_MODES = ("listening", "performance")

# The MIDI-controllable synths the AI may route the human's playing to in
# performance mode. Stage 1 has exactly one such target (the Pro 3); the AI
# curates which voice the human plays via the set_performance_target tool.
PERFORMANCE_TARGETS = ("pro3",)
PERFORMANCE_TARGET = "pro3"  # initial target before the AI re-routes

PRO3_CC = {
    "cutoff": 74,  # MIDI-standard Brightness (Pro 3 Filter 1 cutoff)
    "resonance": 71,  # MIDI-standard Harmonic Content (Pro 3 Filter 1 resonance)
    "env_amount": 47,  # Filter envelope amount
    "attack": 73,  # MIDI-standard Attack Time (amp/filter env attack)
    "decay": 75,  # Decay time
    "release": 72,  # MIDI-standard Release Time
    "lfo_rate": 76,  # LFO 1 frequency / rate
    "lfo_amount": 77,  # LFO 1 amount to destination
}


@dataclass
class Config:
    """Resolved orchestrator configuration. One source of truth for tunables.

    Use `Config.from_env()` to apply `ORCH_*` environment overrides on top of
    the defaults; construct directly (e.g. in tests) to pin exact values.
    """

    model: str = MODEL
    decision_interval_bars: int = DECISION_INTERVAL_BARS
    bpm: float = DEFAULT_BPM
    force_port_hint: str = FORCE_PORT_HINT
    pro3_port_hint: str = PRO3_PORT_HINT
    pro3_channel: int = PRO3_CHANNEL
    kboard_port_hint: str = KBOARD_PORT_HINT
    kboard_mode: str = KBOARD_MODE
    performance_target: str = PERFORMANCE_TARGET

    def __post_init__(self) -> None:
        if self.kboard_mode not in KBOARD_MODES:
            raise ValueError(
                f"Unknown kboard_mode '{self.kboard_mode}'. Known: {list(KBOARD_MODES)}"
            )
        if self.performance_target not in PERFORMANCE_TARGETS:
            raise ValueError(
                f"Unknown performance_target '{self.performance_target}'. "
                f"Known: {list(PERFORMANCE_TARGETS)}"
            )

    @classmethod
    def from_env(cls, env: dict | None = None) -> "Config":
        env = os.environ if env is None else env
        defaults = cls()
        return cls(
            model=env.get("ORCH_MODEL", defaults.model),
            decision_interval_bars=int(
                env.get("ORCH_DECISION_INTERVAL_BARS", defaults.decision_interval_bars)
            ),
            bpm=float(env.get("ORCH_BPM", defaults.bpm)),
            force_port_hint=env.get("ORCH_FORCE_PORT_HINT", defaults.force_port_hint),
            pro3_port_hint=env.get("ORCH_PRO3_PORT_HINT", defaults.pro3_port_hint),
            pro3_channel=int(env.get("ORCH_PRO3_CHANNEL", defaults.pro3_channel)),
            kboard_port_hint=env.get(
                "ORCH_KBOARD_PORT_HINT", defaults.kboard_port_hint
            ),
            kboard_mode=env.get("ORCH_KBOARD_MODE", defaults.kboard_mode),
            performance_target=env.get(
                "ORCH_PERFORMANCE_TARGET", defaults.performance_target
            ),
        )


# ---------------------------------------------------------------------------
# Bar clock (manual; swap to aalink for Ableton Link sync at Stage 2)
# ---------------------------------------------------------------------------


class BarClock:
    """Simple monotonic bar clock. Beats per bar fixed at 4."""

    def __init__(self, bpm: float = DEFAULT_BPM, beats_per_bar: int = 4):
        self.bpm = bpm
        self.beats_per_bar = beats_per_bar
        self._start = time.monotonic()

    @property
    def beat(self) -> float:
        return (time.monotonic() - self._start) * (self.bpm / 60)

    @property
    def bar(self) -> float:
        return self.beat / self.beats_per_bar

    async def sync(self, quantum_bars: int = 1) -> None:
        """Sleep until the next quantum_bars boundary."""
        current = self.bar
        target = (int(current / quantum_bars) + 1) * quantum_bars
        seconds = (target - current) * self.beats_per_bar * (60 / self.bpm)
        await asyncio.sleep(seconds)


# ---------------------------------------------------------------------------
# MIDI helpers
# ---------------------------------------------------------------------------


def find_port(hint: str, output: bool = True) -> str:
    names = mido.get_output_names() if output else mido.get_input_names()
    for name in names:
        if hint.lower() in name.lower():
            return name
    direction = "output" if output else "input"
    raise RuntimeError(
        f"No MIDI {direction} port matching '{hint}'.\nAvailable: {names}"
    )


# ---------------------------------------------------------------------------
# MIDI backend seam
#
# All MIDI output goes through a MidiBackend so the agent/controllers can be
# tested with no hardware. `MidoBackend` wraps a real mido output port;
# `FakeMidiBackend` records sent messages in memory for assertions in tests.
# ---------------------------------------------------------------------------


class MidiBackend(Protocol):
    """Anything that can send a mido.Message and be closed."""

    def send(self, message: mido.Message) -> None: ...

    def close(self) -> None: ...


class MidoBackend:
    """Real backend: opens a mido output port and sends to hardware."""

    def __init__(self, port_name: str):
        self.port = mido.open_output(port_name)
        print(f"MIDI output connected via: {port_name}")

    @classmethod
    def from_hint(cls, hint: str) -> "MidoBackend":
        return cls(find_port(hint, output=True))

    def send(self, message: mido.Message) -> None:
        self.port.send(message)

    def close(self) -> None:
        self.port.close()


class FakeMidiBackend:
    """In-memory backend: records every sent message; opens no port."""

    def __init__(self):
        self.sent: list[mido.Message] = []
        self.closed = False

    def send(self, message: mido.Message) -> None:
        self.sent.append(message)

    def close(self) -> None:
        self.closed = True


# ---------------------------------------------------------------------------
# MIDI *input* backend seam
#
# Input mirrors the output seam: incoming hardware events (the K-Board's notes
# and pressure) arrive through a callback so the listener can stay
# hardware-free in tests. `MidoInputBackend` wraps a real mido input port and
# forwards each message to a registered callback. `FakeMidiInputBackend` opens
# no port — tests call `.feed(message)` to inject SYNTHETIC events.
# ---------------------------------------------------------------------------


class MidiInputBackend(Protocol):
    """Anything that delivers incoming mido.Messages to a callback and closes."""

    def set_callback(self, callback) -> None: ...

    def close(self) -> None: ...


class MidoInputBackend:
    """Real input backend: opens a mido input port and delivers messages to a
    callback. mido invokes the callback from its own thread when a message
    arrives — the listener it feeds only mutates simple state, no I/O."""

    def __init__(self, port_name: str):
        self._callback = None
        self.port = mido.open_input(port_name, callback=self._dispatch)
        print(f"MIDI input connected via: {port_name}")

    @classmethod
    def from_hint(cls, hint: str) -> "MidoInputBackend":
        return cls(find_port(hint, output=False))

    def _dispatch(self, message: mido.Message) -> None:
        if self._callback is not None:
            self._callback(message)

    def set_callback(self, callback) -> None:
        self._callback = callback

    def close(self) -> None:
        self.port.close()


class FakeMidiInputBackend:
    """In-memory input backend: opens no port. Tests push SYNTHETIC events with
    `.feed(message)`, which are delivered to the registered callback exactly as
    a real port would deliver them."""

    def __init__(self):
        self._callback = None
        self.closed = False

    def set_callback(self, callback) -> None:
        self._callback = callback

    def feed(self, message: mido.Message) -> None:
        if self._callback is not None:
            self._callback(message)

    def close(self) -> None:
        self.closed = True


class ForceController:
    def __init__(self, backend: MidiBackend):
        self.backend = backend

    def launch_clip(self, track: int, scene: int) -> None:
        if not (0 <= track < 8 and 0 <= scene < 8):
            raise ValueError(f"Clip ({track}, {scene}) out of range")
        note = FORCE_CLIP_BASE_NOTE + 8 * track + scene
        self.backend.send(
            mido.Message("note_on", channel=FORCE_CONTROL_CH, note=note, velocity=127)
        )
        print(f"  → Force clip ({track}, {scene})  [note {note}]")

    def stop_track(self, track: int) -> None:
        if not 0 <= track < 8:
            raise ValueError(f"Track {track} out of range")
        note = FORCE_STOP_BASE_NOTE + track
        self.backend.send(
            mido.Message("note_on", channel=FORCE_CONTROL_CH, note=note, velocity=127)
        )
        print(f"  → Force stop track {track}")

    def send_cc(self, control: int, value: int) -> None:
        self.backend.send(
            mido.Message(
                "control_change", channel=FORCE_CONTROL_CH, control=control, value=value
            )
        )
        print(f"  → Force CC{control} = {value}")

    def close(self) -> None:
        self.backend.close()


class Pro3Controller:
    """Sequential Pro 3 — Stage 1 mono lead/bass voice, driven by MIDI CC.

    Parameter changes go out as control-change messages on the Pro 3's receive
    channel. The friendly `param` names map to CC numbers via `PRO3_CC`; the
    `set_param` API is what the AI's `set_pro3_param` tool drives. CC numbers are
    documented defaults pending hardware confirmation (see hardware_checklist).
    """

    def __init__(self, backend: MidiBackend, channel: int = PRO3_CHANNEL):
        self.backend = backend
        self.channel = channel

    def set_param(self, param: str, value: int) -> None:
        if param not in PRO3_CC:
            raise ValueError(f"Unknown Pro 3 param '{param}'. Known: {sorted(PRO3_CC)}")
        if not 0 <= value <= 127:
            raise ValueError(f"Pro 3 CC value {value} out of range 0-127")
        control = PRO3_CC[param]
        self.backend.send(
            mido.Message(
                "control_change",
                channel=self.channel,
                control=control,
                value=value,
            )
        )
        print(f"  → Pro 3 {param} (CC{control}) = {value}")

    # --- Note-output path (B13 performance mode) ---------------------------
    # The performance-mode passthrough routes the human's K-Board playing to the
    # Pro 3 as MIDI notes (it previously emitted CC only). `forward` re-stamps an
    # incoming message onto the Pro 3's receive channel and sends it; only the
    # cheap, musically relevant message types pass (note on/off, pitch-bend,
    # channel aftertouch). It is called from the K-Board input callback, so it
    # does only one in-memory copy + send (no allocation-heavy work on the audio
    # path).
    FORWARDED_TYPES = ("note_on", "note_off", "pitchwheel", "aftertouch")

    def forward(self, message: mido.Message) -> bool:
        """Re-channel and send `message` to the Pro 3 if it is a forwardable type.

        Returns True if the message was forwarded, False if its type is not in
        FORWARDED_TYPES (silently dropped — e.g. polytouch/CC from the K-Board).
        """
        if message.type not in self.FORWARDED_TYPES:
            return False
        self.backend.send(message.copy(channel=self.channel))
        return True

    def close(self) -> None:
        self.backend.close()


# ---------------------------------------------------------------------------
# K-Board Pro 4 listener (Stage 1: listening mode)
#
# Captures what the human plays on the K-Board and turns it into a short
# natural-language summary ("held Cm9, sustained pressure") that the agent
# reads each decision cycle. This is the Listener corner of the architecture
# diagram: it only writes to state, never emits MIDI, and is fully testable by
# feeding synthetic events into a FakeMidiInputBackend (no port opened).
#
# Two runtime modes (B12 decision = performance; conductor deferred to Stage 2):
#   - "listening": summarize only — the original B11 behaviour, never emits MIDI.
#   - "performance": ALSO forward the human's notes straight through to an
#     AI-selected target synth's MIDI output (B13). The summary keeps running in
#     parallel, so the AI still sees what the human played and plays around them.
# The forward happens inside the input callback (NOT on the 8-bar decision
# cycle) so playing stays low-latency.
# ---------------------------------------------------------------------------

# Note names for the 12 pitch classes (sharps; matches common chord spelling).
_NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

# Interval-set -> chord-quality label. Intervals are pitch classes relative to
# the lowest held note (the assumed root), so this recognizes the chord in any
# inversion that keeps the root on the bottom. Deliberately small: enough to
# give the agent a useful hint, not a full chord engine.
_CHORD_SHAPES = {
    frozenset({0, 4, 7}): "maj",
    frozenset({0, 3, 7}): "min",
    frozenset({0, 3, 6}): "dim",
    frozenset({0, 4, 8}): "aug",
    frozenset({0, 5, 7}): "sus4",
    frozenset({0, 2, 7}): "sus2",
    frozenset({0, 4, 7, 11}): "maj7",
    frozenset({0, 3, 7, 10}): "min7",
    frozenset({0, 4, 7, 10}): "7",
    frozenset({0, 3, 6, 10}): "min7b5",
    frozenset({0, 3, 6, 9}): "dim7",
    frozenset({0, 3, 7, 11}): "minMaj7",
    frozenset({0, 4, 7, 9}): "6",
    frozenset({0, 3, 7, 9}): "min6",
    # 9th-ish shapes (root + the colour tones the K-Board player tends to hold)
    frozenset({0, 3, 7, 10, 2}): "min9",
    frozenset({0, 4, 7, 11, 2}): "maj9",
    frozenset({0, 4, 7, 10, 2}): "9",
}


def note_name(note: int) -> str:
    """MIDI note number -> name with octave (middle C = C4, MIDI 60)."""
    return f"{_NOTE_NAMES[note % 12]}{note // 12 - 1}"


def describe_chord(notes: list[int]) -> str:
    """Best-effort label for a set of simultaneously held MIDI notes.

    Returns the lowest note's name plus a recognized quality (e.g. "Cm9"), or
    just the note name for a single note, or a slash-joined list when the shape
    isn't recognized. Octave-agnostic for the quality match; the printed root
    keeps its octave so "held a low Cm9" reads correctly.
    """
    if not notes:
        return ""
    ordered = sorted(notes)
    root = ordered[0]
    if len(ordered) == 1:
        return note_name(root)
    intervals = frozenset((n - root) % 12 for n in ordered)
    quality = _CHORD_SHAPES.get(intervals)
    if quality is not None:
        label = "" if quality == "maj" else quality
        return f"{_NOTE_NAMES[root % 12]}{label}"
    # Unknown shape: list the note names so the agent still sees the pitches.
    return "/".join(_NOTE_NAMES[n % 12] for n in ordered)


class KBoardListener:
    """K-Board Pro 4 input handler — listening mode (B11) + performance mode (B13).

    Subscribes to a MidiInputBackend and maintains a rolling picture of recent
    human input: which notes are currently held, the strongest pressure seen,
    and the most recent chord/notes played. `summary()` renders that into one
    line for the agent; `loop_ai` copies it into `SessionState.user_input` each
    cycle. The summary ALWAYS runs (both modes).

    In "performance" mode the handler ALSO forwards incoming notes (and
    pitch-bend / channel aftertouch) to the current performance target's MIDI
    output — i.e. the human plays the AI-selected synth directly — by calling
    `target.forward(message)`. `targets` maps a target name (the enum the AI
    chooses from) to its controller; `set_target(name)` re-routes subsequent
    notes. In "listening" mode no MIDI is emitted, exactly as B11.

    Threading note: a real input backend calls `_on_message` from mido's reader
    thread while the asyncio loop reads `summary()` between decisions and may
    call `set_target` / `set_mode` from the executor. The handler does cheap
    mutations and one forward under a lock, and snapshots for `summary()` are
    taken under the same lock, so the cross-thread access is safe without
    blocking the audio path.
    """

    def __init__(
        self,
        backend: MidiInputBackend,
        window: int = KBOARD_INPUT_WINDOW,
        mode: str = KBOARD_MODE,
        targets: dict | None = None,
        target: str = PERFORMANCE_TARGET,
    ):
        if mode not in KBOARD_MODES:
            raise ValueError(
                f"Unknown K-Board mode '{mode}'. Known: {list(KBOARD_MODES)}"
            )
        self.backend = backend
        self.window = window
        self.mode = mode
        # name -> controller exposing `.forward(message) -> bool`. Stage 1 wires
        # only {"pro3": Pro3Controller}; absent targets just disable forwarding.
        self.targets = targets or {}
        self._target = target
        self._held: dict[int, int] = {}  # note -> velocity, currently down
        self._recent: list[int] = []  # last chord/notes released or held
        self._max_pressure = 0  # peak aftertouch/poly-pressure since last clear
        self._any_input = False
        self._lock = threading.Lock()
        backend.set_callback(self._on_message)

    @property
    def target(self) -> str:
        return self._target

    def set_mode(self, mode: str) -> None:
        if mode not in KBOARD_MODES:
            raise ValueError(
                f"Unknown K-Board mode '{mode}'. Known: {list(KBOARD_MODES)}"
            )
        with self._lock:
            self.mode = mode

    def set_target(self, name: str) -> None:
        """Re-route the performance passthrough to a different target synth.

        Validates `name` against the configured targets; subsequent forwarded
        notes go to the new target. Raises ValueError on an unknown target.
        """
        if name not in self.targets:
            raise ValueError(
                f"Unknown performance target '{name}'. Known: {sorted(self.targets)}"
            )
        with self._lock:
            self._target = name

    def _on_message(self, message: mido.Message) -> None:
        with self._lock:
            # Performance mode: forward to the current target's output FIRST so
            # the played note reaches the synth with minimal latency, before the
            # (cheap) summarization bookkeeping below.
            if self.mode == "performance":
                controller = self.targets.get(self._target)
                if controller is not None:
                    controller.forward(message)
            t = message.type
            if t == "note_on" and message.velocity > 0:
                self._held[message.note] = message.velocity
                self._any_input = True
                # Track the fullest voicing held at once, so a chord released
                # note-by-note is still summarized as the whole chord (not just
                # the last finger to lift) once everything is up.
                self._recent = sorted(self._held)
            elif t == "note_off" or (t == "note_on" and message.velocity == 0):
                self._held.pop(message.note, None)
            elif t == "aftertouch":  # channel pressure
                self._max_pressure = max(self._max_pressure, message.value)
                self._any_input = True
            elif t == "polytouch":  # per-note pressure
                self._max_pressure = max(self._max_pressure, message.value)
                self._any_input = True

    def summary(self) -> str:
        """One-line description of recent human input, or "" if nothing played.

        Held notes win over released ones (the human is playing *now*); pressure
        is reported qualitatively. This is what reaches the agent each cycle.
        """
        with self._lock:
            held = sorted(self._held)
            recent = list(self._recent)
            pressure = self._max_pressure
            any_input = self._any_input

        if not any_input:
            return ""

        if held:
            chord = describe_chord(held)
            phrase = f"holding {chord}"
        elif recent:
            chord = describe_chord(recent)
            phrase = f"just played {chord}"
        else:
            phrase = "played briefly"

        if pressure >= 90:
            phrase += ", heavy sustained pressure"
        elif pressure >= 40:
            phrase += ", moderate pressure"

        return phrase

    def clear(self) -> None:
        """Forget pressure/recent history for the next window. Held notes stay
        held (the human may still be holding the chord across the boundary)."""
        with self._lock:
            self._recent = []
            self._max_pressure = 0
            self._any_input = bool(self._held)

    def close(self) -> None:
        self.backend.close()


# ---------------------------------------------------------------------------
# Session state — what the AI sees each cycle
# ---------------------------------------------------------------------------


@dataclass
class SessionState:
    bpm: float
    bar: int
    bars_since_change: int
    section: str = "intro"
    energy: str = "low"
    active_clips: list = field(default_factory=list)
    last_actions: list = field(default_factory=list)
    # Rolling summary of what the human just played on the K-Board (listening
    # mode). Empty when nothing was played since the last decision. The Listener
    # (KBoardListener) writes this each cycle; the agent reads it from the state.
    user_input: str = ""
    # Which synth the human's K-Board playing is routed to in performance mode
    # (B13). The AI re-routes this with set_performance_target; it is echoed in
    # state so the next decision sees the current routing.
    performance_target: str = PERFORMANCE_TARGET

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)


# ---------------------------------------------------------------------------
# Claude tools — the AI's action vocabulary
# ---------------------------------------------------------------------------

TOOLS = [
    {
        "name": "launch_force_clip",
        "description": (
            "Fire a clip on the Akai Force at (track, scene). "
            "The Force has 8 tracks × 8 scenes. By convention: "
            "tracks 0-3 = rhythm/percussion, 4-5 = bass/melodic, 6-7 = chords/leads. "
            "Within each track, scenes 0-1 are sparse, 2-3 medium, 4-5 full, 6-7 climactic."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "track": {"type": "integer", "minimum": 0, "maximum": 7},
                "scene": {"type": "integer", "minimum": 0, "maximum": 7},
            },
            "required": ["track", "scene"],
        },
    },
    {
        "name": "stop_force_track",
        "description": "Stop a track on the Force. Use this to drop elements out of the mix — silence is a tool.",
        "input_schema": {
            "type": "object",
            "properties": {
                "track": {"type": "integer", "minimum": 0, "maximum": 7},
            },
            "required": ["track"],
        },
    },
    {
        "name": "set_pro3_param",
        "description": (
            "Set a synth parameter on the Sequential Pro 3 (the mono lead/bass voice) "
            "via MIDI CC. Value is 0-127. Use this to shape the live timbre — open or "
            "close the filter on a build, add resonance for tension, lengthen the release "
            "for a pad-like tail. Available params: "
            "cutoff (filter brightness), resonance, env_amount (filter envelope depth), "
            "attack, decay, release, lfo_rate, lfo_amount. "
            "Move parameters gradually for musical gestures rather than jumping to extremes."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "param": {
                    "type": "string",
                    "enum": sorted(PRO3_CC),
                },
                "value": {"type": "integer", "minimum": 0, "maximum": 127},
            },
            "required": ["param", "value"],
        },
    },
    {
        "name": "set_performance_target",
        "description": (
            "Choose which synth the human's K-Board playing is routed to in performance mode. "
            "The human plays this synth directly while you orchestrate the rest of the rig around them, "
            "so pick (and voice) the instrument that best fits the moment — e.g. route them to the Pro 3 "
            "for a lead and open its filter, then close it down for a softer passage. Re-route as the "
            "arrangement changes. In Stage 1 the only available target is the Pro 3 ('pro3'). "
            "This has no effect in listening mode (it only changes where future notes go once you're in "
            "performance mode)."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "target": {
                    "type": "string",
                    "enum": list(PERFORMANCE_TARGETS),
                },
            },
            "required": ["target"],
        },
    },
    {
        "name": "set_section",
        "description": (
            "Mark the current musical section and energy. Helps maintain coherent arrangement. "
            "Sections progress naturally: intro → verse → build → drop → verse → build → drop → breakdown → outro."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "section": {
                    "type": "string",
                    "enum": ["intro", "verse", "build", "drop", "breakdown", "outro"],
                },
                "energy": {
                    "type": "string",
                    "enum": ["low", "medium", "high"],
                },
            },
            "required": ["section", "energy"],
        },
    },
]


SYSTEM_PROMPT = """You are an electronic music orchestrator controlling an Akai Force live arrangement matrix.

You're playing a continuous live set. Every 8 bars, you make decisions about what should change.

Your toolkit is the Force's 8x8 clip matrix plus track stops and section labels. The user has loaded clips into the matrix following this convention:
- Tracks 0-3: rhythm/percussion (kicks, hats, claps, perc loops)
- Tracks 4-5: bass and melodic content
- Tracks 6-7: chords, pads, leads

Within each track, scene rows progress in energy: 0-1 sparse, 2-3 medium, 4-5 full, 6-7 climactic.

You also control a Sequential Pro 3 — a mono analog lead/bass voice — via set_pro3_param. Use it to shape timbre over time: open the filter (cutoff) and add resonance on a build, close it down on a breakdown, lengthen release for tails. Treat these as gradual gestures, not abrupt jumps, and let them track the arrangement energy you set.

A human is playing alongside you on a K-Board. When they play, the state's `user_input` field summarizes what they just did (e.g. "holding Cm9, heavy sustained pressure" or "just played C/E/G"). Treat it as a cue, not a command: respond *in kind* on the other voices — follow their harmony, match their energy, leave them space. When `user_input` is empty, they're not playing and you lead.

In performance mode the human's K-Board notes are routed live to a synth you select with set_performance_target (Stage 1: the Pro 3). You curate which voice they play and shape it for them — pick the right target for the moment and voice it (e.g. open the Pro 3 filter for a singing lead, lengthen the release for a pad) while you keep orchestrating the rest of the rig around their playing. Re-route with set_performance_target when the arrangement calls for a different timbre.

Make musical, restrained decisions. Don't fire 8 things at once. Build energy gradually. A good DJ set spends 4-8 bars in each state before changing. Use stops as much as launches — silence is a tool. Always announce your section and current energy level via set_section so the next decision has context.

Respond with 1-3 tool calls per decision cycle. Brief reasoning is welcome but the actions are what matters."""


# ---------------------------------------------------------------------------
# Agent
# ---------------------------------------------------------------------------


class MusicAgent:
    def __init__(self, config: Config | None = None, client=None):
        """Music decision agent.

        `client` is the async Anthropic client (anything exposing
        `messages.create(...)`). It is injectable so tests can pass a fake
        returning canned `tool_use` blocks — no API key, no network, no cost.
        When omitted, a real `AsyncAnthropic()` is constructed lazily on first
        `decide()` so importing/constructing the agent never needs credentials.
        """
        self.config = config or Config()
        self.client = client

    def _ensure_client(self):
        # Lazy real-client construction: only when no client was injected and we
        # actually need to make a call. Keeps construction credential-free.
        if self.client is None:
            self.client = AsyncAnthropic()
        return self.client

    async def decide(self, state: SessionState) -> list[dict]:
        # Prompt caching: tools + system are byte-identical every cycle, so put a
        # cache_control breakpoint on the (last) system block. Render order is
        # tools -> system -> messages, so this caches tools + system together;
        # only the per-cycle state in the user turn stays uncached. The volatile
        # state goes after the breakpoint, never in the cached prefix.
        try:
            message = await self._ensure_client().messages.create(
                model=self.config.model,
                max_tokens=1024,
                system=[
                    {
                        "type": "text",
                        "text": SYSTEM_PROMPT,
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                tools=TOOLS,
                messages=[
                    {
                        "role": "user",
                        "content": (
                            f"Current session state:\n```json\n{state.to_json()}\n```\n\n"
                            "Make your next decision. Respond with 1-3 tool calls."
                        ),
                    }
                ],
            )
        except Exception as e:
            # A failed decision must not kill the live set: skip this cycle.
            # Returning [] means the loop executes no actions and leaves
            # bars_since_change untouched (see loop_ai). The error path is
            # handled here so the loop sees a uniform empty action list.
            print(f"  ⚠ Agent decision failed, skipping cycle: {e}")
            return []

        actions = []
        for block in message.content:
            if block.type == "tool_use":
                actions.append({"tool": block.name, "input": block.input})
        return actions


# ---------------------------------------------------------------------------
# Action executor
# ---------------------------------------------------------------------------


def execute_action(
    action: dict,
    force: ForceController,
    state: SessionState,
    pro3: "Pro3Controller | None" = None,
    kboard: "KBoardListener | None" = None,
) -> None:
    tool = action["tool"]
    inp = action["input"]

    if tool == "launch_force_clip":
        force.launch_clip(inp["track"], inp["scene"])
        state.active_clips = [c for c in state.active_clips if c[0] != inp["track"]]
        state.active_clips.append([inp["track"], inp["scene"]])

    elif tool == "stop_force_track":
        force.stop_track(inp["track"])
        state.active_clips = [c for c in state.active_clips if c[0] != inp["track"]]

    elif tool == "set_pro3_param":
        if pro3 is not None:
            pro3.set_param(inp["param"], inp["value"])
        else:
            print(f"  ⚠ set_pro3_param ignored — no Pro 3 connected ({inp})")

    elif tool == "set_performance_target":
        target = inp["target"]
        if target not in PERFORMANCE_TARGETS:
            print(f"  ⚠ set_performance_target ignored — unknown target ({target})")
        elif kboard is not None:
            kboard.set_target(target)
            state.performance_target = target
            print(f"  → performance target = {target}")
        else:
            # No K-Board connected: still record the AI's intent in state so the
            # next decision sees it; nothing to route.
            state.performance_target = target
            print(f"  → performance target = {target} (no K-Board connected)")

    elif tool == "set_section":
        state.section = inp["section"]
        state.energy = inp["energy"]
        print(f"  → section={inp['section']} energy={inp['energy']}")

    state.last_actions.append({"tool": tool, "input": inp})
    state.last_actions = state.last_actions[-5:]


# ---------------------------------------------------------------------------
# Loops
# ---------------------------------------------------------------------------


async def loop_random(force: ForceController, clock: BarClock) -> None:
    """Hello-world: random rhythm-track clip launches every 4 bars."""
    print(f"Random mode @ {clock.bpm} BPM. Ctrl-C to stop.")
    while True:
        await clock.sync(quantum_bars=4)
        force.launch_clip(track=random.randint(0, 3), scene=random.randint(0, 7))


async def loop_ai(
    force: ForceController,
    clock: BarClock,
    agent: MusicAgent,
    decision_interval_bars: int = DECISION_INTERVAL_BARS,
    pro3: "Pro3Controller | None" = None,
    kboard: "KBoardListener | None" = None,
) -> None:
    """Claude-driven decisions every decision_interval_bars bars.

    If a `kboard` listener is connected, its rolling summary of what the human
    just played is copied into `state.user_input` right before each decision so
    the agent can respond to it, then cleared so the next window starts fresh.
    """
    state = SessionState(bpm=clock.bpm, bar=0, bars_since_change=0)
    # Reflect the K-Board's actual initial mode/target in state so the AI's
    # first decision knows where the human is routed (performance mode).
    if kboard is not None:
        state.performance_target = kboard.target
    print(
        f"AI mode @ {clock.bpm} BPM, decisions every {decision_interval_bars} bars. Ctrl-C to stop."
    )

    while True:
        await clock.sync(quantum_bars=decision_interval_bars)
        state.bar = int(clock.bar)
        state.bars_since_change += decision_interval_bars

        if kboard is not None:
            state.user_input = kboard.summary()
            if state.user_input:
                print(f"  ♪ K-Board: {state.user_input}")

        print(
            f"\n--- bar {state.bar} | section={state.section} energy={state.energy} ---"
        )

        try:
            actions = await agent.decide(state)
        except Exception as e:
            print(f"  ⚠ Agent error: {e}")
            continue

        # Start the next listening window fresh once the agent has seen this one.
        if kboard is not None:
            kboard.clear()

        for action in actions:
            execute_action(action, force, state, pro3, kboard)

        if actions:
            state.bars_since_change = 0


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


@app.command(name="list-ports")
def cmd_list_ports():
    """Print available MIDI ports."""
    print("MIDI Output ports:")
    for name in mido.get_output_names():
        print(f"  - {name}")
    print("\nMIDI Input ports:")
    for name in mido.get_input_names():
        print(f"  - {name}")


@app.command(name="random")
def cmd_random(bpm: float | None = None):
    """Run the random-picker hello-world loop."""
    config = Config.from_env()
    force = ForceController(MidoBackend.from_hint(config.force_port_hint))
    clock = BarClock(bpm=bpm if bpm is not None else config.bpm)
    try:
        asyncio.run(loop_random(force, clock))
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        force.close()


@app.command(name="ai")
def cmd_ai(bpm: float | None = None):
    """Run the Claude-driven orchestrator."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("Error: set ANTHROPIC_API_KEY in your environment.")
        raise typer.Exit(1)

    config = Config.from_env()
    force = ForceController(MidoBackend.from_hint(config.force_port_hint))
    clock = BarClock(bpm=bpm if bpm is not None else config.bpm)
    agent = MusicAgent(config)

    # The Pro 3 is optional: if its USB port isn't present, run Force-only and
    # let set_pro3_param degrade to a warning rather than failing to start.
    pro3 = None
    try:
        pro3 = Pro3Controller(
            MidoBackend.from_hint(config.pro3_port_hint), channel=config.pro3_channel
        )
    except RuntimeError as e:
        print(f"Note: Pro 3 not connected, parameter control disabled. ({e})")

    # The K-Board is optional too: without it the loop just runs with an empty
    # user_input (the AI leads). When present, run it in the configured mode
    # (default "listening"; "performance" forwards notes to a target synth).
    # The forward targets map by name to whatever controllers are connected;
    # Stage 1 has only the Pro 3, and only if it actually opened above.
    kboard = None
    targets = {"pro3": pro3} if pro3 is not None else {}
    try:
        kboard = KBoardListener(
            MidoInputBackend.from_hint(config.kboard_port_hint),
            mode=config.kboard_mode,
            targets=targets,
            target=config.performance_target,
        )
        print(
            f"K-Board mode: {config.kboard_mode}"
            + (
                f", routing to {config.performance_target}"
                if config.kboard_mode == "performance"
                else ""
            )
        )
    except RuntimeError as e:
        print(f"Note: K-Board not connected, listening mode disabled. ({e})")

    try:
        asyncio.run(
            loop_ai(force, clock, agent, config.decision_interval_bars, pro3, kboard)
        )
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        force.close()
        if pro3 is not None:
            pro3.close()
        if kboard is not None:
            kboard.close()


if __name__ == "__main__":
    app()
