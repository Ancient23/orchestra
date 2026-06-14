"""K-Board Pro 4 input handler — listening mode (B11) + performance mode (B13).

Captures what the human plays on the K-Board and turns it into a short
natural-language summary ("held Cm9, sustained pressure") that the agent reads
each decision cycle. This is the Listener corner of the architecture diagram:
in listening mode it only writes to state, never emits MIDI, and is fully
testable by feeding synthetic events into a FakeMidiInputBackend (no port
opened).

Two runtime modes (B12 decision = performance; conductor deferred to Stage 2):
  - "listening": summarize only — the original B11 behaviour, never emits MIDI.
  - "performance": ALSO forward the human's notes straight through to an
    AI-selected target synth's MIDI output (B13). The summary keeps running in
    parallel, so the AI still sees what the human played and plays around them.
The forward happens inside the input callback (NOT on the 8-bar decision cycle)
so playing stays low-latency.
"""

import threading

import mido

from ..config import (
    KBOARD_INPUT_WINDOW,
    KBOARD_MODE,
    KBOARD_MODES,
    PERFORMANCE_TARGET,
    PERFORMANCE_TARGETS,
)
from ..midi import MidiInputBackend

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

        Validates `name` against the configured VOCABULARY — the
        ``PERFORMANCE_TARGETS`` enum the AI chooses from, plus any extra targets
        actually wired into this listener — and just sets ``self._target``. It
        does NOT require the target's controller to be present: if the rig is
        partial (e.g. K-Board connected, Pro 3 absent so ``targets == {}``), the
        forward path already no-ops on an absent controller (see ``_on_message``),
        so the AI's only valid enum value (``pro3``) must NOT raise here just
        because that synth happens to be unplugged. Raises ValueError only for a
        name outside the known vocabulary entirely.
        """
        known = set(PERFORMANCE_TARGETS) | set(self.targets)
        if name not in known:
            raise ValueError(
                f"Unknown performance target '{name}'. Known: {sorted(known)}"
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
