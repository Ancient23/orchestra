"""Session state — what the AI sees each cycle, plus the loop↔web bridge."""

import json
import threading
from dataclasses import asdict, dataclass, field

from .config import DEFAULT_VOICE_ASSIGNMENTS, ENERGIES, PERFORMANCE_TARGET, SECTIONS


@dataclass
class SessionState:
    bpm: float
    bar: int
    bars_since_change: int
    section: str = "intro"
    energy: str = "low"
    active_clips: list = field(default_factory=list)
    # Clips currently launched on the MPC Live 2 (second pattern source, B23),
    # tracked separately from the Force's `active_clips` so the AI sees both
    # grids' state. Same [track, scene] shape as `active_clips`.
    mpc_active_clips: list = field(default_factory=list)
    # The MIDI note the Pro 2 (second mono/paraphonic voice, B24) was last asked
    # to play, or None when it has been silenced. Mono voice → at most one note;
    # echoed in state so the next decision sees what the Pro 2 is currently doing.
    pro2_note: int | None = None
    # The MIDI notes the Prophet-6 (polyphonic chord/pad voice, B25) is currently
    # holding. Unlike the mono Pro 2, the Prophet-6 is the rig's only true poly
    # voice, so this is a LIST (a chord = many notes at once). Empty when it has
    # been silenced. Echoed in state so the next decision sees what chord/pad the
    # Prophet-6 is currently sustaining.
    prophet6_notes: list = field(default_factory=list)
    # The last Volca the AI triggered (texture palette, B30), as [volca_name,
    # note], or None when none has fired yet. The rack plays short one-shot
    # gestures, so unlike the sustained synth voices we keep only the most recent
    # trigger — echoed in state so the next decision sees what the rack last did.
    volca_last: list | None = None
    # Arrangement state of the Pioneer Toraiz Squid (delegated sequencer, B42).
    # The AI ARRANGES the Squid's pre-loaded patterns rather than writing notes:
    # `squid_patterns` maps a track index -> the pattern currently selected on it
    # (set by select_squid_pattern); `squid_muted_tracks` is the sorted list of
    # tracks currently muted (set by set_squid_track_mute). Both are echoed in
    # state so the next decision sees how the Squid is currently arranged. Keyed
    # by str(track) because JSON object keys are strings (to_json round-trips).
    squid_patterns: dict = field(default_factory=dict)
    squid_muted_tracks: list = field(default_factory=list)
    # Pro DJ Link / DJ-side state (Stage 5, B50). A background ProDjListener
    # thread (optional `python-prodj-link` dep) watches the Pioneer network and
    # copies what the two CDJs are broadcasting into these fields so the AI sees
    # the DJ side each cycle alongside the rest of the rig:
    #   * `cdj_a_track` / `cdj_b_track` — the track id currently loaded on CDJ A
    #     and CDJ B (None when the deck has no track loaded / isn't on the net).
    #   * `cdj_a_bpm`   / `cdj_b_bpm`   — each CDJ's live (pitch-adjusted) BPM, or
    #     None when unknown — so the AI can match/contrast the rig's tempo to the
    #     decks the human is mixing.
    # CDJ "A" and "B" are the two decks the listener maps the Pioneer player
    # numbers onto (see ProDjListener). These stay None unless the listener is
    # running, so the headless/synth-only rig is unaffected.
    cdj_a_track: int | None = None
    cdj_b_track: int | None = None
    cdj_a_bpm: float | None = None
    cdj_b_bpm: float | None = None
    # Crossfader position, 0.0 (full A) .. 1.0 (full B). Pro DJ Link status
    # packets do NOT carry the DJM crossfader, so the listener leaves this at its
    # neutral default; it is the DJM mixer's field, populated by the DJM-side
    # tools/feedback in B51. Declared here now so the AI's DJ-side view is in one
    # place from Stage 5's first batch.
    crossfader_position: float = 0.5
    last_actions: list = field(default_factory=list)
    # Rolling summary of what the human just played on the K-Board (listening
    # mode). Empty when nothing was played since the last decision. The Listener
    # (KBoardListener) writes this each cycle; the agent reads it from the state.
    user_input: str = ""
    # Which synth the human's K-Board playing is routed to in performance mode
    # (B13). The AI re-routes this with set_performance_target; it is echoed in
    # state so the next decision sees the current routing.
    performance_target: str = PERFORMANCE_TARGET
    # Voice-assignment map (B26): compositional role (melody/bass/chord/pad) ->
    # which device is currently playing it (or None when nothing is). Sends no
    # MIDI; it is a planning aid the AI maintains with assign_voice so it composes
    # across the rig with a clear division of labour. Defaults to the rig's
    # natural roles (see DEFAULT_VOICE_ASSIGNMENTS); per-instance copy so two
    # SessionStates never share one dict.
    voice_assignments: dict = field(
        default_factory=lambda: dict(DEFAULT_VOICE_ASSIGNMENTS)
    )

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2)


# Override kinds the web /intent endpoint can post and the loop can apply.
INTENT_KINDS = ("section", "energy", "mute", "unmute")


class SessionControl:
    """The single shared bridge between the orchestrator loop and the web server.

    Both halves hold a reference to ONE instance (function-shape, no agent SDK):

      * ``.state`` — the live ``SessionState`` the loop mutates every cycle and
        the web ``/state`` endpoint serves. One object, shared by reference.
      * ``submit_intent(kind, value)`` — the web ``/intent`` endpoint queues a
        human override here; the loop drains it with ``drain_overrides()`` at the
        top of each cycle and applies it (force a section/energy) BEFORE asking
        the AI, so the human's intent frames that cycle's decision.
      * ``muted`` — mute/unmute the AI. While muted the loop still advances the
        clock and applies human overrides but skips the Claude call + executor,
        so the human can take the wheel without stopping the set.

    A ``threading.Lock`` guards the queue + flag because the web server runs in a
    different thread/event-loop from the loop. The ``state`` object's scalar
    fields are written only by the loop, but its CONTAINER fields
    (``squid_patterns``, ``active_clips``, ``last_actions``, …) are mutated in
    place each cycle while the web thread serializes a snapshot of them — so the
    snapshot read is NOT race-free on its own. ``web._snapshot`` therefore builds
    under this same lock and falls back to ``_last_snapshot`` if a container
    resizes mid-iteration, so a concurrent write can never 500 the endpoint (see
    web._snapshot / issue 6). The loop's per-cycle writes are intentionally left
    lock-free (the music path stays cheap); the snapshot side absorbs the race.
    """

    def __init__(self, state: "SessionState | None" = None):
        self.state = (
            state
            if state is not None
            else SessionState(bpm=0.0, bar=0, bars_since_change=0)
        )
        self._lock = threading.Lock()
        self._pending: list[tuple[str, str | None]] = []
        self._muted = False
        # Last successfully-serialized snapshot (web._snapshot), used as the
        # fallback if asdict() trips the container-resize race. None until the
        # first clean read.
        self._last_snapshot: dict | None = None

    @property
    def muted(self) -> bool:
        with self._lock:
            return self._muted

    def submit_intent(
        self, kind: str, value: str | None = None
    ) -> tuple[str, str | None]:
        """Queue a human override. Returns the normalized (kind, value) applied.

        Raises ``ValueError`` on an unknown kind or an out-of-vocabulary value so
        the web layer can return a clean 400 rather than poisoning the queue.
        """
        if kind not in INTENT_KINDS:
            raise ValueError(f"Unknown intent '{kind}'. Known: {list(INTENT_KINDS)}")
        if kind == "section":
            if value not in SECTIONS:
                raise ValueError(f"Unknown section '{value}'. Known: {list(SECTIONS)}")
        elif kind == "energy":
            if value not in ENERGIES:
                raise ValueError(f"Unknown energy '{value}'. Known: {list(ENERGIES)}")
        else:  # mute / unmute carry no value
            value = None

        with self._lock:
            if kind == "mute":
                self._muted = True
            elif kind == "unmute":
                self._muted = False
            else:
                self._pending.append((kind, value))
        return (kind, value)

    def drain_overrides(self) -> list[tuple[str, str | None]]:
        """Pop and return all queued section/energy overrides (FIFO). Loop-side."""
        with self._lock:
            drained = self._pending
            self._pending = []
        return drained

    def apply_overrides(self) -> list[tuple[str, str | None]]:
        """Drain queued overrides and apply them to the live state. Loop-side.

        Returns the list of overrides applied (for logging). Mute/unmute are not
        queued here (they flip ``muted`` immediately); only section/energy flow
        through, and applying one resets ``bars_since_change`` like an AI change.
        """
        applied = self.drain_overrides()
        for kind, value in applied:
            if kind == "section":
                self.state.section = value
            elif kind == "energy":
                self.state.energy = value
            self.state.bars_since_change = 0
        return applied
